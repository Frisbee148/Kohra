import pytest

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import InMemoryBookingClient
from kohra_agent.extractor import extract_disruption_facts


def extract(snapshot, message, reply=None):
    return extract_disruption_facts(message, snapshot.trains, snapshot.guests, clarification_reply=reply)


@pytest.mark.parametrize(
    ("message", "guest_ids"),
    [
        ("Rajesh Sharma's family missed the Bhopal Shatabdi and is arriving at 13:00", {"G-01", "G-02", "G-03"}),
        ("The Malhotra family missed their train, arriving at 12:30", {"G-04", "G-05"}),
        ("Devendra Bose is delayed by 90 minutes", {"G-08"}),
        # Naming a guardian or a child always brings in the other
        ("Ananya Sen missed the Howrah Rajdhani and will be arriving at 12:00", {"G-06", "G-07"}),
        ("Kabir is stuck, arriving at 12:00", {"G-06", "G-07"}),
        ("Only Vikram Malhotra is affected, arriving at 13:00", {"G-04"}),
    ],
)
def test_named_guests_are_the_only_ones_affected(sample_snapshot, message, guest_ids):
    facts = extract(sample_snapshot, message)
    assert facts.needs_clarification is False
    assert facts.scope == "GUESTS"
    assert set(facts.affected_guest_ids) == guest_ids


@pytest.mark.parametrize(
    "message",
    [
        "Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes",
        "Bhopal Shatabdi is delayed by 2 hours. Please inform Rajesh Sharma",
        "Whole train delayed: Bhopal Shatabdi by 2 hours, Rajesh Sharma arriving at 10:30",
    ],
)
def test_train_wide_message_stays_train_wide(sample_snapshot, message):
    facts = extract(sample_snapshot, message)
    assert facts.needs_clarification is False
    assert facts.scope == "TRAIN"
    assert facts.affected_guest_ids == []


def test_mixed_message_asks_instead_of_guessing(sample_snapshot):
    message = "Bhopal Shatabdi is delayed and Rajesh Sharma is arriving at 13:00"
    facts = extract(sample_snapshot, message)
    assert facts.needs_clarification is True
    assert "only Rajesh Sharma" in facts.clarification_questions[0]

    assert extract(sample_snapshot, message, "only Rajesh Sharma").scope == "GUESTS"
    assert extract(sample_snapshot, message, "the whole train").scope == "TRAIN"


def test_guests_from_two_trains_need_separate_reports(sample_snapshot):
    facts = extract(sample_snapshot, "Devendra Bose and Priya Nair are arriving at 13:00")
    assert facts.needs_clarification is True
    assert "different trains" in facts.clarification_questions[0]


def test_pipeline_replans_only_the_named_family(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    result = KohraAgentOrchestrator(client).handle_disruption_message(
        "Rajesh Sharma's family missed the Bhopal Shatabdi and is arriving at 13:00"
    )
    proposal = result["proposal"]
    assert result["status"] == "AWAITING_APPROVAL"
    assert proposal["disruptionScope"] == "GUESTS"
    assert {a["guestId"] for a in proposal["proposedAssignments"]} == {"G-01", "G-02", "G-03"}
    assert {"G-04", "G-05"} <= set(result["impactAnalysis"]["untouched_guest_ids"])


def test_later_train_delay_does_not_move_guests_who_travel_separately(sample_snapshot):
    for guest in sample_snapshot.guests:
        if guest.groupId == "GRP-SHARMA":
            guest.revisedArrival = "13:00"
    result = KohraAgentOrchestrator(InMemoryBookingClient(sample_snapshot)).handle_disruption_message(
        "Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes"
    )
    assert set(result["impactAnalysis"]["affected_guest_ids"]) == {"G-04", "G-05"}
