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
| [`infra/`](./infra) | AWS Step Functions ASL, DynamoDB Schema | Cloud workflow and single-table persistence definitions |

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

*(Optional AWS Bedrock Nova extraction)*: Set `LLM_PROVIDER=bedrock`, `AWS_REGION=us-east-1`, and `BEDROCK_MODEL_ID=amazon.nova-micro-v1:0` with valid AWS credentials. By default (`LLM_PROVIDER=local`), extraction runs deterministically offline for reproducible testing and demos.

---

## Running Tests

### 1. Java 21 Booking Service (13 JUnit 5 tests)
Covers sample data loading, simultaneous 2x2-seat concurrency race protection, approval gating, host authorization, stale proposal rejection, commit & event idempotency, out-of-order alert protection, independent guardian-child commit validation, DynamoDB conditional `TransactWriteItems`, and HTTP endpoints:
```bash
cd booking-service && mvn test
```

### 2. Python Agent, OR-Tools Optimizer & Guardrails (19 pytest tests)
Covers CP-SAT feasible/optimal/infeasible/budget/weight optimization, deterministic guardrail checks, natural-language extraction & clarification follow-up, 7 Strands agent tools, tool failure recovery, Section 13 `unavailable` metric integrity, and FastAPI endpoints:
```bash
cd agent-service && uv run pytest -v
```

### 3. React Coordinator Dashboard (4 Vitest + Testing Library tests & Production Build)
```bash
cd frontend && npm test && npm run build
```
