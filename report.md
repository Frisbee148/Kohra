# Kohra — Unimplemented Features & Gap Analysis Report

**Baseline Reference:** `Kohra_PRD_v2_0.pdf` (PRD v2.0)  
**Repository State:** Working local end-to-end MVP (`booking-service` Java 21 + `agent-service` Python/OR-Tools/Strands + `frontend` React/Vite/Tailwind, 36 automated tests passing).  
**Purpose:** Track every PRD requirement, AWS cloud integration, reliability edge case, and roadmap item that is **not yet implemented** or only partially wired (local-only).

---

## 1. AWS Cloud Infrastructure & Deployment (PRD Sections 6, 7, 11)

The current base version runs completely end-to-end locally with zero AWS credentials required. The following AWS services from the PRD architecture still need cloud provisioning and live runtime wiring:

| Area | PRD Requirement | Current Status | What Remains to Implement |
| --- | --- | --- | --- |
| **Database (Amazon DynamoDB)** | Authoritative persistent operational records, conditional writes, and transactions (Sections 6, 8.2) | `DynamoDbCommitAdapter` implements conditional `TransactWriteItems` and is unit-tested with mocks; `infra/dynamodb-tables.json` defines the schema. Runtime defaults to `LocalTransactionalBookingRepository` (in-memory). | Implement full `DynamoDbBookingRepository` (all CRUD reads/writes, `loadSampleData`, `allocateSeats`, event/commit idempotency lookups, audit queries) selectable via `STORAGE_BACKEND=dynamodb`, plus integration tests against DynamoDB Local / AWS DynamoDB. |
| **Event Messaging (Amazon SQS FIFO)** | Ordered event delivery and deduplication (Sections 6, 7 Stage 3, 8.3) | Deduplication and out-of-order checks are implemented in the Java booking service; HTTP intake is synchronous. | Provision an SQS FIFO queue (with `MessageGroupId` per train/wedding and `MessageDeduplicationId`), add an API producer Lambda/endpoint that enqueues disruption events, and wire a consumer worker to process queued events asynchronously. |
| **Approval Workflow (AWS Step Functions)** | Explicit workflow state machine pausing for host approval (Sections 6, 7 Stage 7, 9) | ASL definition exists in `infra/step-functions-approval.asl.json`, and approval/commit transitions work directly over HTTP. | Deploy the Step Functions state machine, wire `waitForTaskToken` callbacks (`SendTaskSuccess` / `SendTaskFailure`) from the host Approve/Reject API endpoints, and persist task tokens per proposal. |
| **Serverless Compute & Entry Point (AWS Lambda + API Gateway)** | Serverless backend entry point without always-on EC2 (Sections 6, 7 Stage 2) | Services currently run as local HTTP servers (Javalin `:8080`, FastAPI/Uvicorn `:8000`). | Package Java booking service (SnapStart / Lambda handler) and Python agent service (Mangum / Lambda container or zip), expose behind Amazon API Gateway (HTTP/REST API), and add Infrastructure-as-Code (AWS SAM, CDK, or Terraform). |
| **Authorization (AWS Verified Permissions / Cedar)** | Policy-based host authorization if feasible (Sections 6, 11) | Static shared host token (`KOHRA_HOST_TOKEN`) checks host approval/rejection requests. | Author Cedar policies (e.g., permitting `approve`/`reject` only for `Host` principals and forbidding `Agent` principals from calling commit/approve directly) and integrate AWS Verified Permissions or a local Cedar evaluator. |
| **Cost Controls & Cloud Observability (CloudWatch / AWS Budgets)** | Budget alerts, structured logging without unnecessary PII (Section 11) | Standard console logging and application-level audit trail exist. | Configure AWS Budgets alert thresholds, structured JSON logs with correlation IDs (`eventId`, `proposalId`, `stateVersion`) to CloudWatch Logs with PII redaction, and Lambda/Step Functions alarms. |

---

## 2. AI Agent & LLM Orchestration Gaps (PRD Sections 6, 7)

| Feature | Current Status | What Remains to Implement |
| --- | --- | --- |
| **Live Strands `Agent` + Amazon Bedrock Nova Reasoning Loop** | All 7 PRD Section 7.1 tools are defined with `@tool` in `agent-service/src/kohra_agent/agent.py`, and Bedrock Nova Converse extraction is wired behind `LLM_PROVIDER=bedrock` in `extractor.py`. Default execution runs a deterministic orchestration pipeline (`LLM_PROVIDER=local`). | Wire a live `strands.Agent(model=BedrockModel(...), tools=...)` execution mode with bounded step limits (Section 11), strict tool-call audit logging, and end-to-end tests against Bedrock Nova (or mocked Bedrock responses verifying multi-step tool calling and bounded agent steps). |
| **Clarification Session Persistence** | Clarification works in-session via the frontend passing original message + follow-up reply together. | Persist `NEEDS_CLARIFICATION` state and conversation context server-side (keyed by `eventId` / `sessionId`) so multi-turn clarifications survive page reloads or asynchronous SQS processing. |
| **Guest-Specific Partial Disruption Extraction** | Extractor matches trains and mentions guest names, then replans all guests on the delayed train. | Support natural-language disruptions affecting only a subset of guests (e.g., *"Rajesh Sharma's family missed the Bhopal Shatabdi and is arriving at 13:00"*) without needlessly replanning unaffected guests on the same train. |

