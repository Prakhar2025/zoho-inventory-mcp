"""Atomic request quota guard backed by DynamoDB (free tier / pay-per-request).

Protects hosted deployments from accidental traffic spikes or bot abuse that
could consume Bedrock credits or Zoho's daily free-plan API quota. Locally
(when QUOTA_TABLE_NAME is unset), checks are a no-op.

No raw client IP addresses are stored: IPs are hashed with SHA-256 and a salt.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    reason: str = ""
    retry_after_seconds: int | None = None
    remaining_today: int | None = None


class QuotaGuard:
    """Global daily cap plus per-hashed-IP hourly cap via DynamoDB UpdateItem."""

    def __init__(
        self,
        table_name: str,
        *,
        daily_limit: int = 40,
        ip_hourly_limit: int = 10,
        region: str = "ap-south-1",
        salt: str = "",
        table: object | None = None,
    ) -> None:
        self._table_name = table_name
        self._daily_limit = daily_limit
        self._ip_hourly_limit = ip_hourly_limit
        self._region = region
        self._salt = salt or os.environ.get("QUOTA_IP_SALT", "zohomcp-dev")
        self._table = table

    def _ddb_table(self):
        if self._table is None:
            import boto3

            self._table = boto3.resource("dynamodb", region_name=self._region).Table(self._table_name)
        return self._table

    def _hash_ip(self, client_ip: str) -> str:
        digest = hashlib.sha256(f"{self._salt}:{client_ip}".encode()).hexdigest()[:16]
        return digest

    def _increment_if_under(self, pk: str, limit: int, ttl_seconds: int) -> tuple[bool, int]:
        now = int(time.time())
        table = self._ddb_table()
        try:
            resp = table.update_item(
                Key={"pk": pk},
                UpdateExpression="SET #ttl = if_not_exists(#ttl, :ttl) ADD #cnt :one",
                ConditionExpression="attribute_not_exists(#cnt) OR #cnt < :lim",
                ExpressionAttributeNames={"#cnt": "count", "#ttl": "ttl"},
                ExpressionAttributeValues={":one": 1, ":lim": limit, ":ttl": now + ttl_seconds},
                ReturnValues="UPDATED_NEW",
            )
            return True, int(resp["Attributes"]["count"])
        except Exception as exc:
            response = getattr(exc, "response", None) or {}
            if response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return False, limit
            raise

    def check_and_consume(self, client_ip: str) -> QuotaDecision:
        if not self._table_name:
            return QuotaDecision(allowed=True)

        now_utc = datetime.now(UTC)
        day_key = f"day#{now_utc.strftime('%Y-%m-%d')}"
        hour_key = f"ip#{now_utc.strftime('%Y-%m-%d-%H')}#{self._hash_ip(client_ip)}"

        # Check per-IP hourly limit first so a single abuser cannot exhaust the daily pool.
        ip_ok, _ = self._increment_if_under(hour_key, self._ip_hourly_limit, ttl_seconds=7200)
        if not ip_ok:
            return QuotaDecision(
                allowed=False,
                reason="hourly rate limit reached for this client",
                retry_after_seconds=3600 - (now_utc.minute * 60 + now_utc.second),
            )

        day_ok, day_count = self._increment_if_under(day_key, self._daily_limit, ttl_seconds=172800)
        if not day_ok:
            secs_left = 86400 - (now_utc.hour * 3600 + now_utc.minute * 60 + now_utc.second)
            return QuotaDecision(
                allowed=False,
                reason="daily demo quota reached; resets at 00:00 UTC",
                retry_after_seconds=secs_left,
                remaining_today=0,
            )

        return QuotaDecision(allowed=True, remaining_today=max(0, self._daily_limit - day_count))
