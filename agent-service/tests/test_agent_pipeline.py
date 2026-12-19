import pytest
from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import InMemoryBookingClient


def test_end_to_end_pipeline_creates_validated_proposal_awaiting_approval(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(booking_client=client)

    result = orchestrator.handle_disruption_message(
        message="Dense fog alert: Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes at NDLS.",
        event_id="EVT-PIPE-001",
    )

    assert result["status"] == "AWAITING_APPROVAL"
    assert result["proposal"]["sourceStateVersion"] == 1
    assert result["proposal"]["solverStatus"] in ("OPTIMAL", "FEASIBLE")
    assert result["validation"]["valid"] is True
    # Impact analysis must clearly mark proposed vs committed and compute real metrics
    impact = result["impactAnalysis"]
    assert impact["booking_status"] == "PROPOSED_NOT_COMMITTED"
    assert set(impact["affected_guest_ids"]) == {"G-01", "G-02", "G-03", "G-04", "G-05"}
    assert isinstance(impact["before_estimated_cost"], float)
    assert isinstance(impact["after_estimated_cost"], float)

    # CRITICAL: Agent must NOT mutate booking state or self-approve
    assert client.get_state().stateVersion == 1
    assert client.get_proposal(result["proposal"]["proposalId"])["status"] == "AWAITING_APPROVAL"


def test_pipeline_returns_needs_clarification_before_optimization(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(booking_client=client)

    result = orchestrator.handle_disruption_message(
        message="There is fog and a train is delayed.",
        event_id="EVT-AMBIG-001",
    )

    assert result["status"] == "NEEDS_CLARIFICATION"
    assert len(result["clarificationQuestions"]) >= 1
    assert result.get("proposal") is None


def test_pipeline_handles_tool_failure_cleanly_without_mutating_state(sample_snapshot):
    class FailingBookingClient(InMemoryBookingClient):
        def get_affected_guests(self, train_id: str):
            raise RuntimeError("Simulated booking service timeout")

    client = FailingBookingClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(booking_client=client)

    result = orchestrator.handle_disruption_message(
        message="Bhopal Shatabdi Express (TR-12002) delayed by 120 minutes.",
        event_id="EVT-FAIL-001",
    )

    assert result["status"] == "FAILED"
    assert "timeout" in result["error"].lower()
    assert client.get_state().stateVersion == 1


def test_impact_analysis_labels_cost_unavailable_when_cab_cost_missing(sample_snapshot):
    # Remove cost data from one cab to verify Section 13: never fabricate metrics
    sample_snapshot.cabs[2].estimatedCost = None
    client = InMemoryBookingClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(booking_client=client)

    result = orchestrator.handle_disruption_message(
        message="Bhopal Shatabdi Express (TR-12002) delayed by 150 minutes.",
        event_id="EVT-NOCOST-001",
    )
    assert result["status"] == "AWAITING_APPROVAL"
    assert result["impactAnalysis"]["after_estimated_cost"] == "unavailable"
