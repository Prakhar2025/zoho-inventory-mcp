# What Broke (and How It Was Fixed)

Engineering record of every real failure found during builds, live evals, code
audit, and AWS deployment, along with the fix and verification signal.

## 1. Zoho Inventory API and integration bugs

| Issue | Evidence / root cause | Fix |
| --- | --- | --- |
| Order lookup by SO number failed with 404 | Recorded in `logs/audit.jsonl` (`2026-10-02T04:47:20`): `orders_get_sales_order({"salesorder_id": "SO-00005"})` returned `not found: /salesorders/SO-00005`. The agent naturally passed the merchant order number instead of Zoho's internal id. | Fallback exact-match lookup by SKU, sales order number, or reference number (`7dac747`), with fallback search limit raised from `5` to `50` and pagination up to 5 pages. |
| Natural-language search returned 0 results | Zoho `search_text` matches whole phrases strictly (`"jaipur bedsheets"` returned 0 items live). | Token-based prefix matching with paginated local-scan fallback (`395a192`). |
| Stock fields missing on free-plan items | Live `/items` payload contains zero stock/quantity keys (`{}`) on free-plan API-created items. | Kept `stock_on_hand` optional in `models.Item` and documented the limitation honestly. |
| Org id key mismatch and write-scope 401 | `/organizations` returned `organization_id` (not `id`). Seeding write scopes required both `READ` and `CREATE` or list-before-create failed with HTTP 401 code 57. | Updated `scripts/get_refresh_token.py` and `scripts/seed_demo_data.py`. Seed script also confirms orders older than 4 days to reproduce the 10 confirmed + 2 draft state. |
| Errors hidden inside HTTP 200 | Zoho returns OAuth rejections and API errors inside HTTP 200 JSON (`error` or `code != 0`). | Explicit envelope validation in `auth.py` and `client.py`, plus `ValueError` guard for non-JSON responses. |

## 2. Silent eval and LLM bugs

| Issue | Evidence / root cause | Fix |
| --- | --- | --- |
| False-pass on `item_search_by_name` | In the Oct 2 eval report, `"Do we stock jaipur bedsheets?"` passed even though the model replied `"Sorry, we don't have any 'jaipur bedsheets'..."`, because `must_mention: ["Jaipur"]` matched the echoed prompt. | Added `must_mention_any` and `must_not_mention` in `evals/run_evals.py` and tightened `evals/cases.yaml` to require `LK-BED-001` or `1899` and reject refusal phrases. |
| Currency guessed as `$` instead of INR | Zoho list returns `currency_code: "INR"` and detail returns `currency_code` plus `currency_symbol` (never `currency`). `SalesOrder.currency` was always `None`, so Nova 2 Lite guessed `$` in `evals/report.md` and `docs/demo/console.png`. | Mapped `currency_code` (with `AliasChoices("currency_code", "currency")`) and `currency_symbol` in `models.py`, updated system prompt, and asserted `must_not_mention: ["$"]` in evals. |
| LLM arithmetic hallucination on order sum | Tightening `confirmed_order_value` to assert the real Zoho sum (`24,977`) caught Nova 2 Lite returning `$19,977` previously and `24,773` on the first tightened run (off by Rs. 204). | Moved summation into deterministic Python (`page_total`, `page_total_currency`, and `all_matching_total` in `tools.py`) following "models propose, code decides". Eval now passes `16/16` (`Rs. 24,977.00`). |

## 3. Code audit and security hardening

