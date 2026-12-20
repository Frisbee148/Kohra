from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class Train(BaseModel):
    trainId: str
    name: str
    station: str
    scheduledArrival: str
    revisedArrival: str
    delayMinutes: int = 0
    status: str = "ON_TIME"
    lastUpdatedAt: Optional[str] = None


class Guest(BaseModel):
    guestId: str
    name: str
    trainId: str
    groupId: str
    child: bool = False
    guardianId: Optional[str] = None
    seatsRequired: int = 1
    # Set when the guest no longer travels on the train's timetable
    revisedArrival: Optional[str] = None


class Cab(BaseModel):
    cabId: str
    label: str
    vendor: str
    capacity: int
    availableFrom: str
    availableUntil: str
    estimatedCost: Optional[float] = None
    pickupLocation: str
    pickupInconvenienceScore: int = 1
    simulated: bool = True


class Allocation(BaseModel):
    allocationId: str
    guestId: str
    cabId: str
    pickupTime: str
    seats: int
    status: str = "CONFIRMED"


class ProposedAssignment(BaseModel):
    guestId: str
    cabId: str
    pickupTime: str
    seats: int


class ObjectiveWeights(BaseModel):
    alpha_cost: float = Field(default=1.0, ge=0, le=1000)
    beta_waiting_time: float = Field(default=10.0, ge=0, le=1000)
    gamma_reassignment: float = Field(default=200.0, ge=0, le=1000)
    delta_inconvenience: float = Field(default=50.0, ge=0, le=1000)


class OptimizerInput(BaseModel):
    affected_guests: list[Guest]
    all_guests: list[Guest]
    cabs: list[Cab]
    current_allocations: list[Allocation]
    revised_arrival: str
    host_budget: float
    weights: ObjectiveWeights = Field(default_factory=ObjectiveWeights)
    time_limit_seconds: float = 5.0


class AssignmentChange(BaseModel):
    guestId: str
    guestName: str
    fromCabId: Optional[str]
    toCabId: str
    fromPickupTime: Optional[str]
    toPickupTime: str
    changed: bool


class OptimizerOutput(BaseModel):
    solver_status: Literal["OPTIMAL", "FEASIBLE", "INFEASIBLE", "TIMEOUT_OR_UNKNOWN"]
    proposed_assignments: list[ProposedAssignment] = Field(default_factory=list)
    unassigned_guest_ids: list[str] = Field(default_factory=list)
    changed_assignments: list[AssignmentChange] = Field(default_factory=list)
    estimated_total_cost: Optional[float] = None
    estimated_avg_waiting_minutes: Optional[float] = None
    objective_value: Optional[float] = None
    infeasibility_reason: Optional[str] = None
    constraint_notes: list[str] = Field(default_factory=list)


class ValidationCheck(BaseModel):
    rule: str
    passed: bool
    detail: str


class ValidationResult(BaseModel):
    valid: bool
    checks: list[ValidationCheck] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class ExtractedDisruption(BaseModel):
    raw_message: str
    train_id: Optional[str] = None
    train_name: Optional[str] = None
    delay_minutes: Optional[int] = None
    revised_arrival: Optional[str] = None
    location: Optional[str] = None
    mentioned_guests: list[str] = Field(default_factory=list)
    needs_clarification: bool = False
    clarification_questions: list[str] = Field(default_factory=list)
    extraction_source: str = "deterministic-local"
    # TRAIN: everyone on the train. GUESTS: only affected_guest_ids; the train itself runs as scheduled.
    scope: Literal["TRAIN", "GUESTS"] = "TRAIN"
    affected_guest_ids: list[str] = Field(default_factory=list)


class DisruptionImpactAnalysis(BaseModel):
    booking_status: str = "PROPOSED_NOT_COMMITTED"
    affected_guest_ids: list[str]
    affected_cab_ids: list[str]
    changed_assignments: list[AssignmentChange]
    untouched_guest_ids: list[str]
    before_estimated_cost: float | Literal["unavailable"]
    after_estimated_cost: float | Literal["unavailable"]
    before_avg_waiting_minutes: float | Literal["unavailable"]
    after_avg_waiting_minutes: float | Literal["unavailable"]
    hard_constraint_summary: list[ValidationCheck]
    tradeoff_explanation: str
    objective_weights: Optional[ObjectiveWeights] = None


class BookingStateSnapshot(BaseModel):
    weddingName: str
    simulatedData: bool
    stateVersion: int
    hostBudget: float
    trains: list[Train]
    guests: list[Guest]
    cabs: list[Cab]
    allocations: list[Allocation]
    cabOccupiedSeats: dict[str, int]
    proposals: list[dict[str, Any]] = Field(default_factory=list)
