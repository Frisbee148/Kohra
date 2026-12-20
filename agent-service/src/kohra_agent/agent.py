from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import uuid
from typing import Any, Optional

from strands import tool

from kohra_agent.authz import Action, Authorizer, LocalCedarAuthorizer, Principal, require
from kohra_agent.booking_client import BookingClientProtocol
from kohra_agent.extractor import extract_disruption_facts
from kohra_agent.guardrails import validate_proposal_deterministically
from kohra_agent.impact import build_impact_analysis
from kohra_agent.live_agent import LiveAgentRunner
from kohra_agent.models import (
    DisruptionImpactAnalysis,
    Guest,
    ObjectiveWeights,
    OptimizerInput,
    OptimizerOutput,
    ValidationResult,
)
from kohra_agent.observability import log_event
from kohra_agent.optimizer import solve_cab_allocation
from kohra_agent.workflow import ApprovalWorkflow, commit_key, validate_stored_proposal

OPEN_SESSION_STATUSES = frozenset({"QUEUED", "PROCESSING", "NEEDS_CLARIFICATION"})
SESSION_FIELDS = (
    "eventId", "status", "originalMessage", "clarificationReplies", "clarificationQuestions",
    "extractedFacts", "weights", "proposalId", "error",
)


def stopped_before_planning(session: dict[str, Any]) -> bool:
    """The attempt broke off (e.g. a service was down) without producing a proposal; retrying is safe."""
    return session["status"] == "FAILED" and not session.get("proposalId")


def is_settled(session: dict[str, Any]) -> bool:
    """A settled event must not be reopened by a repeated submission."""
    return session["status"] not in OPEN_SESSION_STATUSES and not stopped_before_planning(session)


