# Kohra — Feature Status & Gap Analysis Report

**Baseline Reference:** `Kohra_PRD_v2_0.pdf` (PRD v2.0)
**Purpose:** Track each PRD requirement beyond the original MVP: what is built, how it was checked, and what still needs an AWS account.

Deployed to AWS `ap-south-1` on 20 December 2026 and checked there: queue intake, host approval and rejection through Step Functions, clarification, stale refusal and the seat race. The live Bedrock agent is built but switched off, because the new account has no usable Bedrock token quota yet.

---

## 1. AWS Cloud Infrastructure (PRD Sections 6, 7, 11)

| Area | Status | Where | Remaining |
| --- | --- | --- | --- |
| DynamoDB persistence | Deployed | `DynamoDbBookingRepository`, `STORAGE_BACKEND=dynamodb` | — |
| SQS FIFO intake | Deployed | `messaging.py`, `worker.py`, Lambda `queue_handler` | — |
| Step Functions approval | Deployed | `workflow.py`, `step-functions-approval.asl.json` | — |
| Lambda + API Gateway + IaC | Deployed | `infra/template.yaml`, `BookingLambdaHandler`, `lambda_handlers.py` | — |
| Cedar / Verified Permissions | Deployed | `policies/kohra.cedar`, `authz.py` | — |
| Budgets, alarms, structured logs | Deployed, budget and email alerts off | `infra/template.yaml`, `observability.py`, `StructuredLog` | Redeploy with `ALERT_EMAIL` |

## 2. AI Agent & LLM Orchestration (PRD Sections 6, 7)

| Feature | Status | Notes |
| --- | --- | --- |
| Live Strands agent on Bedrock Nova | Code complete | Tested with the real `Agent` and `BedrockModel` against scripted Bedrock responses. Not yet run against live Nova |
| Clarification persistence | Done | Server-side sessions keyed by `eventId`; survives reloads and async processing |
| Guest-specific disruptions | Done | Replans only the named guests (plus guardian or child); asks when the message is ambiguous |

## 3. Workflow, Reliability & Failure Modes (PRD Sections 8, 9, 12)

| Feature | Status |
| --- | --- |
| Proposal expiration | Done: server-set `expiresAt`, enforced on approve and commit, swept in the background |
| Optimizer timeout test | Done |
| Commit timeout and safe retry test | Done, over HTTP with a deliberately lost response |
| API security and PII protection | Done: tokens, restricted CORS, production start-up checks, log field allow-list |

## 4. Frontend & Demo UX (PRD Sections 5.2, 10, 15)

| Feature | Status |
| --- | --- |
| Objective weight presets and sliders | Done |
| Proposal history and side-by-side comparison | Done |
| One-click stale proposal demo | Done |
| Manual seat assignment and release | Done, host authorization required |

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

## 6. Next Steps

1. Once Bedrock quota is available, redeploy with `LLM_PROVIDER=bedrock` and test the live agent.
2. Redeploy with `ALERT_EMAIL` set to get budget alerts and alarm emails.
3. Push the code so CI runs the DynamoDB Local suite.
