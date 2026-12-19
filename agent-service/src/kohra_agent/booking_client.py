from __future__ import annotations

from typing import Any, Protocol
import httpx

from kohra_agent.models import Allocation, BookingStateSnapshot, Guest, Train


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
    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]: ...
    def record_audit(self, event: dict[str, Any]) -> None: ...
    def list_audit(self) -> list[dict[str, Any]]: ...


class HttpBookingClient:
    """HTTP client communicating with the authoritative Java 21 Booking Service."""

    def __init__(self, base_url: str = "http://localhost:8080", timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _client(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=self.timeout)

    def load_sample_data(self) -> BookingStateSnapshot:
        with self._client() as client:
            r = client.post("/api/sample-data/load")
            r.raise_for_status()
            return BookingStateSnapshot.model_validate(r.json())

    def get_state(self) -> BookingStateSnapshot:
        with self._client() as client:
            r = client.get("/api/state")
            r.raise_for_status()
            return BookingStateSnapshot.model_validate(r.json())

    def get_train_details(self, train_id: str) -> Train:
        with self._client() as client:
            r = client.get(f"/api/trains/{train_id}")
            r.raise_for_status()
            return Train.model_validate(r.json())

    def get_affected_guests(self, train_id: str) -> list[Guest]:
        with self._client() as client:
            r = client.get(f"/api/trains/{train_id}/guests")
            r.raise_for_status()
            return [Guest.model_validate(g) for g in r.json()]

    def get_current_allocations(self, guest_ids: list[str]) -> list[Allocation]:
        with self._client() as client:
            r = client.post("/api/allocations/by-guests", json={"guestIds": guest_ids})
            r.raise_for_status()
            return [Allocation.model_validate(a) for a in r.json()]

    def ingest_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post("/api/events/ingest", json=payload)
            r.raise_for_status()
            return r.json()

    def save_proposal(self, proposal: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post("/api/proposals", json=proposal)
            r.raise_for_status()
            return r.json()

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        with self._client() as client:
            r = client.get(f"/api/proposals/{proposal_id}")
            r.raise_for_status()
            return r.json()

    def list_proposals(self) -> list[dict[str, Any]]:
        with self._client() as client:
            r = client.get("/api/proposals")
            r.raise_for_status()
            return r.json()

    def approve_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post(f"/api/proposals/{proposal_id}/approve", json=payload)
            if r.status_code >= 400:
                raise BookingServiceError(r.status_code, r.json())
            return r.json()

    def reject_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post(f"/api/proposals/{proposal_id}/reject", json=payload)
            if r.status_code >= 400:
                raise BookingServiceError(r.status_code, r.json())
            return r.json()

    def commit_proposal(self, proposal_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post(f"/api/proposals/{proposal_id}/commit", json=payload)
            if r.status_code >= 400:
                raise BookingServiceError(r.status_code, r.json())
            return r.json()

    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._client() as client:
            r = client.post("/api/bookings/allocate", json=payload)
            if r.status_code >= 400:
                raise BookingServiceError(r.status_code, r.json())
            return r.json()

    def record_audit(self, event: dict[str, Any]) -> None:
        with self._client() as client:
            r = client.post("/api/audit", json=event)
            r.raise_for_status()

    def list_audit(self) -> list[dict[str, Any]]:
        with self._client() as client:
            r = client.get("/api/audit")
            r.raise_for_status()
            return r.json()


class BookingServiceError(RuntimeError):
    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self.payload = payload
        super().__init__(payload.get("message", f"Booking service error {status_code}"))


class InMemoryBookingClient:
    """Test double matching BookingClientProtocol for fast isolated unit tests."""

    def __init__(self, snapshot: BookingStateSnapshot) -> None:
        self._snapshot = snapshot.model_copy(deep=True)
        self._proposals: dict[str, dict[str, Any]] = {}
        self._events: set[str] = set()
        self._audit: list[dict[str, Any]] = []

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

    def allocate_seats(self, payload: dict[str, Any]) -> dict[str, Any]:
        return payload

    def record_audit(self, event: dict[str, Any]) -> None:
        self._audit.append(event)

    def list_audit(self) -> list[dict[str, Any]]:
        return list(self._audit)
