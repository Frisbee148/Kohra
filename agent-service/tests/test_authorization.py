import boto3
from botocore.stub import Stubber
import cedarpy
from fastapi.testclient import TestClient
import pytest

from kohra_agent.agent import KohraAgentToolkit
from kohra_agent.api import create_app
from kohra_agent.authz import (
    Action,
    AuthorizationDenied,
    LocalCedarAuthorizer,
    Principal,
    VerifiedPermissionsAuthorizer,
    cedar_policies,
    cedar_schema,
)
from kohra_agent.booking_client import InMemoryBookingClient
from kohra_agent.settings import Settings

DECISIONS = {Action.APPROVE, Action.REJECT, Action.COMMIT}


def proposal(status="AWAITING_APPROVAL"):
    return {"proposalId": "PROP-1", "status": status}


def test_policies_are_valid_against_the_schema():
    result = cedarpy.validate_policies(cedar_policies(), cedar_schema())
    assert result.validation_passed, result.errors


@pytest.mark.parametrize("action", sorted(DECISIONS))
@pytest.mark.parametrize("status", ["AWAITING_APPROVAL", "APPROVED"])
def test_only_the_host_decides(action, status):
    authorizer = LocalCedarAuthorizer()
    assert authorizer.is_allowed(Principal.HOST, action, proposal(status))
    assert not authorizer.is_allowed(Principal.AGENT, action, proposal(status))
    assert not authorizer.is_allowed(Principal.COORDINATOR, action, proposal(status))


def test_workflow_commits_only_what_the_host_approved():
    authorizer = LocalCedarAuthorizer()
    assert authorizer.is_allowed(Principal.WORKFLOW, Action.COMMIT, proposal("APPROVED"))
    assert not authorizer.is_allowed(Principal.WORKFLOW, Action.COMMIT, proposal())
    assert not authorizer.is_allowed(Principal.WORKFLOW, Action.APPROVE, proposal())


def test_agent_may_propose_but_not_book():
    authorizer = LocalCedarAuthorizer()
    assert authorizer.is_allowed(Principal.AGENT, Action.REQUEST_APPROVAL, proposal())
    assert not authorizer.is_allowed(Principal.AGENT, Action.MANAGE_BOOKINGS)
    assert authorizer.is_allowed(Principal.HOST, Action.MANAGE_BOOKINGS)
    assert not authorizer.is_allowed(Principal.COORDINATOR, Action.MANAGE_BOOKINGS)


