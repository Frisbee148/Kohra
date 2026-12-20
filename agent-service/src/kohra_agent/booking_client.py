from __future__ import annotations

import json
import time
from typing import Any, Optional, Protocol
from urllib.parse import quote

import httpx

from kohra_agent.models import Allocation, BookingStateSnapshot, Guest, Train
from kohra_agent.observability import correlation_id
from kohra_agent.settings import Settings


class BookingClientProtocol(Protocol):
    def load_sample_data(self) -> BookingStateSnapshot: ...
    def get_state(self) -> BookingStateSnapshot: ...
    def get_train_details(self, train_id: str) -> Train: ...
    def get_affected_guests(self, train_id: str) -> list[Guest]: ...
    def get_current_allocations(self, guest_ids: list[str]) -> list[Allocation]: ...
    def ingest_event(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def save_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]: ...
    def get_proposal(self, proposal_id: str) -> dict[str, Any]: ...
    def list_proposals(self) -> list[dict[str, Any]]: ...
    def approve_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def reject_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def commit_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    def expire_proposal(self, proposal_id: str) -> dict[str, Any]: ...
    def save_task_token(self, proposal_id: str, task_token: str) -> None: ...
    def get_task_token(self, proposal_id: str) -> Optional[str]: ...
    def save_session(self, session: dict[str, Any]) -> dict[str, Any]: ...
    def get_session(self, event_id: str) -> Optional[dict[str, Any]]: ...
    def list_sessions(self) -> list[dict[str, Any]]: ...
    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def release_allocation(self, allocation_id: str) -> None: ...
    def record_audit(self, event: dict[str, Any]) -> None: ...
    def list_audit(self) -> list[dict[str, Any]]: ...


class BookingServiceError(RuntimeError):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self.payload = payload
        super().__init__(payload.get("message", f"Booking service error {status_code}"))

    @property
    def error_code(self) -> str:
        return str(self.payload.get("errorCode", ""))


class LambdaInvokeTransport(httpx.BaseTransport):
    """
    Delivers requests to the booking Lambda through lambda:InvokeFunction instead of a public URL,
    so in AWS the booking service is reachable only by roles that IAM allows.
    """

    def __init__(self, function_name: str, lambda_client: Any) -> None:
        self.function_name = function_name
        self.lambda_client = lambda_client

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        event = {
            "version": "2.0",
            "rawPath": request.url.path,
            "rawQueryString": request.url.query.decode(),
            "headers": dict(request.headers),
            "requestContext": {"http": {"method": request.method, "path": request.url.path}},
            "body": request.read().decode(),
            "isBase64Encoded": False,
        }
        result = self.lambda_client.invoke(FunctionName=self.function_name, Payload=json.dumps(event).encode())
        payload = json.loads(result["Payload"].read())
        if result.get("FunctionError"):
            raise httpx.RemoteProtocolError(f"Booking function failed: {result['FunctionError']}", request=request)
        return httpx.Response(
            payload["statusCode"], headers=payload.get("headers"), content=payload.get("body", ""), request=request
        )


