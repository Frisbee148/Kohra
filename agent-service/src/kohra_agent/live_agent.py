"""
Live Strands agent on Amazon Bedrock.

The model decides which tool to call next; it never supplies facts. Train, arrival time, guest scope and
weights are fixed before the loop starts, and the plan that leaves the loop is always the optimizer's own
output after deterministic validation. If the model wanders, stalls or errors, the caller falls back to
the deterministic pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import TYPE_CHECKING, Any, Callable, Optional

from strands import Agent, ModelRetryStrategy, tool
from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent, HookProvider, HookRegistry
from strands.models import Model

from kohra_agent.authz import Action, Authorizer, Principal
from kohra_agent.observability import log_event

if TYPE_CHECKING:
    from kohra_agent.agent import PlanDraft, ReplanContext
    from kohra_agent.booking_client import BookingClientProtocol

SYSTEM_PROMPT = """You coordinate cab pickups for wedding guests after a train disruption.
Work only through the tools, in this order:
1. get_train_details, then get_affected_guests, then get_current_allocations.
2. optimize_cab_assignments. If it reports INFEASIBLE or TIMEOUT_OR_UNKNOWN, stop and say so.
3. validate_proposal with the returned proposalId. If it is not valid, stop and say so.
4. request_host_approval with the same proposalId, then stop.
Never state a number or assignment that a tool did not return. You cannot approve or commit: only the host
decides. Finish with at most two sentences for the coordinator, with no guest names."""


@dataclass
class LiveRun:
    draft: Optional["PlanDraft"] = None
    approval_requested: bool = False
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    stop_reason: str = ""
    summary: str = ""
    error_type: Optional[str] = None

    @property
    def succeeded(self) -> bool:
        """A plan counts only when the model took it all the way, or the solver itself said no."""
        if self.draft is None:
            return False
        return self.approval_requested or not self.draft.approvable

    def describe(self) -> dict[str, Any]:
        return {
            "mode": "live" if self.succeeded else "deterministic-fallback",
            "toolCalls": self.tool_calls,
            "stopReason": self.stop_reason,
            "summary": self.summary if self.succeeded else "",
            "errorType": self.error_type,
        }


class ToolCallGuard(HookProvider):
    """Caps the number of tool calls and audits each one."""

    def __init__(self, run: LiveRun, max_calls: int, audit: Callable[[dict[str, Any]], None]) -> None:
        self.run = run
        self.max_calls = max_calls
        self.audit = audit
        self._started: dict[str, float] = {}

    def register_hooks(self, registry: HookRegistry, **_: Any) -> None:
        registry.add_callback(BeforeToolCallEvent, self._before)
        registry.add_callback(AfterToolCallEvent, self._after)

    def _before(self, event: BeforeToolCallEvent) -> None:
        self._started[event.tool_use["toolUseId"]] = time.monotonic()
        if len(self._started) > self.max_calls:
            event.cancel_tool = f"Tool call limit of {self.max_calls} reached. Stop now."

    def _after(self, event: AfterToolCallEvent) -> None:
        started = self._started.get(event.tool_use["toolUseId"], time.monotonic())
        record = {
            "sequence": len(self.run.tool_calls) + 1,
            "tool": event.tool_use["name"],
            "outcome": "ERROR" if event.result.get("status") == "error" else "SUCCESS",
            "durationMs": round((time.monotonic() - started) * 1000),
        }
        self.run.tool_calls.append(record)
        self.audit(record)


def _live_tools(
    client: "BookingClientProtocol",
    context: "ReplanContext",
    plan: Callable[[], "PlanDraft"],
    authorizer: Authorizer,
    run: LiveRun,
) -> list[Any]:
    def require_train(train_id: str) -> None:
        if train_id != context.train_id:
            raise ValueError(f"This disruption concerns {context.train_id}, not {train_id}")

    def require_draft(proposal_id: str) -> "PlanDraft":
        if run.draft is None or run.draft.proposal_id != proposal_id:
            raise ValueError("Unknown proposalId; call optimize_cab_assignments first")
        return run.draft

    @tool
    def get_train_details(train_id: str) -> dict[str, Any]:
        """Retrieve the disrupted train's schedule and current delay."""
        require_train(train_id)
        return client.get_train_details(train_id).model_dump()

    @tool
    def get_affected_guests(train_id: str) -> list[dict[str, Any]]:
        """Retrieve the guests this disruption affects."""
        require_train(train_id)
        # Names are not needed to plan, so they are not sent to the model
        return [g.model_dump(exclude={"name"}) for g in context.affected_guests]

    @tool
    def get_current_allocations(guest_ids: list[str]) -> list[dict[str, Any]]:
        """Retrieve current cab assignments for the given guest IDs."""
        return [a.model_dump() for a in client.get_current_allocations(guest_ids)]

    @tool
    def optimize_cab_assignments(train_id: str) -> dict[str, Any]:
        """Calculate a new cab plan for the affected guests with the constraint solver."""
        require_train(train_id)
        run.draft = plan()
        run.approval_requested = False
        output = run.draft.optimizer
        return {
            "proposalId": run.draft.proposal_id,
            "solverStatus": output.solver_status,
            "proposedAssignments": [a.model_dump() for a in output.proposed_assignments],
            "estimatedTotalCost": output.estimated_total_cost,
            "estimatedAvgWaitingMinutes": output.estimated_avg_waiting_minutes,
            "infeasibilityReason": output.infeasibility_reason,
        }

    @tool
    def validate_proposal(proposal_id: str) -> dict[str, Any]:
        """Check the plan against every hard constraint."""
        draft = require_draft(proposal_id)
        draft.validated_by_agent = True
        return draft.validation.model_dump()

    @tool
    def request_host_approval(proposal_id: str) -> dict[str, Any]:
        """Send a validated plan to the host for an explicit decision."""
        draft = require_draft(proposal_id)
        if not draft.validated_by_agent or not draft.approvable:
            raise ValueError("Only a plan that validate_proposal reported as valid can go to the host")
        run.approval_requested = True
        return {"proposalId": proposal_id, "status": "AWAITING_APPROVAL", "requiresExplicitHostAction": True}

    @tool
    def commit_approved_plan(proposal_id: str, expected_version: int) -> dict[str, Any]:
        """Commit a plan. Not available to the agent: the host's approval triggers the commit."""
        draft = require_draft(proposal_id)
        resource = {"proposalId": proposal_id, "status": draft.status}
        if not authorizer.is_allowed(Principal.AGENT, Action.COMMIT, resource):
            raise PermissionError("The agent may not commit. Use request_host_approval and stop.")
        raise PermissionError("Commits run only through the host approval workflow.")

    return [
        get_train_details,
        get_affected_guests,
        get_current_allocations,
        optimize_cab_assignments,
        validate_proposal,
        request_host_approval,
        commit_approved_plan,
    ]