class KohraAgentToolkit:
    """
    Implements the exact 7 PRD Section 7.1 Strands Agent tools.
    The agent MUST NOT directly mutate DynamoDB, approve its own proposal,
    bypass validation, or commit a stale plan.
    """

    def __init__(
        self,
        booking_client: BookingClientProtocol,
        authorizer: Optional[Authorizer] = None,
        principal: Principal = Principal.AGENT,
    ) -> None:
        self.booking_client = booking_client
        self.authorizer = authorizer or LocalCedarAuthorizer()
        self.principal = principal

    def as_strands_tools(self) -> list[Any]:
        client, authorizer, principal = self.booking_client, self.authorizer, self.principal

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
            return validate_stored_proposal(client, proposal_id)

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
            require(authorizer, principal, Action.COMMIT, client.get_proposal(proposal_id))
            return client.commit_proposal(
                proposal_id,
                {
                    "commitIdempotencyKey": commit_key(proposal_id, expected_version),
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


@dataclass(frozen=True)
class ReplanContext:
    """Facts fixed before any planning starts. Neither the solver nor a model can alter them."""

    event_id: str
    train_id: str
    delay_minutes: int
    revised_arrival: str
    scope: str
    affected_guests: list[Guest]
    weights: ObjectiveWeights


@dataclass
class PlanDraft:
    """One solved and validated plan, not yet stored."""

    proposal_id: str
    optimizer: OptimizerOutput
    validation: ValidationResult
    impact: DisruptionImpactAnalysis
    source_state_version: int
    validated_by_agent: bool = False

    @property
    def approvable(self) -> bool:
        return self.optimizer.solver_status in ("OPTIMAL", "FEASIBLE") and self.validation.valid

    @property
    def status(self) -> str:
        return "AWAITING_APPROVAL" if self.approvable else "FAILED"

    @property
    def failure_reason(self) -> Optional[str]:
        if self.approvable:
            return None
        return self.optimizer.infeasibility_reason or "; ".join(self.validation.reasons)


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

    With a live_agent, a Bedrock model drives steps 3-5 through tools; without one, or if the model does
    not finish, the same functions run directly.
    """

    def __init__(
        self,
        booking_client: BookingClientProtocol,
        live_agent: Optional[LiveAgentRunner] = None,
        workflow: Optional[ApprovalWorkflow] = None,
        llm_provider: Optional[str] = None,
    ) -> None:
        self.booking_client = booking_client
        self.toolkit = KohraAgentToolkit(booking_client)
        self.live_agent = live_agent
        self.workflow = workflow
        self.llm_provider = llm_provider

    def handle_disruption_message(
        self,
        message: Optional[str] = None,
        event_id: Optional[str] = None,
        clarification_reply: Optional[str] = None,
        weights: Optional[ObjectiveWeights] = None,
        event_timestamp: Optional[str] = None,
        resume: bool = False,
    ) -> dict[str, Any]:
        """
        Set resume only when redelivering an event whose earlier attempt is known to have stopped: it
        allows work to continue past the duplicate check that the earlier attempt already passed.
        """
        eid = event_id or f"EVT-{uuid.uuid4().hex[:8].upper()}"
        occurred_at = event_timestamp or datetime.now(timezone.utc).isoformat()
        session: dict[str, Any] = {"eventId": eid, "originalMessage": message}

        try:
            # Step 0: Pick up the server-side conversation, if this event already has one
            stored = self.booking_client.get_session(eid) if event_id else None
            if stored and is_settled(stored):
                return {
                    "eventId": eid,
                    "status": "DUPLICATE_IGNORED",
                    "extractedFacts": stored.get("extractedFacts"),
                    "proposal": None,
                }
            if stored:
                session = stored
                resume = resume or stopped_before_planning(stored)
            replies = list(session.get("clarificationReplies") or [])
            if clarification_reply and not (resume and replies[-1:] == [clarification_reply]):
                replies.append(clarification_reply)
            original = session.get("originalMessage") or message
            if not original:
                raise ValueError("No message was given and no earlier conversation exists for this event")
            if weights is None and session.get("weights"):
                weights = ObjectiveWeights.model_validate(session["weights"])
            weights = weights or ObjectiveWeights()
            session.update(
                originalMessage=original, clarificationReplies=replies, weights=weights.model_dump(), error=None
            )

            # Step 1: Retrieve current state snapshot (agent never invents state)
            snapshot = self.booking_client.get_state()

            # Step 2: Extract structured disruption facts
            extracted = extract_disruption_facts(
                message=original,
                trains=snapshot.trains,
                guests=snapshot.guests,
                clarification_reply=" ".join(replies) or None,
                llm_provider=self.llm_provider,
            )
            session["extractedFacts"] = extracted.model_dump()
            session["clarificationQuestions"] = extracted.clarification_questions

            if extracted.needs_clarification:
                self._save_session(session, "NEEDS_CLARIFICATION")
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
                    "eventTimestamp": occurred_at,
                    "affectedGuestIds": extracted.affected_guest_ids,
                }
            )
            if ingest.get("outOfOrder") or (ingest.get("duplicate") and not resume):
                self._save_session(session, ingest["status"])
                return {
                    "eventId": eid,
                    "status": ingest["status"],
                    "extractedFacts": extracted.model_dump(),
                    "ingestResult": ingest,
                    "proposal": None,
                }
            if resume:
                finished = next((p for p in self.booking_client.list_proposals() if p["eventId"] == eid), None)
                if finished:
                    self._save_session(session, finished["status"], finished["proposalId"])
                    return {
                        "eventId": eid,
                        "status": finished["status"],
                        "extractedFacts": extracted.model_dump(),
                        "proposal": finished,
                    }
            self._save_session(session, "PROCESSING")

            # Steps 4-7: Plan (live agent or direct), then store the result
            context = ReplanContext(
                event_id=eid,
                train_id=extracted.train_id,
                delay_minutes=delay_min,
                revised_arrival=extracted.revised_arrival,
                scope=extracted.scope,
                affected_guests=self._affected_guests(extracted.train_id, extracted.affected_guest_ids),
                weights=weights,
            )
            draft, agent_run = self._plan(context)
            saved_proposal = self.booking_client.save_proposal(self._proposal_payload(context, draft))
            self._save_session(session, draft.status, draft.proposal_id)
            log_event(
                "PROPOSAL_SAVED",
                eventId=eid,
                proposalId=draft.proposal_id,
                stateVersion=draft.source_state_version,
                solverStatus=draft.optimizer.solver_status,
                valid=draft.validation.valid,
                status=draft.status,
            )
            if draft.approvable:
                self._start_approval_workflow(saved_proposal)

            return {
                "eventId": eid,
                "status": draft.status,
                "extractedFacts": extracted.model_dump(),
                "ingestResult": ingest,
                "optimizer": draft.optimizer.model_dump(),
                "validation": draft.validation.model_dump(),
                "impactAnalysis": draft.impact.model_dump(),
                "proposal": saved_proposal,
                "agentRun": agent_run,
            }
        except Exception as exc:
            log_event("AGENT_PIPELINE_FAILED", logging.ERROR, eventId=eid, errorType=type(exc).__name__)
            self._record_failure(session, exc)
            return {
                "eventId": eid,
                "status": "FAILED",
                "error": str(exc),
                "proposal": None,
            }

    def _affected_guests(self, train_id: str, scoped_ids: list[str]) -> list[Guest]:
        on_train = self.booking_client.get_affected_guests(train_id)
        if scoped_ids:
            return [g for g in on_train if g.guestId in scoped_ids]
        # Someone who already switched to their own arrival is not moved by the train's next delay
        return [g for g in on_train if g.revisedArrival is None]

    def _plan(self, context: ReplanContext) -> tuple[PlanDraft, dict[str, Any]]:
        if self.live_agent is None:
            return self._solve(context), {"mode": "deterministic", "toolCalls": []}

        def audit_tool_call(record: dict[str, Any]) -> None:
            self._safe_audit(
                event_type="AGENT_TOOL_CALL",
                event_id=context.event_id,
                proposal_id=None,
                state_version=0,
                outcome=record["outcome"],
                message=f"Agent called {record['tool']}",
                details=record,
            )

        run = self.live_agent.run(self.booking_client, context, lambda: self._solve(context), audit_tool_call)
        draft = run.draft if run.succeeded and run.draft else self._solve(context)
        return draft, run.describe()

    def _solve(self, context: ReplanContext) -> PlanDraft:
        train = self.booking_client.get_train_details(context.train_id)
        snapshot = self.booking_client.get_state()
        affected_ids = [g.guestId for g in context.affected_guests]

        opt_output = solve_cab_allocation(
            OptimizerInput(
                affected_guests=context.affected_guests,
                all_guests=snapshot.guests,
                cabs=snapshot.cabs,
                current_allocations=snapshot.allocations,
                revised_arrival=context.revised_arrival,
                host_budget=snapshot.hostBudget,
                weights=context.weights,
            )
        )
        validation = validate_proposal_deterministically(
            snapshot=snapshot,
            affected_guest_ids=affected_ids,
            proposed_assignments=opt_output.proposed_assignments,
            source_state_version=snapshot.stateVersion,
        )
        impact = build_impact_analysis(
            snapshot=snapshot,
            train=train,
            affected_guest_ids=affected_ids,
            opt_output=opt_output,
            validation=validation,
            weights=context.weights,
        )
        return PlanDraft(
            proposal_id=f"PROP-{uuid.uuid4().hex[:8].upper()}",
            optimizer=opt_output,
            validation=validation,
            impact=impact,
            source_state_version=snapshot.stateVersion,
        )

    @staticmethod
    def _proposal_payload(context: ReplanContext, draft: PlanDraft) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        return {
            "proposalId": draft.proposal_id,
            "eventId": context.event_id,
            "sourceStateVersion": draft.source_state_version,
            "status": draft.status,
            "trainId": context.train_id,
            "delayMinutes": context.delay_minutes,
            "revisedArrival": context.revised_arrival,
            "solverStatus": draft.optimizer.solver_status,
            "proposedAssignments": [pa.model_dump() for pa in draft.optimizer.proposed_assignments],
            "unassignedGuestIds": draft.optimizer.unassigned_guest_ids,
            "validationResult": draft.validation.model_dump(),
            "impactAnalysis": draft.impact.model_dump(),
            "approvedBy": None,
            "createdAt": now,
            "updatedAt": now,
            "failureReason": draft.failure_reason,
            "disruptionScope": context.scope,
        }

    def _start_approval_workflow(self, proposal: dict[str, Any]) -> None:
        if self.workflow is None:
            return
        try:
            self.workflow.start(proposal)
        except Exception as exc:
            # The proposal stays approvable: without a task token, approval commits directly
            self._safe_audit(
                event_type="APPROVAL_WORKFLOW_START_FAILED",
                event_id=proposal["eventId"],
                proposal_id=proposal["proposalId"],
                state_version=proposal["sourceStateVersion"],
                outcome="FAILED",
                message="Approval workflow could not be started; host approval will commit directly.",
                details={"errorType": type(exc).__name__},
            )

    def _save_session(self, session: dict[str, Any], status: str, proposal_id: Optional[str] = None) -> None:
        session.update(status=status, proposalId=proposal_id or session.get("proposalId"))
        self.booking_client.save_session({k: session.get(k) for k in SESSION_FIELDS})

    def _record_failure(self, session: dict[str, Any], exc: Exception) -> None:
        self._safe_audit(
            event_type="AGENT_PIPELINE_FAILED",
            event_id=session["eventId"],
            proposal_id=None,
            state_version=0,
            outcome="FAILED",
            message=f"Agent tool execution failed: {exc}",
            details={"error": str(exc)},
        )
        if session.get("originalMessage"):
            try:
                session["error"] = str(exc)
                self._save_session(session, "FAILED")
            except Exception:
                pass  # The booking service may be what failed; the caller still gets the error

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
