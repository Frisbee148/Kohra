from fastapi.testclient import TestClient

from kohra_agent.api import create_app
from kohra_agent.booking_client import InMemoryBookingClient


def test_api_full_disruption_to_approval_and_commit_flow(sample_snapshot):
    client_stub = InMemoryBookingClient(sample_snapshot)
    app = create_app(booking_client=client_stub)
    http = TestClient(app)

    assert http.get("/health").status_code == 200
    assert http.get("/api/state").json()["stateVersion"] == 1

    # Submit fog delay
    resp = http.post(
        "/api/disruptions",
        json={
            "message": "Fog alert: Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes at NDLS.",
            "eventId": "EVT-API-1",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "AWAITING_APPROVAL"
    proposal_id = body["proposal"]["proposalId"]

    # Explicit host approval & commit
    commit_resp = http.post(
        f"/api/proposals/{proposal_id}/approve-and-commit",
        json={
            "hostActor": "Host Sharma",
            "authToken": "kohra-host-approve",
            "expectedVersion": 1,
            "reason": "Verified capacity and child grouping",
        },
    )
    assert commit_resp.status_code == 200
    committed = commit_resp.json()
    assert committed["commit"]["status"] == "COMMITTED"
    assert committed["commit"]["newStateVersion"] == 2


def test_api_reject_proposal_leaves_state_unchanged(sample_snapshot):
    client_stub = InMemoryBookingClient(sample_snapshot)
    app = create_app(booking_client=client_stub)
    http = TestClient(app)

    resp = http.post(
        "/api/disruptions",
        json={"message": "Bhopal Shatabdi Express (TR-12002) delayed 150 mins", "eventId": "EVT-API-2"},
    )
    proposal_id = resp.json()["proposal"]["proposalId"]

    rej = http.post(
        f"/api/proposals/{proposal_id}/reject",
        json={"hostActor": "Host Sharma", "authToken": "kohra-host-approve", "reason": "Manual pickup arranged"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"
    assert http.get("/api/state").json()["stateVersion"] == 1


def test_strands_toolkit_registers_all_seven_prd_tools(sample_snapshot):
    from kohra_agent.agent import KohraAgentToolkit

    toolkit = KohraAgentToolkit(InMemoryBookingClient(sample_snapshot))
    tools = toolkit.as_strands_tools()
    tool_names = [t.__name__ for t in tools]
    assert tool_names == [
        "get_train_details",
        "get_affected_guests",
        "get_current_allocations",
        "optimize_cab_assignments",
        "validate_proposal",
        "request_host_approval",
        "commit_approved_plan",
    ]
