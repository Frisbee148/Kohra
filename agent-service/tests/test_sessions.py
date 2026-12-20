import pytest

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import InMemoryBookingClient


@pytest.fixture
def client(sample_snapshot):
    return InMemoryBookingClient(sample_snapshot)


def test_clarification_continues_from_the_stored_conversation(client):
    first = KohraAgentOrchestrator(client).handle_disruption_message("The morning train is late", event_id="EVT-1")
    assert first["status"] == "NEEDS_CLARIFICATION"

    # A new orchestrator, and no original message: everything must come from the stored session
    second = KohraAgentOrchestrator(client).handle_disruption_message(
        event_id="EVT-1", clarification_reply="Bhopal Shatabdi"
    )
    assert second["status"] == "NEEDS_CLARIFICATION"
    assert second["extractedFacts"]["train_id"] == "TR-12002"

    third = KohraAgentOrchestrator(client).handle_disruption_message(
        event_id="EVT-1", clarification_reply="delayed by 150 minutes"
    )
    assert third["status"] == "AWAITING_APPROVAL"
    session = client.get_session("EVT-1")
    assert session["clarificationReplies"] == ["Bhopal Shatabdi", "delayed by 150 minutes"]
    assert session["proposalId"] == third["proposal"]["proposalId"]


def test_weights_chosen_at_submission_survive_the_clarification(client):
    from kohra_agent.models import ObjectiveWeights

    orchestrator = KohraAgentOrchestrator(client)
    orchestrator.handle_disruption_message("Train is late", event_id="EVT-W", weights=ObjectiveWeights(alpha_cost=42))
    done = orchestrator.handle_disruption_message(
        event_id="EVT-W", clarification_reply="Bhopal Shatabdi delayed by 150 minutes"
    )
    assert done["impactAnalysis"]["objective_weights"]["alpha_cost"] == 42


def test_settled_event_is_not_reopened(client):
    orchestrator = KohraAgentOrchestrator(client)
    message = "Bhopal Shatabdi delayed by 150 minutes"
    orchestrator.handle_disruption_message(message, event_id="EVT-2")
    again = orchestrator.handle_disruption_message(message, event_id="EVT-2")
    assert again["status"] == "DUPLICATE_IGNORED"
    assert len(client.list_proposals()) == 1
    assert client.get_session("EVT-2")["status"] == "AWAITING_APPROVAL"


def test_event_that_failed_after_intake_can_be_submitted_again(sample_snapshot):
    class FlakyClient(InMemoryBookingClient):
        broken = True

        def save_proposal(self, proposal):
            if self.broken:
                raise RuntimeError("storage down")
            return super().save_proposal(proposal)

    client = FlakyClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(client)
    message = "Bhopal Shatabdi delayed by 150 minutes"
    assert orchestrator.handle_disruption_message(message, event_id="EVT-3")["status"] == "FAILED"
    client.broken = False
    assert orchestrator.handle_disruption_message(message, event_id="EVT-3")["status"] == "AWAITING_APPROVAL"