def test_commit_tool_is_refused_for_the_agent_principal(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    client.save_proposal({**proposal("APPROVED"), "sourceStateVersion": 1})
    commit = {t.__name__: t for t in KohraAgentToolkit(client).as_strands_tools()}["commit_approved_plan"]
    with pytest.raises(AuthorizationDenied):
        commit(proposal_id="PROP-1", expected_version=1)
    assert client.get_state().stateVersion == 1


@pytest.mark.parametrize(("decision", "allowed"), [("ALLOW", True), ("DENY", False)])
def test_verified_permissions_request_matches_the_service_contract(decision, allowed):
    avp = boto3.client(
        "verifiedpermissions", region_name="us-east-1", aws_access_key_id="x", aws_secret_access_key="x"
    )
    resource = {"entityType": "Kohra::Proposal", "entityId": "PROP-1"}
    with Stubber(avp) as stub:  # Validates the request against the published API model
        stub.add_response(
            "is_authorized",
            {"decision": decision, "determiningPolicies": [], "errors": []},
            {
                "policyStoreId": "store-1",
                "principal": {"entityType": "Kohra::Host", "entityId": "host"},
                "action": {"actionType": "Kohra::Action", "actionId": "approve"},
                "resource": resource,
                "entities": {
                    "entityList": [
                        {
                            "identifier": resource,
                            "attributes": {"status": {"string": "AWAITING_APPROVAL"}},
                            "parents": [{"entityType": "Kohra::Wedding", "entityId": "DEFAULT"}],
                        }
                    ]
                },
            },
        )
        authorizer = VerifiedPermissionsAuthorizer("store-1", avp)
        assert authorizer.is_allowed(Principal.HOST, Action.APPROVE, proposal()) is allowed


# ---------------------------------------------------------------------- API surface


PRODUCTION = Settings(
    production=True, host_token="host-secret", api_token="api-secret", service_token="svc", demo_endpoints=False,
    allowed_origins=["https://kohra.example"],
)
API = {"Authorization": "Bearer api-secret"}


@pytest.fixture
def production(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    client.save_proposal({**proposal(), "sourceStateVersion": 1})
    return TestClient(create_app(client, PRODUCTION)), client


def test_production_api_requires_a_token(production):
    http, _ = production
    assert http.get("/health").status_code == 200
    assert http.get("/api/state").status_code == 401
    assert http.get("/api/state", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert http.get("/api/state", headers=API).status_code == 200


def test_coordinator_token_alone_cannot_approve(production):
    http, client = production
    url = "/api/proposals/PROP-1/approve-and-commit"
    refused = http.post(url, headers=API, json={"expectedVersion": 1, "authToken": "guess"})
    assert refused.status_code == 403
    assert client.get_proposal("PROP-1")["status"] == "AWAITING_APPROVAL"
    assert client.list_audit()[-1]["eventType"] == "HOST_AUTH_FAILED"
    assert http.post(url, headers=API, json={"expectedVersion": 1, "authToken": "host-secret"}).status_code == 200


def test_cors_only_answers_configured_origins(production):
    http, _ = production

    def allow_origin(origin):
        response = http.options(
            "/api/state",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                     "Access-Control-Request-Headers": "authorization"},
        )
        return response.headers.get("access-control-allow-origin")

    assert allow_origin("https://kohra.example") == "https://kohra.example"
    assert allow_origin("https://evil.example") is None


def test_demo_endpoints_are_off_in_production(production):
    http, _ = production
    for path in ("/api/sample-data/load", "/api/reliability/simulate-state-change"):
        assert http.post(path, headers=API).status_code == 404


def test_production_refuses_development_defaults():
    with pytest.raises(RuntimeError, match="KOHRA_HOST_TOKEN"):
        Settings.from_env({"KOHRA_ENV": "production"})
    with pytest.raises(RuntimeError, match="KOHRA_API_TOKEN"):
        Settings.from_env({"KOHRA_ENV": "production", "KOHRA_HOST_TOKEN": "x"})


def test_manual_booking_needs_the_host_and_a_known_guest(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    http = TestClient(create_app(client, Settings()))
    body = {"guestId": "G-04", "cabId": "CAB-03", "pickupTime": "10:00"}

    assert http.post("/api/bookings/allocate", json={**body, "authToken": "guess"}).status_code == 403
    assert http.delete("/api/bookings/ALLOC-04").status_code == 403
    assert client.get_state().stateVersion == 1

    assert http.post("/api/bookings/allocate", json={**body, "guestId": "G-99"}).status_code == 404
    assert http.post("/api/bookings/allocate", json={**body, "pickupTime": "25:00"}).status_code == 422
    assert http.post("/api/bookings/allocate", json=body).json()["seats"] == 1
    assert http.delete("/api/bookings/ALLOC-04", headers={"X-Host-Token": "kohra-host-approve"}).status_code == 204


def test_state_change_demo_makes_pending_proposals_stale(sample_snapshot):
    http = TestClient(create_app(InMemoryBookingClient(sample_snapshot), Settings()))
    created = http.post("/api/disruptions", json={"message": "Bhopal Shatabdi delayed by 150 minutes"}).json()
    result = http.post("/api/reliability/simulate-state-change").json()
    assert result["stateVersion"] > result["previousStateVersion"]
    assert result["staleProposalIds"] == [created["proposal"]["proposalId"]]


def test_negative_weights_are_rejected(sample_snapshot):
    http = TestClient(create_app(InMemoryBookingClient(sample_snapshot), Settings()))
    body = {"message": "Bhopal Shatabdi delayed by 150 minutes", "weights": {"alpha_cost": -5}}
    assert http.post("/api/disruptions", json=body).status_code == 422


def test_lambda_serves_the_dashboard_publicly_but_not_the_api(sample_snapshot, tmp_path):
    from dataclasses import replace

    from mangum import Mangum

    (tmp_path / "index.html").write_text("<title>Kohra</title>")
    app = create_app(InMemoryBookingClient(sample_snapshot), replace(PRODUCTION, static_dir=str(tmp_path)))

    def get(path):
        event = {
            "version": "2.0", "routeKey": "$default", "rawPath": path, "rawQueryString": "", "headers": {},
            "requestContext": {"http": {"method": "GET", "path": path, "sourceIp": "1.1.1.1"}, "stage": "$default"},
            "isBase64Encoded": False,
        }
        return Mangum(app, lifespan="off")(event, None)

    assert "Kohra" in get("/")["body"]
    assert get("/health")["statusCode"] == 200
    assert get("/api/state")["statusCode"] == 401
