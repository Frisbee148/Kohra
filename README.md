# Kohra — AI-Powered Wedding Transportation Disruption & Replanning System

> **Core Product Principle:** The AI agent proposes. The optimizer calculates. Deterministic guardrails validate. The host approves. The booking service commits.

Kohra coordinates wedding guest cab pickups during winter fog train disruptions. Given a natural-language train delay alert, Kohra extracts structured facts (requesting clarification when ambiguous), retrieves authoritative state via tools, computes a constrained reallocation using **Google OR-Tools**, validates every hard constraint independently, presents a real-data **Disruption Impact Analysis**, and waits for explicit host approval before committing atomically through the **Java 21 Booking Service**.

> **Simulated Data Disclosure:** This MVP openly uses simulated train schedules, simulated wedding guests, and simulated cab vendors. It does not connect to live railway APIs or live cab booking/payment providers.

---

## Architecture

| Component | Stack | Responsibility |
| --- | --- | --- |
| [`booking-service/`](./booking-service) | Java 21, Maven, Javalin, AWS SDK v2 (DynamoDB) | Authoritative state, monotonic state versions, atomic capacity enforcement, idempotency, out-of-order alert protection, and DynamoDB conditional `TransactWriteItems` adapter |
| [`agent-service/`](./agent-service) | Python 3.13 (`uv`), Strands Agents, Google OR-Tools CP-SAT, Boto3 (Bedrock Nova), FastAPI | Natural-language delay intake & clarification, 7 PRD Strands tools, CP-SAT constrained optimization, independent deterministic guardrails, and Disruption Impact Analysis |
| [`frontend/`](./frontend) | React 19, Vite, TypeScript, Tailwind CSS v4 | Coordinator dashboard, disruption intake, side-by-side proposal comparison, explicit host approval gate, concurrency race demo, and audit history |
| [`infra/`](./infra) | AWS SAM, Step Functions ASL, Cedar / Verified Permissions | Complete AWS deployment: API Gateway, Lambda, SQS FIFO, Step Functions, DynamoDB, budgets and alarms |

### Hard Constraints Enforced (Optimizer + Independent Guardrails + Java Commit)
1. **Zero Cab Capacity Violations:** No cab ever exceeds actual seating capacity, even under concurrent seat requests.
2. **Guardian-Child Grouping:** Children are never separated from their designated guardian.
3. **Complete Coverage or Explicit Infeasibility:** Every affected guest is assigned, or the solver explicitly reports `INFEASIBLE` with a concrete explanation (never fabricates an invalid plan).
4. **Cab Availability Windows:** Pickups must fall within each cab's shift window.
5. **Host Budget:** Total active fleet cost must stay within host budget.
6. **Version Freshness & Approval Gate:** Proposals are bound to `sourceStateVersion`; stale proposals and unapproved/rejected proposals cannot be committed.

---

## Quick Start (Local Development)

### Prerequisites
- **Java 21** and **Apache Maven 3.9+**
- **Python 3.13** and **`uv`**
- **Node.js 22+** and **`npm`**

### Run All Services Together
```bash
chmod +x scripts/dev.sh
./scripts/dev.sh
```
Then open **http://localhost:5173** in your browser.

### Or Run Each Service Separately
```bash
# Terminal 1 — Java 21 Booking Service (:8080)
cd booking-service && mvn exec:java

# Terminal 2 — Python Agent & OR-Tools API (:8000)
cd agent-service && uv sync --python 3.13 && uv run uvicorn kohra_agent.api:app --port 8000

# Terminal 3 — React Coordinator Dashboard (:5173)
cd frontend && npm install && npm run dev
```

### Or Run on DynamoDB Local with Docker
```bash
docker compose up --build   # http://localhost:5173, bookings survive restarts
```

---

## Configuration

Everything below is optional; with nothing set, all services run locally without AWS.

| Variable | Service | Effect |
| --- | --- | --- |
| `STORAGE_BACKEND=dynamodb`, `DYNAMODB_TABLE`, `DYNAMODB_ENDPOINT` | booking | Persist to DynamoDB (set the endpoint only for DynamoDB Local) |
| `PROPOSAL_TTL_SECONDS` | booking | Approval window, default 1800 |
| `LLM_PROVIDER=bedrock`, `BEDROCK_MODEL_ID` | agent | Bedrock Nova extraction and the live Strands agent loop; falls back to the deterministic pipeline on any failure |
| `AGENT_MAX_TURNS`, `AGENT_MAX_TOOL_CALLS` | agent | Bounds on the live loop, default 8 and 12 |
| `DISRUPTION_QUEUE_URL` | agent | Queue events on SQS FIFO. Run the consumer with `uv run python -m kohra_agent.worker` |
| `APPROVAL_STATE_MACHINE_ARN` | agent | Run approvals through Step Functions |
| `VERIFIED_PERMISSIONS_POLICY_STORE_ID` | agent | Authorize with Verified Permissions instead of the built-in Cedar evaluator |
| `KOHRA_ENV=production` | both | Refuses to start on default tokens, requires authentication, turns demo endpoints off |
| `KOHRA_HOST_TOKEN`, `KOHRA_SERVICE_TOKEN` | both | Host approval secret; agent-to-booking secret |
| `KOHRA_API_TOKEN`, `KOHRA_ALLOWED_ORIGINS` | agent | Dashboard access token; comma-separated CORS origins |
| `VITE_API_BASE_URL` | frontend build | API URL when the dashboard is hosted separately |

## Deploy to AWS

Needs an AWS account with Bedrock access to Nova Micro in `ap-south-1`. Two ways, same result:

- **GitHub Actions:** add the repository secrets `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, then run the *Deploy to AWS* workflow.
- **Your machine:** with the AWS CLI, [SAM CLI](https://docs.aws.amazon.com/serverless-application-model/), Docker, Java 21 and Maven, run `ALERT_EMAIL=you@example.com ./scripts/deploy.sh`.

It prints the dashboard URL and where to find the two generated tokens: the dashboard access token and the host approval token. Set `DEMO_ENDPOINTS=false` for anything but a demo. Remove everything with `sam delete --stack-name kohra --region ap-south-1`.

---

## Running Tests

```bash
cd booking-service && mvn test        # JUnit; one contract suite covers both storage backends
cd agent-service && uv run pytest     # optimizer, guardrails, live agent, SQS, workflow, Cedar, infra checks
cd frontend && npm test && npm run build
```

The DynamoDB half of the Java suite runs when an endpoint is given:

```bash
docker compose up -d dynamodb
cd booking-service && DYNAMODB_TEST_ENDPOINT=http://localhost:8001 mvn test
```

GitHub Actions (`.github/workflows/ci.yml`) runs all of this, including DynamoDB Local and `cfn-lint`.
