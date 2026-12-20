"""AWS Step Functions approval workflow: start, callback, and the tasks the state machine invokes."""

from __future__ import annotations

import json
from typing import Any, Optional

from kohra_agent.authz import Action, Authorizer, Principal, require
from kohra_agent.booking_client import BookingClientProtocol, BookingServiceError
from kohra_agent.guardrails import validate_proposal_deterministically
from kohra_agent.models import ProposedAssignment
from kohra_agent.observability import log_event

HOST_REJECTED = "HostRejected"
ALREADY_DECIDED = "ProposalAlreadyDecided"


class StaleProposalException(RuntimeError):
    """Name is matched by the state machine's Catch; do not rename without changing the ASL."""


def commit_key(proposal_id: str, version: int) -> str:
    """One key per proposal and version, so every retry from any path is recognised as the same commit."""
    return f"commit-{proposal_id}-v{version}"


class ApprovalWorkflow:
    def __init__(self, sfn_client: Any, state_machine_arn: str) -> None:
        self.sfn = sfn_client
        self.state_machine_arn = state_machine_arn

    def start(self, proposal: dict[str, Any]) -> None:
        proposal_id, version = proposal["proposalId"], proposal["sourceStateVersion"]
        self.sfn.start_execution(
            stateMachineArn=self.state_machine_arn,
            name=proposal_id,  # Step Functions rejects a second execution with the same name
            input=json.dumps(
                {
                    "proposalId": proposal_id,
                    "eventId": proposal.get("eventId"),
                    "sourceStateVersion": version,
                    "commitIdempotencyKey": commit_key(proposal_id, version),
                }
            ),
        )
        log_event("APPROVAL_WORKFLOW_STARTED", proposalId=proposal_id, stateVersion=version)

    def approved(self, task_token: str, host_actor: str) -> None:
        self.sfn.send_task_success(
            taskToken=task_token, output=json.dumps({"decision": "APPROVED", "hostActor": host_actor})
        )

    def rejected(self, task_token: str) -> None:
        self.sfn.send_task_failure(taskToken=task_token, error=HOST_REJECTED, cause="Host rejected the proposal")


class WorkflowTasks:
    """Handles the Lambda task states of infra/step-functions-approval.asl.json."""

    def __init__(self, client: BookingClientProtocol, authorizer: Authorizer, sfn_client: Any = None) -> None:
        self.client = client
        self.authorizer = authorizer
        self.sfn = sfn_client

    def handle(self, event: dict[str, Any]) -> dict[str, Any]:
        handlers = {
            "validate": self.validate,
            "registerHostApproval": self.register_host_approval,
            "commit": self.commit,
            "expire": self.expire,
        }
        action = event["action"]
        log_event("WORKFLOW_TASK", action=action, proposalId=event.get("proposalId"))
        return handlers[action](event)

    def validate(self, event: dict[str, Any]) -> dict[str, Any]:
        result = validate_stored_proposal(self.client, event["proposalId"])
        return {"valid": result["valid"], "reasons": result["reasons"]}

    def register_host_approval(self, event: dict[str, Any]) -> dict[str, Any]:
        """Runs under waitForTaskToken: the execution stays paused until the host's decision is sent back."""
        proposal_id, token = event["proposalId"], event["taskToken"]
        self.client.save_task_token(proposal_id, token)
        # The host may have decided in the moment before the token existed; nobody would resume us then
        status = self.client.get_proposal(proposal_id)["status"]
        if status not in ("PROPOSED", "AWAITING_APPROVAL"):
            self.sfn.send_task_failure(taskToken=token, error=ALREADY_DECIDED, cause=f"Proposal is {status}")
        return {"registered": True}

    def commit(self, event: dict[str, Any]) -> dict[str, Any]:
        proposal_id = event["proposalId"]
        require(self.authorizer, Principal.WORKFLOW, Action.COMMIT, self.client.get_proposal(proposal_id))
        try:
            return self.client.commit_proposal(
                proposal_id,
                {
                    "commitIdempotencyKey": event["commitIdempotencyKey"],
                    "expectedVersion": event["expectedVersion"],
                    "actor": event.get("actor") or "APPROVAL_WORKFLOW",
                },
            )
        except BookingServiceError as err:
            if err.error_code in ("STALE_PROPOSAL", "PROPOSAL_EXPIRED"):
                raise StaleProposalException(err.error_code) from err
            raise

    def expire(self, event: dict[str, Any]) -> dict[str, Any]:
        return {"status": self.client.expire_proposal(event["proposalId"])["status"]}


def validate_stored_proposal(client: BookingClientProtocol, proposal_id: str) -> dict[str, Any]:
    snapshot = client.get_state()
    proposal = client.get_proposal(proposal_id)
    impact = proposal.get("impactAnalysis") or {}
    affected: Optional[list[str]] = impact.get("affected_guest_ids")
    if affected is None:
        affected = [g.guestId for g in snapshot.guests if g.trainId == proposal.get("trainId")]
    return validate_proposal_deterministically(
        snapshot=snapshot,
        affected_guest_ids=affected,
        proposed_assignments=[ProposedAssignment.model_validate(a) for a in proposal.get("proposedAssignments", [])],
        source_state_version=int(proposal.get("sourceStateVersion", -1)),
    ).model_dump()
