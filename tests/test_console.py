"""Console backend pure helpers: SSE framing and Strands event translation."""

import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from console.events import map_stream_event, sse_frame
from console.quota import QuotaGuard


def test_sse_frame_shape():
    assert sse_frame({"type": "token", "text": "hi"}) == 'data: {"type": "token", "text": "hi"}\n\n'


def test_data_chunk_becomes_token_event():
    state = {"seen_tools": set()}
    events = map_stream_event({"data": "Hello"}, state)
    assert events == [{"type": "token", "text": "Hello"}]


def test_tool_start_is_deduplicated_per_id():
    state = {"seen_tools": set()}
    tool_use = {"toolUseId": "t1", "name": "inventory_search_items", "input": {"query": "jaipur"}}
    first = map_stream_event({"current_tool_use": tool_use}, state)
    second = map_stream_event({"current_tool_use": tool_use}, state)

    assert len(first) == 1 and first[0]["type"] == "tool_start" and first[0]["name"].startswith("inventory")
    assert second == []


class FakeResult:
    """Mimics the surface of AgentResult that map_stream_event relies on."""

    def __init__(self, metrics, answer):
        self.metrics = metrics
        self._answer = answer

    def __str__(self) -> str:
        return self._answer


def test_result_event_becomes_done_with_tool_aggregates():
    state = {"seen_tools": set()}
    metrics = SimpleNamespace(
        tool_metrics={
            "orders_list_sales_orders": SimpleNamespace(call_count=2, total_time=1.5, error_count=0),
        },
        accumulated_usage=SimpleNamespace(inputTokens=120, outputTokens=45),
    )
    result = FakeResult(metrics, "final answer")

    events = map_stream_event({"result": result}, state)

    assert len(events) == 1
    done = events[0]
    assert done["type"] == "done"
    assert done["answer"] == "final answer"
    assert done["tools"] == [
        {"name": "orders_list_sales_orders", "calls": 2, "duration_ms": 1500, "errors": 0}
    ]
    assert done["stats"] == {
        "tool_calls": 2,
        "avg_tool_ms": 750,
        "tokens_in": 120,
        "tokens_out": 45,
    }


def test_result_without_metrics_still_emits_done():
    state = {"seen_tools": set()}
    result = FakeResult(None, "ok")

    done = map_stream_event({"result": result}, state)[0]

    assert done["type"] == "done"
    assert done["tools"] == []
    assert done["stats"]["tool_calls"] == 0
    assert done["stats"]["avg_tool_ms"] is None


class _FakeConditionalError(Exception):
    def __init__(self) -> None:
        super().__init__("limit")
        self.response = {"Error": {"Code": "ConditionalCheckFailedException", "Message": "limit"}}


class FakeTable:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    def update_item(self, Key, ExpressionAttributeValues, **_kwargs):
        pk = Key["pk"]
        lim = ExpressionAttributeValues[":lim"]
        current = self.counts.get(pk, 0)
        if current >= lim:
            raise _FakeConditionalError()
        self.counts[pk] = current + 1
        return {"Attributes": {"count": self.counts[pk]}}


def test_quota_guard_enforces_ip_and_daily_limits():
    table = FakeTable()
    guard = QuotaGuard("test-table", daily_limit=3, ip_hourly_limit=2, salt="s", table=table)

    assert guard.check_and_consume("1.2.3.4").allowed is True
    assert guard.check_and_consume("1.2.3.4").allowed is True
    ip_blocked = guard.check_and_consume("1.2.3.4")
    assert ip_blocked.allowed is False
    assert "hourly" in ip_blocked.reason

    assert guard.check_and_consume("5.6.7.8").allowed is True
    day_blocked = guard.check_and_consume("9.9.9.9")
    assert day_blocked.allowed is False
    assert "daily" in day_blocked.reason
    # Ensure raw IP is never stored as a DynamoDB key.
    assert not any("1.2.3.4" in k or "5.6.7.8" in k for k in table.counts)


def test_quota_guard_is_noop_when_table_unset():
    assert QuotaGuard("").check_and_consume("1.2.3.4").allowed is True
