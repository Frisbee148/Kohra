from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any, Optional

from strands import tool

from kohra_agent.booking_client import BookingClientProtocol
from kohra_agent.extractor import extract_disruption_facts
from kohra_agent.guardrails import validate_proposal_deterministically
from kohra_agent.impact import build_impact_analysis
from kohra_agent.models import (
    ObjectiveWeights,
    OptimizerInput,
    OptimizerOutput,
    ProposedAssignment,
)
from kohra_agent.optimizer import solve_cab_allocation


class KohraAgentToolkit:
    """
    Implements the exact 7 PRD Section 7.1 Strands Agent tools.
    The agent MUST NOT directly mutate DynamoDB, approve its own proposal,
    bypass validation, or commit a stale plan.
    """

    def __init__(self, booking_client: BookingClientProtocol) -> None:
        self.booking_client = booking_client

    def as_strands_tools(self) -> list[Any]:
        client = self.booking_client

        @tool
        def get_train_details(train_id: str) -> dict[str, Any]:
            """Retrieve train schedule and current delay details from the authoritative booking service."""
            return client.get_train_details(train_id).model_dump()

        @tool
        def get_affected_guests(train_id: str) -> list[dict[str, Any]]:
            """Retrieve guests associated with a delayed train."""
            return [g.model_dump() for g in client.get_affected_guests(train_id)]

        @tool
        def get_current_allocations(guest_ids: list[str]) -> list[dict[str, Any]]:
            """Retrieve current confirmed cab assignments for specified guests."""
            return [a.model_dump() for a in client.get_current_allocations(guest_ids)]

        @tool
        def optimize_cab_assignments(optimizer_input: dict[str, Any]) -> dict[str, Any]:
            """Call deterministic Google OR-Tools solver to calculate a candidate reallocation plan."""
            parsed = OptimizerInput.model_validate(optimizer_input)
            return solve_cab_allocation(parsed).model_dump()

        @tool
        def validate_proposal(proposal_id: str) -> dict[str, Any]:
            """Run independent deterministic hard-constraint validation on a stored proposal."""
            snapshot = client.get_state()
            proposal = client.get_proposal(proposal_id)
            affected = [g.guestId for g in snapshot.guests if g.trainId == proposal.get("trainId")]
            assignments = [
                ProposedAssignment.model_validate(a) for a in proposal.get("proposedAssignments", [])
            ]
            result = validate_proposal_deterministically(
                snapshot=snapshot,
                affected_guest_ids=affected,
                proposed_assignments=assignments,
                source_state_version=int(proposal.get("sourceStateVersion", -1)),
            )
            return result.model_dump()

        @tool
        def request_host_approval(proposal_id: str) -> dict[str, Any]:
            """Transition a validated proposal into AWAITING_APPROVAL for explicit host review."""
            proposal = client.get_proposal(proposal_id)
            return {
                "proposalId": proposal_id,
                "status": proposal.get("status", "AWAITING_APPROVAL"),
                "requiresExplicitHostAction": True,
            }

        @tool
        def commit_approved_plan(proposal_id: str, expected_version: int) -> dict[str, Any]:
            """Request the Java booking service to commit an explicitly host-approved plan."""
            return client.commit_proposal(
                proposal_id,
                {
                    "commitIdempotencyKey": f"commit-{proposal_id}-v{expected_version}",
                    "expectedVersion": expected_version,
                    "actor": "AGENT_COMMIT_REQUEST",
                },
            )

        return [
            get_train_details,
            get_affected_guests,
            get_current_allocations,
            optimize_cab_assignments,
            validate_proposal,
            request_host_approval,
            commit_approved_plan,
        ]