| File | Gap caught | Fix |
| --- | --- | --- |
| `src/zoho_inventory_mcp/rate_limiter.py` | `acquire()` had no `asyncio.Lock` or semaphore: two concurrent callers yielding at `await self._sleep(wait)` could overwrite `_next_slot` and fire concurrently. | Added atomic `asyncio.Lock` in `acquire()` and `asyncio.Semaphore(1)` in `slot()`, used around every HTTP attempt in `client.py`. |
| `src/zoho_inventory_mcp/auth.py` | `force_refresh=True` bypassed the cache check inside the lock, so 5 concurrent 401s would trigger 5 sequential refreshes. | Added `failed_token` parameter so callers that waited on the lock reuse an already-rotated token. |
| `src/zoho_inventory_mcp/client.py` | Raw URL interpolation of `item_id` and `salesorder_id`, unvalidated `status`, and inconsistent backoff index (`429` used 0-based while `5xx`/network incremented first). | Added `_validate_and_encode_id()` (blocks `/`, `\`, `..`, `?`, `#`, whitespace), `ALLOWED_ORDER_STATUSES` allowlist, and consistent 0-based backoff across all retries. |
| `src/zoho_inventory_mcp/audit.py` | Logged raw customer search queries (`orders_search_sales_orders`) and had no defensive secret-key scrubbing. | Redacted customer search `query` to `[redacted sha256:<8> len:<n>]` and scrubbed secret-like keys by default; added `emit_stdout` for CloudWatch capture on Lambda. |
| `console/static/console.js` | Forced green `dot-ok` even when `aggregate.errors > 0`, and overwrote `stat-avg` with the latest turn instead of cumulative session average. | Show red `dot-err` with error count on tool errors, compute cumulative weighted average, and enforce `maxlength="280"` in `index.html`. |

## 4. AWS Lambda hosting (502 root causes and security architecture)

Three separate root causes blocked the original Lambda deployment:

1. **Anonymous Lambda Function URLs return 403** on this AWS account (even with `AuthType: NONE` and resource policy). Fixed by routing `/api/*` through API Gateway REST proxy behind CloudFront.
2. **Handler mismatch (`Runtime.ImportModuleError`)**: `infra/template.yaml` declared `Handler: handler.handler` while `infra/build_lambda.py` packaged `console/handler.py`. Fixed by setting `Handler: console.handler.handler`.
3. **Subprocess and wheel drift**: `console/backend.py` spawned `python -m zoho_inventory_mcp` over stdio, which failed in Lambda, and the cached manylinux bundle contains `mcp 1.10.1` (without `mcp.server.mcpserver`, added in `mcp 2.x`). Fixed by extracting the six operations into transport-agnostic `src/zoho_inventory_mcp/tools.py` and adding `ZOHO_TOOL_MODE=inprocess` (Strands `@tool` wrappers sharing warm-container token caching and pacing).

Additional AWS security and cost-safety controls added:

- Zoho credentials stored in **SSM Parameter Store `SecureString` (Standard tier, $0/month)** instead of Lambda env vars or CloudFormation parameters/state.
- **Private S3 console bucket** (`BlockPublicAcls/Policy/Ignore/Restrict = true`, SSE AES256) accessible only via **CloudFront Origin Access Control (OAC)**; deploy bucket also private with AES256. Direct S3 access verified `403`.
- **DynamoDB atomic quota guard** (`PAY_PER_REQUEST`, TTL auto-expiry): max `40` requests/day globally and `10` requests/hour per salted SHA-256 hashed IP (no raw IP stored), fail-closed on errors.
- **Prompt and token caps**: max `280` input chars (`HTTP 400`), Bedrock `max_tokens=450`.
- **Lambda `ReservedConcurrentExecutions: 2`** and **CloudWatch log retention: 7 days**.
- **Security response headers**: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, strict CSP.
- **Least-privilege IAM**: fixed foundation model ARN pattern (`amazon.nova-*` dot instead of slash), scoped SSM read to `/zohomcp/dev/zoho`, scoped DynamoDB to `UpdateItem` on `zohomcp-dev-quota` only.
- **Teardown hygiene**: `infra/teardown.py` lazy-inits `boto3` and removes the stack, both buckets, and the SSM parameter.
- **Region co-location and HTTP pooling (`ap-south-1` Mumbai)**: Initial deploy inherited `us-east-1` (Virginia), adding cross-ocean latency to Zoho IN (`zohoapis.in`), and `inprocess` mode created a fresh `httpx.AsyncClient` per tool call. Moving blue-green to `ap-south-1` (region-suffixed global resource names, S3 `LocationConstraint` fix for non-`us-east-1` buckets) and running `ToolService` on a persistent daemon event loop with pooled keep-alive dropped `orders_search_sales_orders` from `2,113 ms` to `259 ms`, `orders_list_sales_orders` from `810 ms` to `215 ms`, cold-start 3-tool avg from `1,375 ms` to `450 ms`, and warm single-tool turns to `1.79s`. Old `us-east-1` stack was torn down cleanly after verification.