class LiveAgentRunner:
    def __init__(
        self, model_factory: Callable[[], Model], authorizer: Authorizer, max_turns: int, max_tool_calls: int
    ) -> None:
        self.model_factory = model_factory
        self.authorizer = authorizer
        self.max_turns = max_turns
        self.max_tool_calls = max_tool_calls

    def run(
        self,
        client: "BookingClientProtocol",
        context: "ReplanContext",
        plan: Callable[[], "PlanDraft"],
        audit: Callable[[dict[str, Any]], None],
    ) -> LiveRun:
        run = LiveRun()
        try:
            agent = Agent(
                model=self.model_factory(),
                tools=_live_tools(client, context, plan, self.authorizer, run),
                system_prompt=SYSTEM_PROMPT,
                hooks=[ToolCallGuard(run, self.max_tool_calls, audit)],
                callback_handler=None,
                # The default waits minutes on throttling; the deterministic pipeline is ready at once
                retry_strategy=ModelRetryStrategy(max_attempts=2, initial_delay=1, max_delay=2),
            )
            result = agent(
                f"Train {context.train_id} disruption: {len(context.affected_guests)} guest(s) now arrive at "
                f"{context.revised_arrival}. Replan their cabs.",
                limits={"turns": self.max_turns},
            )
            run.stop_reason = str(result.stop_reason)
            run.summary = str(result).strip()
        except Exception as exc:  # Any model failure must degrade to the deterministic pipeline
            run.error_type = type(exc).__name__
        log_event(
            "LIVE_AGENT_FINISHED",
            eventId=context.event_id,
            mode="live" if run.succeeded else "deterministic-fallback",
            sequence=len(run.tool_calls),
            reason=run.stop_reason or None,
            errorType=run.error_type,
        )
        return run


def bedrock_model_factory(model_id: str, region: str) -> Callable[[], Model]:
    def build() -> Model:
        from strands.models import BedrockModel

        return BedrockModel(model_id=model_id, region_name=region, temperature=0.0, max_tokens=1024, streaming=False)

    return build
