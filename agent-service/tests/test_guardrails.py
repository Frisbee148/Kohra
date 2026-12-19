from kohra_agent.guardrails import validate_proposal_deterministically
from kohra_agent.models import ProposedAssignment


def test_guardrails_accept_valid_proposal(sample_snapshot):
    assignments = [
        ProposedAssignment(guestId="G-01", cabId="CAB-03", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-02", cabId="CAB-03", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-03", cabId="CAB-03", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-04", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-05", cabId="CAB-04", pickupTime="11:15", seats=1),
    ]
    res = validate_proposal_deterministically(
        snapshot=sample_snapshot,
        affected_guest_ids=["G-01", "G-02", "G-03", "G-04", "G-05"],
        proposed_assignments=assignments,
        source_state_version=1,
    )
    assert res.valid is True
    assert res.reasons == []
    assert all(c.passed for c in res.checks)


def test_guardrails_reject_capacity_overflow(sample_snapshot):
    # CAB-04 has capacity 5 and 2 unaffected guests -> putting 4 more guests overflows (6 > 5)
    assignments = [
        ProposedAssignment(guestId="G-01", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-02", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-03", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-04", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-05", cabId="CAB-03", pickupTime="11:15", seats=1),
    ]
    res = validate_proposal_deterministically(
        snapshot=sample_snapshot,
        affected_guest_ids=["G-01", "G-02", "G-03", "G-04", "G-05"],
        proposed_assignments=assignments,
        source_state_version=1,
    )
    assert res.valid is False
    assert any("capacity" in r.lower() for r in res.reasons)


def test_guardrails_reject_guardian_child_separation(sample_snapshot):
    # Child G-03 separated from guardian G-01
    assignments = [
        ProposedAssignment(guestId="G-01", cabId="CAB-03", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-02", cabId="CAB-03", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-03", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-04", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-05", cabId="CAB-04", pickupTime="11:15", seats=1),
    ]
    res = validate_proposal_deterministically(
        snapshot=sample_snapshot,
        affected_guest_ids=["G-01", "G-02", "G-03", "G-04", "G-05"],
        proposed_assignments=assignments,
        source_state_version=1,
    )
    assert res.valid is False
    assert any("guardian" in r.lower() for r in res.reasons)


def test_guardrails_reject_unavailable_cab_and_stale_version_and_budget(sample_snapshot):
    sample_snapshot.hostBudget = 2000.0
    assignments = [
        # CAB-01 is unavailable at 11:15 (ends 10:00)
        ProposedAssignment(guestId="G-01", cabId="CAB-01", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-02", cabId="CAB-01", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-03", cabId="CAB-01", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-04", cabId="CAB-04", pickupTime="11:15", seats=1),
        ProposedAssignment(guestId="G-05", cabId="CAB-04", pickupTime="11:15", seats=1),
    ]
    res = validate_proposal_deterministically(
        snapshot=sample_snapshot,
        affected_guest_ids=["G-01", "G-02", "G-03", "G-04", "G-05"],
        proposed_assignments=assignments,
        source_state_version=99,  # stale version mismatch
    )
    assert res.valid is False
    joined = " ".join(res.reasons).lower()
    assert "available" in joined
    assert "budget" in joined
    assert "version" in joined
