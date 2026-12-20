import io
import json

import boto3
from fastapi.testclient import TestClient
import httpx
from moto import mock_aws
import pytest

from kohra_agent import api as api_module
from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.api import create_app
from kohra_agent.authz import AuthorizationDenied, LocalCedarAuthorizer
from kohra_agent.booking_client import BookingServiceError, HttpBookingClient, InMemoryBookingClient, LambdaInvokeTransport
from kohra_agent.messaging import DisruptionQueue, handle_sqs_batch, poll_once
from kohra_agent.settings import Settings
from kohra_agent.workflow import ApprovalWorkflow, StaleProposalException, WorkflowTasks

FOG = "Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes"


@pytest.fixture
def queue(monkeypatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    with mock_aws():
        sqs = boto3.client("sqs", region_name="us-east-1")
        url = sqs.create_queue(
            QueueName="kohra.fifo", Attributes={"FifoQueue": "true", "VisibilityTimeout": "0"}
        )["QueueUrl"]
        yield DisruptionQueue(sqs, url)


def test_disruption_travels_through_sqs_including_a_clarification(sample_snapshot, queue):
    client = InMemoryBookingClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(client)
    http = TestClient(create_app(client, Settings(), queue=queue, orchestrator=orchestrator))

    accepted = http.post("/api/disruptions", json={"message": "Bhopal Shatabdi is late", "eventId": "EVT-Q"})
    assert accepted.status_code == 202
    assert http.get("/api/disruptions/EVT-Q").json()["status"] == "QUEUED"

    assert poll_once(orchestrator, queue, wait_seconds=0) == 1
    waiting = http.get("/api/disruptions", params={"status": "NEEDS_CLARIFICATION"}).json()
    assert [s["eventId"] for s in waiting] == ["EVT-Q"]

    http.post("/api/disruptions", json={"eventId": "EVT-Q", "clarificationReply": "by 150 minutes"})
    assert poll_once(orchestrator, queue, wait_seconds=0) == 1
    done = http.get("/api/disruptions/EVT-Q").json()
    assert done["status"] == "AWAITING_APPROVAL"
    assert done["proposal"]["revisedArrival"] == "11:00"
    assert poll_once(orchestrator, queue, wait_seconds=0) == 0


def test_redelivery_after_a_crash_finishes_the_event_exactly_once(sample_snapshot, queue):
    class FlakyClient(InMemoryBookingClient):
        failures = 1

        def save_proposal(self, proposal):
            if self.failures:
                self.failures -= 1
                raise RuntimeError("booking service timeout")
            return super().save_proposal(proposal)

    client = FlakyClient(sample_snapshot)
    orchestrator = KohraAgentOrchestrator(client)
    queue.enqueue({"eventId": "EVT-R", "message": FOG})

    assert poll_once(orchestrator, queue, wait_seconds=0) == 0
    assert client.get_session("EVT-R")["status"] == "FAILED"
    assert poll_once(orchestrator, queue, wait_seconds=0) == 1
    assert client.get_session("EVT-R")["status"] == "AWAITING_APPROVAL"
    assert len(client.list_proposals()) == 1


def test_failed_record_holds_back_the_rest_of_the_fifo_batch(sample_snapshot):
    class DownClient(InMemoryBookingClient):
        def get_state(self):
            raise RuntimeError("down")

    records = [
        {"messageId": str(i), "body": json.dumps({"eventId": f"EVT-{i}", "message": FOG}), "attributes": {}}
        for i in range(3)
    ]
    result = handle_sqs_batch(KohraAgentOrchestrator(DownClient(sample_snapshot)), {"Records": records})
    assert [f["itemIdentifier"] for f in result["batchItemFailures"]] == ["0", "1", "2"]


class FakeStepFunctions:
    """Records callbacks and, like the real state machine, runs the commit task after an approval."""

    def __init__(self, tasks=None):
        self.tasks = tasks
        self.calls = []
        self.input = {}

    def start_execution(self, **kwargs):
        self.calls.append("start")
        self.input = json.loads(kwargs["input"])
        assert kwargs["name"] == self.input["proposalId"]

    def send_task_success(self, taskToken, output):
        self.calls.append(("success", taskToken))
        if self.tasks:
            self.tasks.handle(
                {"action": "commit", "proposalId": self.input["proposalId"],
                 "expectedVersion": self.input["sourceStateVersion"],
                 "commitIdempotencyKey": self.input["commitIdempotencyKey"],
                 "actor": json.loads(output)["hostActor"]}
            )

    def send_task_failure(self, taskToken, error, cause):
        self.calls.append((error, taskToken))


@pytest.fixture
def workflow_app(sample_snapshot):
    client = InMemoryBookingClient(sample_snapshot)
    sfn = FakeStepFunctions()
    tasks = WorkflowTasks(client, LocalCedarAuthorizer(), sfn)
    sfn.tasks = tasks
    workflow = ApprovalWorkflow(sfn, "arn:aws:states:us-east-1:1:stateMachine:kohra")
    http = TestClient(
        create_app(client, Settings(), workflow=workflow, orchestrator=KohraAgentOrchestrator(client, workflow=workflow))
    )
    proposal_id = http.post("/api/disruptions", json={"message": FOG}).json()["proposal"]["proposalId"]
    return http, client, sfn, tasks, proposal_id


def test_host_approval_resumes_the_workflow_which_commits(workflow_app):
    http, client, sfn, tasks, proposal_id = workflow_app
    assert tasks.handle({"action": "validate", "proposalId": proposal_id})["valid"] is True
    tasks.handle({"action": "registerHostApproval", "proposalId": proposal_id, "taskToken": "tok"})

    body = http.post(f"/api/proposals/{proposal_id}/approve-and-commit", json={"expectedVersion": 1}).json()
    assert body["commit"]["status"] == "COMMITTED"
    assert body["commit"]["newStateVersion"] == client.get_state().stateVersion == 2
    assert sfn.calls == ["start", ("success", "tok")]


def test_host_rejection_resumes_the_workflow_as_a_failure(workflow_app):
    http, client, sfn, tasks, proposal_id = workflow_app
    tasks.handle({"action": "registerHostApproval", "proposalId": proposal_id, "taskToken": "tok"})
    assert http.post(f"/api/proposals/{proposal_id}/reject", json={}).json()["status"] == "REJECTED"
    assert sfn.calls[-1] == ("HostRejected", "tok")
    assert client.get_state().stateVersion == 1


def test_decision_made_before_the_token_existed_does_not_strand_the_workflow(workflow_app):
    http, _, sfn, tasks, proposal_id = workflow_app
    commit = http.post(f"/api/proposals/{proposal_id}/approve-and-commit", json={"expectedVersion": 1}).json()
    assert commit["commit"]["status"] == "COMMITTED"
    tasks.handle({"action": "registerHostApproval", "proposalId": proposal_id, "taskToken": "late"})
    assert sfn.calls[-1] == ("ProposalAlreadyDecided", "late")


def test_slow_workflow_is_reported_as_pending_not_committed(workflow_app, monkeypatch):
    http, _, sfn, tasks, proposal_id = workflow_app
    sfn.tasks = None
    monkeypatch.setattr(api_module, "WORKFLOW_COMMIT_WAIT_SECONDS", 0)
    tasks.handle({"action": "registerHostApproval", "proposalId": proposal_id, "taskToken": "tok"})
    body = http.post(f"/api/proposals/{proposal_id}/approve-and-commit", json={"expectedVersion": 1}).json()
    assert body["commit"]["status"] == "PENDING"


def test_workflow_timeout_expires_and_unapproved_commit_is_refused(workflow_app):
    _, client, _, tasks, proposal_id = workflow_app
    with pytest.raises(AuthorizationDenied):
        tasks.handle({"action": "commit", "proposalId": proposal_id, "expectedVersion": 1, "commitIdempotencyKey": "k"})
    assert tasks.handle({"action": "expire", "proposalId": proposal_id}) == {"status": "EXPIRED"}


def test_stale_commit_raises_the_error_name_the_state_machine_catches(sample_snapshot):
    class StaleClient(InMemoryBookingClient):
        def commit_proposal(self, proposal_id, payload):
            raise BookingServiceError(409, {"errorCode": "STALE_PROPOSAL", "message": "stale"})

    client = StaleClient(sample_snapshot)
    client.save_proposal({"proposalId": "P", "status": "APPROVED"})
    with pytest.raises(StaleProposalException):
        WorkflowTasks(client, LocalCedarAuthorizer()).handle(
            {"action": "commit", "proposalId": "P", "expectedVersion": 1, "commitIdempotencyKey": "k"}
        )


def test_failure_to_start_the_workflow_keeps_the_proposal_approvable(sample_snapshot):
    class BrokenStepFunctions:
        def start_execution(self, **_):
            raise RuntimeError("throttled")

    client = InMemoryBookingClient(sample_snapshot)
    result = KohraAgentOrchestrator(client, workflow=ApprovalWorkflow(BrokenStepFunctions(), "arn")).handle_disruption_message(FOG)
    assert result["status"] == "AWAITING_APPROVAL"
    assert client.list_audit()[-1]["eventType"] == "APPROVAL_WORKFLOW_START_FAILED"


def test_lambda_transport_invokes_the_booking_function():
    events = []

    class FakeLambda:
        result = {"statusCode": 200, "headers": {"content-type": "application/json"}, "body": '{"status":"COMMITTED"}'}
        error = None

        def invoke(self, FunctionName, Payload):
            events.append((FunctionName, json.loads(Payload)))
            response = {"Payload": io.BytesIO(json.dumps(self.result).encode())}
            return {**response, "FunctionError": self.error} if self.error else response

    fake = FakeLambda()
    client = HttpBookingClient("http://booking.internal", service_token="svc",
                               transport=LambdaInvokeTransport("booking:live", fake), retry_delay_seconds=0)
    assert client.commit_proposal("PROP-1", {"commitIdempotencyKey": "k"}) == {"status": "COMMITTED"}
    name, event = events[0]
    assert name == "booking:live"
    assert event["rawPath"] == "/api/proposals/PROP-1/commit"
    assert event["requestContext"]["http"]["method"] == "POST"
    assert event["headers"]["x-kohra-service-token"] == "svc"
    assert json.loads(event["body"]) == {"commitIdempotencyKey": "k"}

    fake.error = "Unhandled"
    with pytest.raises(httpx.RemoteProtocolError):
        client.save_proposal({"proposalId": "P"})
