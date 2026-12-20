from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

import httpx
from ortools.sat.python import cp_model
import pytest

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import BookingServiceError, HttpBookingClient, InMemoryBookingClient

FOG = "Bhopal Shatabdi Express (TR-12002) is delayed by 2 hours 30 minutes"


def test_solver_timeout_becomes_a_failed_proposal_and_changes_nothing(sample_snapshot, monkeypatch):
    monkeypatch.setattr(cp_model.CpSolver, "Solve", lambda self, model: cp_model.UNKNOWN)
    client = InMemoryBookingClient(sample_snapshot)
    before = client.get_state()

    result = KohraAgentOrchestrator(client).handle_disruption_message(FOG)

    assert result["optimizer"]["solver_status"] == "TIMEOUT_OR_UNKNOWN"
    assert result["status"] == result["proposal"]["status"] == "FAILED"
    assert "timed out" in result["proposal"]["failureReason"]
    assert result["proposal"]["proposedAssignments"] == []
    assert client.get_state() == before


class SlowCommitServer:
    """Applies a commit, then loses the first response: the worst case for a client timeout."""

    def __init__(self) -> None:
        self.keys_received: list[str] = []
        self.applied: dict[str, dict] = {}
        lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                key = body["commitIdempotencyKey"]
                with lock:
                    outer.keys_received.append(key)
                    first = key not in outer.applied
                    result = outer.applied.setdefault(key, {"status": "COMMITTED", "newStateVersion": 2})
                if first:
                    time.sleep(0.6)
                payload = json.dumps({**result, "idempotentReplay": not first}).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except OSError:
                    pass  # The client has already given up on this attempt

            def log_message(self, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def test_commit_timeout_is_retried_with_the_same_key_and_applied_once():
    server = SlowCommitServer()
    client = HttpBookingClient(server.url, timeout=0.2, retry_delay_seconds=0.01)

    result = client.commit_proposal("PROP-1", {"commitIdempotencyKey": "commit-PROP-1-v1", "expectedVersion": 1})

    server.server.shutdown()
    assert result == {"status": "COMMITTED", "newStateVersion": 2, "idempotentReplay": True}
    assert server.keys_received == ["commit-PROP-1-v1"] * 2
    assert len(server.applied) == 1


def counting_client(respond):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return respond(request)

    return HttpBookingClient(transport=httpx.MockTransport(handler), retry_delay_seconds=0), calls


def test_operations_without_deduplication_are_never_retried():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    client, calls = counting_client(timeout)
    with pytest.raises(httpx.ReadTimeout):
        client.save_proposal({"proposalId": "PROP-1"})
    assert len(calls) == 1
    with pytest.raises(httpx.ReadTimeout):
        client.get_state()
    assert len(calls) == 1 + HttpBookingClient.MAX_ATTEMPTS


def test_business_refusals_are_not_retried():
    client, calls = counting_client(lambda _: httpx.Response(409, json={"errorCode": "STALE_PROPOSAL", "message": "m"}))
    with pytest.raises(BookingServiceError) as err:
        client.commit_proposal("PROP-1", {"commitIdempotencyKey": "k"})
    assert err.value.error_code == "STALE_PROPOSAL"
    assert len(calls) == 1
