# Zoho Inventory MCP Connector

[![CI](https://github.com/Prakhar2025/zoho-inventory-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Prakhar2025/zoho-inventory-mcp/actions/workflows/ci.yml)

A production-grade, read-only Model Context Protocol (MCP) connector that lets a commerce
agent read items and sales orders from a Zoho Inventory organization: full OAuth 2.0,
rate-limit handling, structured errors, an audit log, and an eval suite.

Built as the assignment submission for the **Forward Deployed Engineer, Agent Studio** role
at Razorpay.

Live hosted console: [https://d2icybmz6ypn9m.cloudfront.net](https://d2icybmz6ypn9m.cloudfront.net) (AWS `ap-south-1` Mumbai: private S3 + CloudFront OAC, API Gateway, Lambda in-process pooled mode, SSM `SecureString`, DynamoDB quota guard).

Demo video: [Watch 75-second walkthrough](https://github.com/user-attachments/assets/4be3b703-05f3-499e-9593-941cc8701109) (script in [docs/05-DEMO-VIDEO-SCRIPT.md](docs/05-DEMO-VIDEO-SCRIPT.md)).

## The merchant problem this solves

A D2C merchant runs their store on Zoho Inventory. They want an agent that answers their
team's questions directly: "what did Sneha Iyer buy?", "is the Jaipur bedsheet in stock?",
"which orders are still waiting for fulfillment?". Today every answer needs someone to log
into Zoho and click around. The connector is the missing pipe: it gives the agent safe,
read-only access to the merchant's own data, so the questions become one message instead
of a login, a search, and a screenshot.

## The demo, in 75 seconds

https://github.com/user-attachments/assets/4be3b703-05f3-499e-9593-941cc8701109

The video above the fold (1m 15s, narrated) walks through the problem, a live session of the
console answering three merchant questions while tool calls stream into the trace panel, and the
engineering that makes it trustworthy. Raw file in [docs/demo/zohomcp-demo.mp4](docs/demo/zohomcp-demo.mp4).

![Console answering merchant questions live](docs/demo/console.png)

## What ships in this repo

| Piece | What it is |
| --- | --- |
| Connector library | Async Zoho Inventory client: OAuth with `failed_token` single-flight refresh, `asyncio.Lock` + `Semaphore(1)` pacing, 429 backoff honoring Retry-After, URL-encoded ID validation, status allowlist, and deterministic `page_total` sums |
| MCP server | Six read-only tools over stdio (shared via `tools.py` with Lambda in-process mode), each annotated `readOnlyHint`, every call written to a PII-redacted JSONL audit log |
| Demo agent | Strands agent on AWS Bedrock (Nova 2 Lite, `max_tokens=450`) answering real merchant questions ([transcript](agent/transcript.md)) |
| Merchant console | One-page ops UI: chat with the agent while every tool call streams into a live trace panel, with error dots, cumulative averages, 280-char prompt cap, and security headers ([screenshot](docs/demo/console.png)) |
| AWS hosting stack | Hardened CloudFormation stack (private S3 + CloudFront OAC, API Gateway, Lambda in-process, SSM Standard `SecureString`, DynamoDB TTL quota guard, 7-day CloudWatch logs) in [infra/](infra/README.md) |
| Eval suite | 16 tightened merchant questions (including negative assertions and currency/sum checks): [16/16 pass](evals/report.md) |
| Test suite | 60 hermetic unit tests (mocked HTTP, concurrency, auth rotation, ID validation, PII redaction, quota guard), plus live and protocol-level smoke scripts |

## Quickstart (about 10 minutes)

Prerequisites: Python 3.12, a free Zoho account, no credit card. No Docker needed.

1. Clone and install:

   ```bash
   git clone https://github.com/Prakhar2025/zoho-inventory-mcp.git
   cd zoho-inventory-mcp
   py -3.12 -m venv .venv && source .venv/Scripts/activate
   pip install -e ".[dev,agent,evals]"
   ```

2. Create a free Zoho Inventory org on the India data center
   (zoho.com/in/inventory, choose the Free plan).

3. At api-console.zoho.in create a **Self Client**, and put its id and secret in `.env`
   (copy from `.env.example`).

4. In the Self Client's "Generate Code" tab, paste the read-only scope string printed by:

   ```bash
   python scripts/get_refresh_token.py
   ```

   Generate a 10-minute code, then exchange it:

   ```bash
   python scripts/get_refresh_token.py <grant_code>
   ```

   The script saves a long-lived refresh token and your org id into `.env`.

5. Seed a fictional catalog (customers, items, orders; needs one more generated code with
   the write scopes the script prints):

   ```bash
   python scripts/seed_demo_data.py <grant_code>
   ```

6. Verify the connector, then drive it as an agent:

   ```bash
   python scripts/smoke_live.py      # list and search against the live org
   python scripts/smoke_mcp.py       # boots the MCP server, connects a real MCP client
   python agent/demo.py              # Bedrock agent answers 3 merchant questions
   python evals/run_evals.py         # 16 scored merchant cases
   ```

Any MCP client can also use the server directly: run `python -m zoho_inventory_mcp` and
point the client at it over stdio.

### Merchant console

```bash
.venv/Scripts/python -m uvicorn console.backend:app --port 8630
```

Open http://127.0.0.1:8630. Chat with the agent on the left; on the right, every tool
call streams in live with its arguments and durations, and session stats aggregate from
the same numbers the audit log records. No build step: the console is hand-crafted
HTML/CSS/JS served by the FastAPI backend, because a demo harness should not need a
node_modules folder.

## Architecture

```mermaid
flowchart LR
    A["Demo agent<br/>Strands on AWS Bedrock"] -->|"MCP (stdio)"| B["MCP server<br/>6 read-only tools"]
    B --> C["Connector library<br/>OAuth, pacing, retries,<br/>error taxonomy"]
    C -->|"HTTPS, OAuth 2.0"| D["Zoho Inventory<br/>IN data center"]
```

Design decisions worth reading: [docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md) and
[docs/04-DECISIONS.md](docs/04-DECISIONS.md). The short version:

- **Read-only by design.** The OAuth scopes, the tool annotations, and the capabilities doc
  all enforce and declare that this connector can never mutate merchant data.
- **Rate limits enforced twice.** Calls are serialized with spacing client-side (the free
  plan allows 5 concurrent), and any server 429 is honored via Retry-After with exponential
  backoff and jitter.
- **Friendly identifiers.** Orders are fetched by internal id, SO number, or merchant
  reference; items by id or SKU. Agents think in merchant terms, so the tools do too.
- **Structured errors, not stack traces.** Rate-limit errors carry `retry_after_seconds`;
  auth errors tell the agent to stop.

## Quality signals

- 60 unit tests, fully hermetic (no network), covering token refresh races and 401 rotation dedup, `asyncio.Lock` + `Semaphore(1)` pacing, retry policy, pagination fallback, ID path-injection guards, currency mapping, deterministic totals, PII redaction, and quota caps.
- 16 tightened eval cases scored against the live agent on Bedrock: expected tools used, grounded facts (`must_mention` / `must_mention_any`), and negative checks (`must_not_mention` for refusals and `$` guesses). Current run: 16/16 ([report](evals/report.md)).
- What broke and how every failure was fixed: [docs/06-WHAT-BROKE.md](docs/06-WHAT-BROKE.md).
- Protocol smoke: a real MCP client initializes a session over stdio, lists the six tools, and calls them against the live org.

## What the agent can and cannot do

The required short document is [docs/CAPABILITIES.md](docs/CAPABILITIES.md). The headline:
the agent can read the catalog and sales orders six ways, and it can never write, never
touch another organization, and never leave an untraced call behind.

## Limitations, honestly

- Zoho free-plan orgs do not expose stock levels for API-created items, so stock answers
  depend on the org's inventory tracking settings (fields stay optional in the models).
- The connector is single-org by design; a multi-tenant deployment adds an id-to-token map
  and per-tenant rate budgets (sketched in the architecture doc).
- All demo data is fictional. The seeding token has write scopes and should be revoked
  after seeding; the connector itself holds read-only scopes only.
- Local stdio transport suits single-user use; a hosted deployment would run the same
  server as a streamable HTTP endpoint behind authentication.

## How impact would be measured

Deployed for a merchant, this connector's value shows up in three numbers:

1. **Deflection rate**: share of merchant questions answered by the agent with zero human
   lookup (measured against the audit log: questions answered without escalation).
2. **Time to answer**: seconds from question to cited answer, versus minutes of manual
   Zoho lookups.
3. **Coverage**: which question types the six tools cover, and which new tools (for
   example shipments or invoices) would raise coverage next.
