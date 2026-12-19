from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import uuid
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from kohra_agent.agent import KohraAgentOrchestrator
from kohra_agent.booking_client import BookingClientProtocol, BookingServiceError, HttpBookingClient
from kohra_agent.models import ObjectiveWeights


class DisruptionIntakeBody(BaseModel):
    message: str
    eventId: Optional[str] = None
    clarificationReply: Optional[str] = None
    weights: Optional[ObjectiveWeights] = None
    eventTimestamp: Optional[str] = None


class ApproveAndCommitBody(BaseModel):
    hostActor: str = "Wedding Coordinator"
    authToken: str = "kohra-host-approve"
    expectedVersion: int
    commitIdempotencyKey: Optional[str] = None
    reason: Optional[str] = "Approved by host"


class RejectBody(BaseModel):
    hostActor: str = "Wedding Coordinator"
    authToken: str = "kohra-host-approve"
    reason: Optional[str] = "Rejected by host"


class ConcurrencyDemoBody(BaseModel):
    cabId: str = "CAB-02"
    seatsPerRequest: int = 2


def create_app(booking_client: Optional[BookingClientProtocol] = None) -> FastAPI:
    client: BookingClientProtocol = booking_client or HttpBookingClient(
        base_url=os.getenv("BOOKING_SERVICE_URL", "http://localhost:8080")
    )
    orchestrator = KohraAgentOrchestrator(booking_client=client)

    app = FastAPI(title="Kohra Agent & Optimization API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "kohra-agent-service"}

    @app.post("/api/sample-data/load")
    def load_sample_data() -> dict[str, Any]:
        return client.load_sample_data().model_dump()

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        return client.get_state().model_dump()

    @app.post("/api/disruptions")
    def submit_disruption(body: DisruptionIntakeBody) -> dict[str, Any]:
        return orchestrator.handle_disruption_message(
            message=body.message,
            event_id=body.eventId,
            clarification_reply=body.clarificationReply,
            weights=body.weights,
            event_timestamp=body.eventTimestamp,
        )

    @app.get("/api/proposals")
    def list_proposals() -> list[dict[str, Any]]:
        return client.list_proposals()

    @app.post("/api/proposals/{proposal_id}/approve-and-commit")
    def approve_and_commit(proposal_id: str, body: ApproveAndCommitBody) -> dict[str, Any]:
        try:
            approved = client.approve_proposal(
                proposal_id,
                {
                    "hostActor": body.hostActor,
                    "authToken": body.authToken,
                    "reason": body.reason,
                },
            )
            commit_key = body.commitIdempotencyKey or f"commit-{proposal_id}-v{body.expectedVersion}"
            commit_res = client.commit_proposal(
                proposal_id,
                {
                    "commitIdempotencyKey": commit_key,
                    "expectedVersion": body.expectedVersion,
                    "actor": body.hostActor,
                },
            )
            return {"proposal": approved, "commit": commit_res}
        except BookingServiceError as err:
            raise HTTPException(status_code=err.status_code, detail=err.payload) from err

    @app.post("/api/proposals/{proposal_id}/reject")
    def reject_proposal(proposal_id: str, body: RejectBody) -> dict[str, Any]:
        try:
            return client.reject_proposal(
                proposal_id,
                {
                    "hostActor": body.hostActor,
                    "authToken": body.authToken,
                    "reason": body.reason,
                },
            )
        except BookingServiceError as err:
            raise HTTPException(status_code=err.status_code, detail=err.payload) from err

    @app.post("/api/reliability/simulate-concurrency")
    def simulate_concurrency(body: ConcurrencyDemoBody) -> dict[str, Any]:
        """
        Fires two simultaneous seat allocation requests against the Java booking service
        to demonstrate atomic concurrency control (PRD Section 8.4 & 15).
        """
        run_id = uuid.uuid4().hex[:6].upper()

        def attempt(slot: int) -> dict[str, Any]:
            try:
                alloc = client.allocate_seats(
                    {
                        "idempotencyKey": f"race-{run_id}-{slot}",
                        "guestId": f"G-RACE-{run_id}-{slot}",
                        "cabId": body.cabId,
                        "pickupTime": "09:00",
                        "seats": body.seatsPerRequest,
                    }
                )
                return {"request": slot, "outcome": "SUCCESS", "allocation": alloc}
            except BookingServiceError as err:
                return {"request": slot, "outcome": "REJECTED", "status": err.status_code, "error": err.payload}

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(attempt, 1)
            f2 = pool.submit(attempt, 2)
            results = [f1.result(), f2.result()]

        state_after = client.get_state().model_dump()
        return {
            "cabId": body.cabId,
            "seatsPerRequest": body.seatsPerRequest,
            "results": results,
            "cabOccupiedSeats": state_after["cabOccupiedSeats"].get(body.cabId),
            "stateVersion": state_after["stateVersion"],
        }

    @app.get("/api/audit")
    def get_audit() -> list[dict[str, Any]]:
        return client.list_audit()

    return app


app = create_app()