---

## 3. Workflow, Reliability & Failure-Mode Gaps (PRD Sections 8, 9, 12)

| Feature | Current Status | What Remains to Implement |
| --- | --- | --- |
| **Proposal Expiration (`EXPIRED` State)** | `ProposalStatus.EXPIRED` enum exists in Java and in the Step Functions ASL timeout branch (`1800s`), but local execution does not automatically expire aged proposals. | Add a `expiresAt` timestamp on every proposal and enforce expiration checks during approval/commit (plus background/lazy transition to `EXPIRED`). |
| **Optimizer Timeout Failure Test** | `time_limit_seconds` is configurable in `OptimizerInput` and `TIMEOUT_OR_UNKNOWN` is handled in `optimizer.py`, but no automated test explicitly triggers a solver timeout. | Add a deterministic test verifying `TIMEOUT_OR_UNKNOWN` handling (e.g., via solver status injection or complex constrained instance with minimal time limit) and confirm it transitions the proposal to `FAILED` without mutating state. |
| **Booking Service Timeout & Safe Retry Test** | Tool failure (`RuntimeError("Simulated booking service timeout")`) is tested at the agent layer, and commit idempotency is tested at the Java layer. | Add an HTTP-level retry test verifying that a transient network timeout during `commit_approved_plan` can be safely retried with the exact same `commitIdempotencyKey` without duplicate booking mutations. |
| **API Security & PII Protection** | Open CORS and default dev host token are enabled for local development. | Add API authentication/authorization middleware, restrict CORS origins in production, and redact guest personal details from operational/application logs (PRD Section 11). |

---

## 4. Frontend & Demo UX Enhancements (PRD Sections 5.2, 10, 15)

| Feature | Current Status | What Remains to Implement |
| --- | --- | --- |
| **Configurable Objective Weight Controls ($\alpha, \beta, \gamma, \delta$)** | Backend optimizer and `/api/disruptions` API accept custom `weights`, using sensible defaults. | Add coordinator-adjustable priority sliders/presets in the UI (e.g., *Minimize Cost*, *Minimize Wait Time*, *Minimize Reassignments*) so hosts can tune soft constraints live. |
| **Proposal History Switcher** | Dashboard displays the active/latest proposal and all audit entries. | Add a dedicated proposal list/drawer so coordinators can inspect and compare previous `COMMITTED`, `REJECTED`, `STALE`, and `FAILED` proposals side by side. |
| **One-Click Stale Proposal Demo Action** | Stale proposal rejection is verified in JUnit tests and cross-service E2E tests (and works in UI if concurrency test is clicked before approving). | Add an explicit *"Simulate Concurrent State Change (Make Proposal Stale)"* helper button in the Reliability Demo panel to streamline Step 6 of the 3-minute demo (PRD Section 15). |
| **Manual Direct Booking / Release Controls in UI** | Backend supports `POST /api/bookings/allocate` and `DELETE /api/bookings/{allocationId}` (`FR-02`). | Expose manual cab seat assignment and release controls directly on cab cards in the dashboard. |

---

## 5. Out of Scope for Hackathon / Future Roadmap (PRD Sections 2.2 & 17)

These items are **explicitly excluded from the 4-day MVP** in PRD v2.0 and remain unimplemented by design:

- **Live Integrations:** Live Indian Railways / NTES APIs, live GPS tracking, live traffic routing, and real cab vendor booking/payment gateways.
- **Multi-Tenancy & Auth:** Multiple weddings and host accounts backed by Amazon Cognito.
- **Additional Wedding Logistics:** Hotel room reallocation, dinner/catering adjustments, or other event logistics.
- **Voice & Multilingual Input:** Hindi and English voice notes via Amazon Transcribe.
- **Automated Guest Notifications:** Outbound SMS/WhatsApp/Email notifications via Amazon SNS or SES.
- **Proactive Scheduling:** Periodic automated delay rechecks via Amazon EventBridge Scheduler.
- **Scale Benchmarking:** Load testing across 100 simulated weddings with published benchmark results.
- **Managed Agent Runtime:** Agent hosting and tracing via Amazon Bedrock AgentCore.

---

## 6. Recommended Implementation Priority (Next Steps)

1. **Complete `DynamoDbBookingRepository` + Docker Compose (DynamoDB Local)** so local dev and AWS share the exact same persistence code path.
2. **Add IaC (`infra/template.yaml` via AWS SAM or CDK)** deploying DynamoDB, SQS FIFO, Step Functions, API Gateway, and the Java + Python Lambdas.
3. **Wire Live Bedrock Nova + Strands `Agent` loop** behind `LLM_PROVIDER=bedrock` with bounded steps and fallback tests.
4. **Add Proposal `EXPIRED` enforcement + HTTP timeout/retry tests + UI Objective Weight controls** to round out all MVP polish items before demo recording.
