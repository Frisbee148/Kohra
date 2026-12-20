from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import logging
import time
from typing import Any, Awaitable, Callable, Literal, Optional
import uuid

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field

from kohra_agent.agent import SESSION_FIELDS, KohraAgentOrchestrator, is_settled
from kohra_agent.authz import (
    Action,
    AuthorizationDenied,
    Authorizer,
    Principal,
    build_authorizer,
    require,
    token_matches,
)
from kohra_agent.booking_client import BookingClientProtocol, BookingServiceError, build_booking_client
from kohra_agent.bootstrap import build_orchestrator, build_queue, build_workflow
from kohra_agent.messaging import DisruptionQueue
from kohra_agent.models import ObjectiveWeights
from kohra_agent.observability import configure_logging, correlation_id, log_event
from kohra_agent.settings import DEV_HOST_TOKEN, Settings
from kohra_agent.workflow import ApprovalWorkflow, commit_key

# How long an approval request waits for Step Functions to finish the commit before answering "pending"
WORKFLOW_COMMIT_WAIT_SECONDS = 8.0


class DisruptionIntakeBody(BaseModel):
    message: Optional[str] = Field(default=None, max_length=4000)
    eventId: Optional[str] = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    clarificationReply: Optional[str] = Field(default=None, max_length=4000)
    weights: Optional[ObjectiveWeights] = None
    eventTimestamp: Optional[datetime] = None


class HostCredentials(BaseModel):
    hostActor: str = Field(default="Wedding Coordinator", min_length=1)
    authToken: str = DEV_HOST_TOKEN


class ApproveAndCommitBody(HostCredentials):
    expectedVersion: int
    commitIdempotencyKey: Optional[str] = None
    reason: Optional[str] = "Approved by host"


class RejectBody(HostCredentials):
    reason: Optional[str] = "Rejected by host"


class ManualAllocationBody(HostCredentials):
    guestId: str
    cabId: str
    pickupTime: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    idempotencyKey: Optional[str] = None


class ConcurrencyDemoBody(BaseModel):
    cabId: str = "CAB-02"
    seatsPerRequest: int = 2


