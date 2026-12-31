# AWS Hosting Stack (Hardened & Live)

A CloudFormation stack hosting the LoomKart merchant ops console securely on AWS
with zero Docker and minimal cost:

- **Static UI:** Private S3 bucket (`AES256`, all public access blocked) behind
  **CloudFront Origin Access Control (OAC)**.
- **Backend API:** API Gateway REST proxy (`/api/*`) in front of Python 3.12
  Lambda running FastAPI via Mangum with **`ZOHO_TOOL_MODE=inprocess`** (no stdio
  child process, no `mcp 2.x` import needed inside Lambda).
- **Secrets:** Read-only Zoho OAuth credentials live in **AWS SSM Parameter Store
  `SecureString` (Standard tier, $0/month)**. No secrets appear in Lambda env
  vars, CloudFormation parameters, template files, logs, or git.
- **Cost and abuse protection:**
  - DynamoDB `PAY_PER_REQUEST` table (`zohomcp-dev-quota`, TTL enabled) enforcing
    `40` requests/day globally and `10` requests/hour per salted SHA-256 hashed IP
    (fail-closed if quota storage errors).
  - Hard prompt length limit (`280` chars, `HTTP 400`) and Bedrock `max_tokens=450`.
  - Lambda `ReservedConcurrentExecutions: 2`.
  - CloudWatch LogGroup retention fixed at `7` days.
- **Security headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, and strict CSP (`default-src 'self'`).

## Live URL

- Public Console (`ap-south-1` Mumbai): `https://d2icybmz6ypn9m.cloudfront.net`
- Health endpoint: `https://d2icybmz6ypn9m.cloudfront.net/api/health`

## Region & latency notes (`ap-south-1` vs initial `us-east-1`)

Migrated blue-green from `us-east-1` (Virginia) to `ap-south-1` (Mumbai) next to Zoho Inventory IN (`zohoapis.in`) and switched `inprocess` mode to a persistent daemon event loop with a pooled `httpx.AsyncClient`. Measured live:

| Operation | `us-east-1` (fresh client/call) | `ap-south-1` (pooled loop) |
| --- | --- | --- |
| `orders_search_sales_orders` | `2,113 ms` | `259 ms` |
| `orders_list_sales_orders` (confirmed) | `810 ms` | `215 ms` |
| `orders_get_sales_order` (direct ID) | `1,006 ms` | `462 ms` |
| Cold-start 3-tool turn | `7.4s` (`1,375 ms` avg tool) | `4.9s` (`450 ms` avg tool) |
| Warm single-tool turn (`Rs. 24,977.00`) | `2.4s` | `1.79s` |

All globally unique resource names (S3 buckets, CloudFront OAC, CloudFront Function, IAM role) include `${AWS::Region}` so cross-region blue-green deploys never collide.

## What blocked the original deployment (resolved)

1. **Anonymous Lambda Function URLs return 403** on this account, so traffic
   routes through API Gateway REST proxy.
2. **Handler mismatch (`Runtime.ImportModuleError`)**: `template.yaml` specified
   `handler.handler` while `build_lambda.py` packaged `console/handler.py`
   (fixed to `console.handler.handler`).
3. **Subprocess and `mcp` version drift**: spawning `python -m zoho_inventory_mcp`
   failed on Lambda, and the cached manylinux bundle ships `mcp 1.10.1` (without
   `mcp.server.mcpserver`). Extracting `src/zoho_inventory_mcp/tools.py` and
   adding `inprocess` mode in `agent/runner.py` resolved both cleanly while
   keeping local stdio MCP unchanged.

Full write-up in [docs/06-WHAT-BROKE.md](../docs/06-WHAT-BROKE.md).

## Files

| File | Purpose |
| --- | --- |
| `template.yaml` | Hardened CloudFormation stack (private S3 + OAC, CloudFront, API GW, Lambda, SSM IAM, DynamoDB quota, 7-day log retention) |
| `build_lambda.py` | Repacks `bundle.zip` reusing cached manylinux wheels by default (0 MB download); pass `--fresh` to reinstall wheels |
| `deploy.py` | Uploads Zoho creds to SSM `SecureString`, keeps buckets private, runs two-phase CFN deploy (neutral `aws.amazon.com` placeholder then API GW origin), restages API GW, invalidates CloudFront, verifies `/api/health` |
| `teardown.py` | Lazy-inits `boto3`, empties/deletes both buckets, deletes the stack, and deletes `/zohomcp/dev/zoho` SSM parameter |

## Account constraints learned (probe-verified)

1. Anonymous Lambda Function URL invokes: blocked (403).
2. Early-validation hook rejects stage throttling on `AWS::ApiGateway::Stage`
   and unresolvable custom-origin domains (hence the two-phase deploy).

## Usage

```bash
.venv/Scripts/python infra/deploy.py --region ap-south-1
.venv/Scripts/python infra/teardown.py --yes --region ap-south-1
```