class HttpBookingClient:
    """HTTP client communicating with the authoritative Java 21 Booking Service."""

    MAX_ATTEMPTS = 3
    _TRANSIENT_STATUS = frozenset({502, 503, 504})

    def __init__(
        self,
        base_url: str = "http://localhost:8080",
        timeout: float = 10.0,
        service_token: str = "",
        transport: Optional[httpx.BaseTransport] = None,
        retry_delay_seconds: float = 0.2,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retry_delay_seconds = retry_delay_seconds
        self._transport = transport
        self._headers = {"X-Kohra-Service-Token": service_token} if service_token else {}

    def _request(self, method: str, path: str, payload: Any = None, *, safe_to_retry: bool = False) -> Any:
        """
        Only calls the booking service deduplicates (or plain reads) may set safe_to_retry: after a
        timeout there is no telling whether the first attempt took effect.
        """
        attempts = self.MAX_ATTEMPTS if safe_to_retry else 1
        headers = dict(self._headers)
        if correlation_id.get():
            headers["X-Correlation-Id"] = str(correlation_id.get())
        for attempt in range(1, attempts + 1):
            try:
                with httpx.Client(
                    base_url=self.base_url, timeout=self.timeout, transport=self._transport
                ) as client:
                    response = client.request(method, path, json=payload, headers=headers)
                if response.status_code not in self._TRANSIENT_STATUS or attempt == attempts:
                    break
            except httpx.TransportError:
                if attempt == attempts:
                    raise
            time.sleep(self.retry_delay_seconds * 2 ** (attempt - 1))

        if response.status_code >= 400:
            try:
                body = response.json()
            except ValueError:
                body = None
            raise BookingServiceError(
                response.status_code, body if isinstance(body, dict) else {"message": "Booking service error"}
            )
        return response.json() if response.content else None

    def _get(self, path: str) -> Any:
        return self._request("GET", path, safe_to_retry=True)

    def load_sample_data(self) -> BookingStateSnapshot:
        return BookingStateSnapshot.model_validate(self._request("POST", "/api/sample-data/load"))

    def get_state(self) -> BookingStateSnapshot:
        return BookingStateSnapshot.model_validate(self._get("/api/state"))

    def get_train_details(self, train_id: str) -> Train:
        return Train.model_validate(self._get(f"/api/trains/{train_id}"))

    def get_affected_guests(self, train_id: str) -> list[Guest]:
        return [Guest.model_validate(g) for g in self._get(f"/api/trains/{train_id}/guests")]

    def get_current_allocations(self, guest_ids: list[str]) -> list[Allocation]:
        rows = self._request("POST", "/api/allocations/by-guests", {"guestIds": guest_ids}, safe_to_retry=True)
        return [Allocation.model_validate(a) for a in rows]

    def ingest_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/events/ingest", payload)

    def save_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/proposals", proposal)

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        return self._get(f"/api/proposals/{proposal_id}")

    def list_proposals(self) -> list[dict[str, Any]]:
        return self._get("/api/proposals")

    def approve_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/proposals/{proposal_id}/approve", payload, safe_to_retry=True)

    def reject_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/proposals/{proposal_id}/reject", payload, safe_to_retry=True)

    def expire_proposal(self, proposal_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/proposals/{proposal_id}/expire", safe_to_retry=True)

    def commit_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Deduplicated by commitIdempotencyKey, which is identical on every attempt
        return self._request("POST", f"/api/proposals/{proposal_id}/commit", payload, safe_to_retry=True)

    def save_task_token(self, proposal_id: str, task_token: str) -> None:
        self._request("PUT", f"/api/proposals/{proposal_id}/task-token", {"taskToken": task_token}, safe_to_retry=True)

    def get_task_token(self, proposal_id: str) -> Optional[str]:
        return self._get_or_none(f"/api/proposals/{proposal_id}/task-token", "TASK_TOKEN_NOT_FOUND", "taskToken")

    def save_session(self, session: dict[str, Any]) -> dict[str, Any]:
        path = f"/api/disruption-sessions/{quote(session['eventId'], safe='')}"
        return self._request("PUT", path, session, safe_to_retry=True)

    def get_session(self, event_id: str) -> Optional[dict[str, Any]]:
        return self._get_or_none(f"/api/disruption-sessions/{quote(event_id, safe='')}", "SESSION_NOT_FOUND")

    def list_sessions(self) -> list[dict[str, Any]]:
        return self._get("/api/disruption-sessions")

    def _get_or_none(self, path: str, missing_code: str, field: Optional[str] = None) -> Any:
        try:
            body = self._get(path)
        except BookingServiceError as err:
            if err.error_code == missing_code:
                return None
            raise
        return body[field] if field else body

    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST", "/api/bookings/allocate", payload, safe_to_retry=bool(payload.get("idempotencyKey"))
        )

    def release_allocation(self, allocation_id: str) -> None:
        self._request("DELETE", f"/api/bookings/{allocation_id}")

    def record_audit(self, event: dict[str, Any]) -> None:
        self._request("POST", "/api/audit", event)

    def list_audit(self) -> list[dict[str, Any]]:
        return self._get("/api/audit")


def build_booking_client(settings: Settings) -> HttpBookingClient:
    if settings.booking_function_name:
        import boto3

        transport = LambdaInvokeTransport(
            settings.booking_function_name, boto3.client("lambda", region_name=settings.aws_region)
        )
        return HttpBookingClient("http://booking.internal", service_token=settings.service_token, transport=transport)
    return HttpBookingClient(settings.booking_service_url, service_token=settings.service_token)


class InMemoryBookingClient:
    """Test double matching BookingClientProtocol for fast isolated unit tests."""

    def __init__(self, snapshot: BookingStateSnapshot) -> None:
        self._snapshot = snapshot.model_copy(deep=True)
        self._proposals: dict[str, dict[str, Any]] = {}
        self._events: set[str] = set()
        self._audit: list[dict[str, Any]] = []
        self._sessions: dict[str, dict[str, Any]] = {}
        self._task_tokens: dict[str, str] = {}

    def load_sample_data(self) -> BookingStateSnapshot:
        return self._snapshot.model_copy(deep=True)

    def get_state(self) -> BookingStateSnapshot:
        return self._snapshot.model_copy(deep=True)

    def get_train_details(self, train_id: str) -> Train:
        for t in self._snapshot.trains:
            if t.trainId == train_id:
                return t
        raise KeyError(f"Train not found: {train_id}")

    def get_affected_guests(self, train_id: str) -> list[Guest]:
        return [g for g in self._snapshot.guests if g.trainId == train_id]

    def get_current_allocations(self, guest_ids: list[str]) -> list[Allocation]:
        ids = set(guest_ids)
        return [a for a in self._snapshot.allocations if a.guestId in ids]

    def ingest_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        eid = payload["eventId"]
        if eid in self._events:
            return {
                "eventId": eid,
                "status": "DUPLICATE_IGNORED",
                "duplicate": True,
                "outOfOrder": False,
                "stateVersion": self._snapshot.stateVersion,
                "message": "Duplicate ignored",
            }
        self._events.add(eid)
        return {
            "eventId": eid,
            "status": "ACCEPTED",
            "duplicate": False,
            "outOfOrder": False,
            "stateVersion": self._snapshot.stateVersion,
            "message": "Accepted",
        }

    def save_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        self._proposals[proposal["proposalId"]] = proposal
        return proposal

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        return self._proposals[proposal_id]

    def list_proposals(self) -> list[dict[str, Any]]:
        return list(self._proposals.values())

    def approve_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        p = self._proposals[proposal_id]
        p["status"] = "APPROVED"
        p["approvedBy"] = payload.get("hostActor")
        return p

    def reject_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        p = self._proposals[proposal_id]
        p["status"] = "REJECTED"
        return p

    def commit_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        p = self._proposals[proposal_id]
        p["status"] = "COMMITTED"
        self._snapshot.stateVersion += 1
        return {
            "proposalId": proposal_id,
            "commitIdempotencyKey": payload["commitIdempotencyKey"],
            "status": "COMMITTED",
            "newStateVersion": self._snapshot.stateVersion,
            "idempotentReplay": False,
            "message": "Committed",
        }

    def expire_proposal(self, proposal_id: str) -> dict[str, Any]:
        p = self._proposals[proposal_id]
        if p["status"] in ("PROPOSED", "AWAITING_APPROVAL"):
            p["status"] = "EXPIRED"
        return p

    def save_task_token(self, proposal_id: str, task_token: str) -> None:
        self._task_tokens[proposal_id] = task_token

    def get_task_token(self, proposal_id: str) -> Optional[str]:
        return self._task_tokens.get(proposal_id)

    def save_session(self, session: dict[str, Any]) -> dict[str, Any]:
        self._sessions[session["eventId"]] = dict(session)
        return session

    def get_session(self, event_id: str) -> Optional[dict[str, Any]]:
        session = self._sessions.get(event_id)
        return dict(session) if session else None

    def list_sessions(self) -> list[dict[str, Any]]:
        return [dict(s) for s in reversed(self._sessions.values())]

    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._snapshot.stateVersion += 1
        return {"allocationId": f"ALLOC-{self._snapshot.stateVersion}", **payload}

    def release_allocation(self, allocation_id: str) -> None:
        self._snapshot.stateVersion += 1

    def record_audit(self, event: dict[str, Any]) -> None:
        self._audit.append(event)

    def list_audit(self) -> list[dict[str, Any]]:
        return list(self._audit)