def create_app(
    booking_client: Optional[BookingClientProtocol] = None,
    settings: Optional[Settings] = None,
    authorizer: Optional[Authorizer] = None,
    queue: Optional[DisruptionQueue] = None,
    workflow: Optional[ApprovalWorkflow] = None,
    orchestrator: Optional[KohraAgentOrchestrator] = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging()
    client: BookingClientProtocol = booking_client or build_booking_client(settings)
    authorizer = authorizer or build_authorizer(settings)
    queue = queue or build_queue(settings)
    workflow = workflow or build_workflow(settings)
    orchestrator = orchestrator or build_orchestrator(settings, client, authorizer, workflow)

    app = FastAPI(title="Kohra Agent & Optimization API", version="0.2.0")

    @app.middleware("http")
    async def authenticate_and_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        token = correlation_id.set(request.headers.get("x-correlation-id") or uuid.uuid4().hex)
        started = time.monotonic()
        try:
            scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
            bearer = bearer if scheme.lower() == "bearer" else ""
            request.state.principal = (
                Principal.HOST if token_matches(bearer, settings.host_token) else Principal.COORDINATOR
            )
            authenticated = (
                not settings.api_token
                or token_matches(bearer, settings.api_token)
                or request.state.principal == Principal.HOST
            )
            if request.url.path.startswith("/api/") and not authenticated:
                response: Response = JSONResponse(
                    {"errorCode": "UNAUTHENTICATED", "message": "A valid access token is required"}, status_code=401
                )
            else:
                response = await call_next(request)
            response.headers["X-Correlation-Id"] = str(correlation_id.get())
            log_event(
                "HTTP_REQUEST",
                method=request.method,
                path=request.url.path,
                httpStatus=response.status_code,
                durationMs=round((time.monotonic() - started) * 1000),
            )
            return response
        finally:
            correlation_id.reset(token)

    # Added after the auth middleware so it wraps it: browsers get CORS headers on 401s and preflights
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins or ([] if settings.production else ["*"]),
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-Id", "X-Host-Actor", "X-Host-Token"],
    )

    @app.exception_handler(BookingServiceError)
    def booking_error(_: Request, err: BookingServiceError) -> JSONResponse:
        return JSONResponse({"detail": err.payload}, status_code=err.status_code)

    @app.exception_handler(httpx.TransportError)
    def booking_unreachable(_: Request, err: httpx.TransportError) -> JSONResponse:
        log_event("BOOKING_SERVICE_UNREACHABLE", logging.ERROR, errorType=type(err).__name__)
        return JSONResponse(
            {"detail": {"errorCode": "BOOKING_SERVICE_UNAVAILABLE", "message": "Booking service did not respond"}},
            status_code=503,
        )

    @app.exception_handler(AuthorizationDenied)
    def denied(_: Request, err: AuthorizationDenied) -> JSONResponse:
        return JSONResponse({"detail": {"errorCode": "UNAUTHORIZED_HOST", "message": str(err)}}, status_code=403)

    def authorize_host(
        request: Request, host_token: Optional[str], action: Action, proposal_id: Optional[str] = None
    ) -> None:
        principal = (
            Principal.HOST if token_matches(host_token, settings.host_token) else request.state.principal
        )
        proposal = client.get_proposal(proposal_id) if proposal_id else None
        try:
            require(authorizer, principal, action, proposal)
        except AuthorizationDenied:
            client.record_audit(
                {
                    "auditId": f"AUD-{uuid.uuid4().hex[:12].upper()}",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "eventType": "HOST_AUTH_FAILED",
                    "eventId": None,
                    "proposalId": proposal_id,
                    "stateVersion": 0,
                    "actor": str(principal),
                    "outcome": "DENIED",
                    "message": f"Policy denied {action} without host authorization",
                    "details": {},
                }
            )
            raise

    def require_demo_endpoints() -> None:
        if not settings.demo_endpoints:
            raise HTTPException(404, {"errorCode": "DEMO_DISABLED", "message": "Demo endpoints are turned off"})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "kohra-agent-service"}

    @app.post("/api/sample-data/load")
    def load_sample_data() -> dict[str, Any]:
        require_demo_endpoints()
        return client.load_sample_data().model_dump()

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        return client.get_state().model_dump()

    # ------------------------------------------------------------------ disruptions

    @app.post("/api/disruptions")
    def submit_disruption(body: DisruptionIntakeBody, response: Response) -> dict[str, Any]:
        session = client.get_session(body.eventId) if body.eventId else None
        if not (body.message or "").strip() and session is None:
            raise HTTPException(
                422, {"errorCode": "MESSAGE_REQUIRED", "message": "Describe the disruption, or reply to an open one"}
            )
        timestamp = (body.eventTimestamp or datetime.now(timezone.utc)).isoformat()
        if queue is None:
            return orchestrator.handle_disruption_message(
                message=body.message,
                event_id=body.eventId,
                clarification_reply=body.clarificationReply,
                weights=body.weights,
                event_timestamp=timestamp,
            )
        if session and is_settled(session):
            return describe_session(session)  # Already handled: report the outcome instead of queueing again

        event_id = body.eventId or f"EVT-{uuid.uuid4().hex[:8].upper()}"
        weights = body.weights.model_dump() if body.weights else None
        pending = session or {"eventId": event_id, "originalMessage": body.message, "weights": weights}
        client.save_session({**{k: pending.get(k) for k in SESSION_FIELDS}, "status": "QUEUED"})
        try:
            queue.enqueue(
                {
                    "eventId": event_id,
                    "message": body.message,
                    "clarificationReply": body.clarificationReply,
                    "weights": weights,
                    "eventTimestamp": timestamp,
                }
            )
        except Exception as exc:
            log_event("DISRUPTION_ENQUEUE_FAILED", logging.ERROR, eventId=event_id, errorType=type(exc).__name__)
            # Put the session back so the coordinator can simply submit again
            previous_status = session["status"] if session else "FAILED"
            client.save_session({**{k: pending.get(k) for k in SESSION_FIELDS}, "status": previous_status})
            raise HTTPException(
                503, {"errorCode": "QUEUE_UNAVAILABLE", "message": "The event could not be queued; try again"}
            ) from exc
        response.status_code = 202
        return {"eventId": event_id, "status": "QUEUED", "proposal": None}

    @app.get("/api/disruptions")
    def list_disruptions(
        status: Optional[Literal["QUEUED", "PROCESSING", "NEEDS_CLARIFICATION", "FAILED"]] = None,
    ) -> list[dict[str, Any]]:
        return [s for s in client.list_sessions() if status is None or s["status"] == status]

    @app.get("/api/disruptions/{event_id}")
    def get_disruption(event_id: str) -> dict[str, Any]:
        session = client.get_session(event_id)
        if session is None:
            raise HTTPException(404, {"errorCode": "SESSION_NOT_FOUND", "message": f"Unknown event {event_id}"})
        return describe_session(session)

    def describe_session(session: dict[str, Any]) -> dict[str, Any]:
        """Same shape as the synchronous POST response, so the dashboard treats both alike."""
        proposal = client.get_proposal(session["proposalId"]) if session.get("proposalId") else None
        return {
            "eventId": session["eventId"],
            "status": session["status"],
            "originalMessage": session.get("originalMessage"),
            "extractedFacts": session.get("extractedFacts"),
            "clarificationQuestions": session.get("clarificationQuestions") or [],
            "proposal": proposal,
            "error": session.get("error"),
        }

    # ------------------------------------------------------------------ proposals

    @app.get("/api/proposals")
    def list_proposals() -> list[dict[str, Any]]:
        return client.list_proposals()

    @app.post("/api/proposals/{proposal_id}/approve-and-commit")
    def approve_and_commit(proposal_id: str, body: ApproveAndCommitBody, request: Request) -> dict[str, Any]:
        """Safe to repeat after a lost response: approval and commit both recognise the retry."""
        authorize_host(request, body.authToken, Action.APPROVE, proposal_id)
        approved = client.approve_proposal(
            proposal_id, {"hostActor": body.hostActor, "authToken": body.authToken, "reason": body.reason}
        )
        task_token = client.get_task_token(proposal_id) if workflow else None
        if workflow and task_token and approved["status"] != "COMMITTED":
            workflow.approved(task_token, body.hostActor)
            return {"proposal": approved, "commit": await_workflow_commit(proposal_id)}

        commit = client.commit_proposal(
            proposal_id,
            {
                "commitIdempotencyKey": body.commitIdempotencyKey or commit_key(proposal_id, body.expectedVersion),
                "expectedVersion": body.expectedVersion,
                "actor": body.hostActor,
            },
        )
        return {"proposal": approved, "commit": commit}

    def await_workflow_commit(proposal_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + WORKFLOW_COMMIT_WAIT_SECONDS
        while True:
            proposal = client.get_proposal(proposal_id)
            if proposal["status"] == "COMMITTED":
                version = proposal["sourceStateVersion"] + 1
                return {
                    "proposalId": proposal_id,
                    "status": "COMMITTED",
                    "newStateVersion": version,
                    "message": f"Committed by the approval workflow to state v{version}",
                }
            if proposal["status"] != "APPROVED":
                raise HTTPException(
                    409,
                    {
                        "errorCode": f"PROPOSAL_{proposal['status']}",
                        "message": proposal.get("failureReason") or f"Proposal is {proposal['status']}",
                    },
                )
            if time.monotonic() >= deadline:
                return {
                    "proposalId": proposal_id,
                    "status": "PENDING",
                    "newStateVersion": None,
                    "message": "Approved; the approval workflow is still committing",
                }
            time.sleep(0.4)

    @app.post("/api/proposals/{proposal_id}/reject")
    def reject_proposal(proposal_id: str, body: RejectBody, request: Request) -> dict[str, Any]:
        authorize_host(request, body.authToken, Action.REJECT, proposal_id)
        rejected = client.reject_proposal(
            proposal_id, {"hostActor": body.hostActor, "authToken": body.authToken, "reason": body.reason}
        )
        task_token = client.get_task_token(proposal_id) if workflow else None
        if workflow and task_token:
            try:
                workflow.rejected(task_token)
            except Exception as exc:
                # The rejection itself is recorded; an unnotified execution just ends at its timeout
                log_event(
                    "WORKFLOW_CALLBACK_FAILED", logging.WARNING, proposalId=proposal_id, errorType=type(exc).__name__
                )
        return rejected

    # ------------------------------------------------------------------ manual bookings (FR-02)

    @app.post("/api/bookings/allocate", status_code=201)
    def allocate_manually(body: ManualAllocationBody, request: Request) -> dict[str, Any]:
        authorize_host(request, body.authToken, Action.MANAGE_BOOKINGS)
        guest = next((g for g in client.get_state().guests if g.guestId == body.guestId), None)
        if guest is None:
            raise HTTPException(404, {"errorCode": "GUEST_NOT_FOUND", "message": f"Unknown guest {body.guestId}"})
        return client.allocate_seats(
            {
                "idempotencyKey": body.idempotencyKey or f"manual-{uuid.uuid4().hex}",
                "guestId": body.guestId,
                "cabId": body.cabId,
                "pickupTime": body.pickupTime,
                "seats": guest.seatsRequired,
            }
        )

    @app.delete("/api/bookings/{allocation_id}", status_code=204)
    def release_manually(allocation_id: str, request: Request) -> None:
        # Sent as headers because many clients and proxies drop the body of a DELETE
        authorize_host(request, request.headers.get("x-host-token"), Action.MANAGE_BOOKINGS)
        client.release_allocation(allocation_id)

    # ------------------------------------------------------------------ reliability demos

    @app.post("/api/reliability/simulate-concurrency")
    def simulate_concurrency(body: ConcurrencyDemoBody) -> dict[str, Any]:
        """
        Fires two simultaneous seat allocation requests against the Java booking service
        to demonstrate atomic concurrency control (PRD Section 8.4 & 15).
        """
        require_demo_endpoints()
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

    @app.post("/api/reliability/simulate-state-change")
    def simulate_state_change() -> dict[str, Any]:
        """
        Makes real booking changes (one seat taken, then released) so the state version moves on and any
        pending proposal becomes stale, without leaving a demo passenger behind.
        """
        require_demo_endpoints()
        before = client.get_state()
        cab = next(
            (c for c in before.cabs if before.cabOccupiedSeats.get(c.cabId, 0) < c.capacity), None
        )
        if cab is None:
            raise HTTPException(409, {"errorCode": "NO_FREE_SEAT", "message": "Every cab is full"})
        run_id = uuid.uuid4().hex[:6].upper()
        allocation = client.allocate_seats(
            {
                "idempotencyKey": f"stale-demo-{run_id}",
                "guestId": f"G-DEMO-{run_id}",
                "cabId": cab.cabId,
                "pickupTime": cab.availableFrom,
                "seats": 1,
            }
        )
        client.release_allocation(allocation["allocationId"])
        after = client.get_state()
        return {
            "previousStateVersion": before.stateVersion,
            "stateVersion": after.stateVersion,
            "staleProposalIds": [
                p["proposalId"]
                for p in client.list_proposals()
                if p["status"] == "AWAITING_APPROVAL" and p["sourceStateVersion"] != after.stateVersion
            ],
        }

    @app.get("/api/audit")
    def get_audit() -> list[dict[str, Any]]:
        return client.list_audit()

    if settings.static_dir:
        # Dashboard and API share one origin in the cloud. Mounted last so it never shadows a route above.
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="dashboard")

    return app


def __getattr__(name: str) -> Any:
    # Lets "uvicorn kohra_agent.api:app" work without building an app as a side effect of importing
    if name == "app":
        instance = create_app()
        globals()["app"] = instance
        return instance
    raise AttributeError(name)