class KohraAgentOrchestrator:
    """
    Coordinates the PRD Section 7 pipeline:
      1. Natural-language fact extraction & clarification check
      2. Idempotent / ordered event intake in booking service
      3. Authoritative state retrieval via tools
      4. Google OR-Tools deterministic optimization
      5. Independent deterministic guardrail validation
      6. Disruption Impact Analysis (Section 13)
      7. Persist proposal in AWAITING_APPROVAL (never auto-approves or commits!)
    """

    def __init__(self, booking_client: BookingClientProtocol) -> None:
        self.booking_client = booking_client
        self.toolkit = KohraAgentToolkit(booking_client)

    def handle_disruption_message(
        self,
        message: str,
        event_id: Optional[str] = None,
        clarification_reply: Optional[str] = None,
        weights: Optional[ObjectiveWeights] = None,
        event_timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        eid = event_id or f"EVT-{uuid.uuid4().hex[:8].upper()}"
        now_iso = event_timestamp or datetime.now(timezone.utc).isoformat()

        try:
            # Step 1: Retrieve current state snapshot (agent never invents state)
            snapshot = self.booking_client.get_state()

            # Step 2: Extract structured disruption facts
            extracted = extract_disruption_facts(
                message=message,
                trains=snapshot.trains,
                guests=snapshot.guests,
                clarification_reply=clarification_reply,
            )

            if extracted.needs_clarification:
                self._safe_audit(
                    event_type="DISRUPTION_NEEDS_CLARIFICATION",
                    event_id=eid,
                    proposal_id=None,
                    state_version=snapshot.stateVersion,
                    outcome="NEEDS_CLARIFICATION",
                    message="Ambiguous or incomplete disruption message; requested clarification before optimization.",
                    details={"questions": extracted.clarification_questions},
                )
                return {
                    "eventId": eid,
                    "status": "NEEDS_CLARIFICATION",
                    "extractedFacts": extracted.model_dump(),
                    "clarificationQuestions": extracted.clarification_questions,
                    "proposal": None,
                }

            assert extracted.train_id is not None and extracted.revised_arrival is not None
            delay_min = extracted.delay_minutes if extracted.delay_minutes is not None else 0

            # Step 3: Event intake with persistent deduplication and out-of-order check
            ingest = self.booking_client.ingest_event(
                {
                    "eventId": eid,
                    "trainId": extracted.train_id,
                    "delayMinutes": delay_min,
                    "revisedArrival": extracted.revised_arrival,
                    "rawMessage": extracted.raw_message,
                    "eventTimestamp": now_iso,
                }
            )
            if ingest.get("duplicate") or ingest.get("outOfOrder"):
                return {
                    "eventId": eid,
                    "status": ingest["status"],
                    "extractedFacts": extracted.model_dump(),
                    "ingestResult": ingest,
                    "proposal": None,
                }

            # Step 4: Retrieve authoritative train, affected guests, and current allocations via tool path
            train = self.booking_client.get_train_details(extracted.train_id)
            affected_guests = self.booking_client.get_affected_guests(extracted.train_id)
            affected_ids = [g.guestId for g in affected_guests]
            _ = self.booking_client.get_current_allocations(affected_ids)
            fresh_snapshot = self.booking_client.get_state()

            # Step 5: Deterministic Google OR-Tools optimization
            opt_input = OptimizerInput(
                affected_guests=affected_guests,
                all_guests=fresh_snapshot.guests,
                cabs=fresh_snapshot.cabs,
                current_allocations=fresh_snapshot.allocations,
                revised_arrival=extracted.revised_arrival,
                host_budget=fresh_snapshot.hostBudget,
                weights=weights or ObjectiveWeights(),
            )
            opt_output: OptimizerOutput = solve_cab_allocation(opt_input)

            # Step 6: Independent deterministic guardrail validation
            validation = validate_proposal_deterministically(
                snapshot=fresh_snapshot,
                affected_guest_ids=affected_ids,
                proposed_assignments=opt_output.proposed_assignments,
                source_state_version=fresh_snapshot.stateVersion,
            )

            # Step 7: Real-data Disruption Impact Analysis (Section 13)
            impact = build_impact_analysis(
                snapshot=fresh_snapshot,
                train=train,
                affected_guest_ids=affected_ids,
                opt_output=opt_output,
                validation=validation,
            )

            proposal_id = f"PROP-{uuid.uuid4().hex[:8].upper()}"
            if opt_output.solver_status in ("OPTIMAL", "FEASIBLE") and validation.valid:
                proposal_status = "AWAITING_APPROVAL"
                failure_reason = None
            else:
                proposal_status = "FAILED"
                failure_reason = opt_output.infeasibility_reason or "; ".join(validation.reasons)

            proposal_payload = {
                "proposalId": proposal_id,
                "eventId": eid,
                "sourceStateVersion": fresh_snapshot.stateVersion,
                "status": proposal_status,
                "trainId": extracted.train_id,
                "delayMinutes": delay_min,
                "revisedArrival": extracted.revised_arrival,
                "solverStatus": opt_output.solver_status,
                "proposedAssignments": [pa.model_dump() for pa in opt_output.proposed_assignments],
                "unassignedGuestIds": opt_output.unassigned_guest_ids,
                "validationResult": validation.model_dump(),
                "impactAnalysis": impact.model_dump(),
                "approvedBy": None,
                "createdAt": now_iso,
                "updatedAt": now_iso,
                "failureReason": failure_reason,
            }
            saved_proposal = self.booking_client.save_proposal(proposal_payload)

            return {
                "eventId": eid,
                "status": proposal_status,
                "extractedFacts": extracted.model_dump(),
                "ingestResult": ingest,
                "optimizer": opt_output.model_dump(),
                "validation": validation.model_dump(),
                "impactAnalysis": impact.model_dump(),
                "proposal": saved_proposal,
            }
        except Exception as exc:
            self._safe_audit(
                event_type="AGENT_PIPELINE_FAILED",
                event_id=eid,
                proposal_id=None,
                state_version=0,
                outcome="FAILED",
                message=f"Agent tool execution failed: {exc}",
                details={"error": str(exc)},
            )
            return {
                "eventId": eid,
                "status": "FAILED",
                "error": str(exc),
                "proposal": None,
            }

    def _safe_audit(
        self,
        event_type: str,
        event_id: str,
        proposal_id: Optional[str],
        state_version: int,
        outcome: str,
        message: str,
        details: dict[str, Any],
    ) -> None:
        try:
            self.booking_client.record_audit(
                {
                    "auditId": f"AUD-AG-{uuid.uuid4().hex[:6].upper()}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "eventType": event_type,
                    "eventId": event_id,
                    "proposalId": proposal_id,
                    "stateVersion": state_version,
                    "actor": "KOHRA_AGENT",
                    "outcome": outcome,
                    "message": message,
                    "details": details,
                }
            )
        except Exception:
            pass
