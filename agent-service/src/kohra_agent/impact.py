from __future__ import annotations

from kohra_agent.models import (
    BookingStateSnapshot,
    DisruptionImpactAnalysis,
    ObjectiveWeights,
    OptimizerOutput,
    Train,
    ValidationResult,
)
from kohra_agent.time_utils import parse_hhmm


def build_impact_analysis(
    snapshot: BookingStateSnapshot,
    train: Train,
    affected_guest_ids: list[str],
    opt_output: OptimizerOutput,
    validation: ValidationResult,
    weights: ObjectiveWeights | None = None,
) -> DisruptionImpactAnalysis:
    """
    Disruption Impact Analysis (PRD Section 13).
    Strictly computes metrics from real state data; labels any uncomputable metric 'unavailable'.
    """
    cabs_by_id = {c.cabId: c for c in snapshot.cabs}
    affected_set = set(affected_guest_ids)

    # Before state metrics
    before_active_cabs = {a.cabId for a in snapshot.allocations}
    if all(cabs_by_id[cid].estimatedCost is not None for cid in before_active_cabs if cid in cabs_by_id):
        before_cost: float | str = round(
            sum(float(cabs_by_id[cid].estimatedCost) for cid in before_active_cabs if cid in cabs_by_id), 2
        )
    else:
        before_cost = "unavailable"

    # Before average waiting time for affected guests (pickupTime - scheduledArrival)
    before_waits: list[int] = []
    for a in snapshot.allocations:
        if a.guestId in affected_set:
            try:
                before_waits.append(max(0, parse_hhmm(a.pickupTime) - parse_hhmm(train.scheduledArrival)))
            except ValueError:
                pass
    before_avg_wait: float | str = (
        round(sum(before_waits) / len(before_waits), 1) if before_waits else "unavailable"
    )

    # After state metrics
    after_cost: float | str = (
        opt_output.estimated_total_cost if opt_output.estimated_total_cost is not None else "unavailable"
    )
    after_avg_wait: float | str = (
        opt_output.estimated_avg_waiting_minutes
        if opt_output.estimated_avg_waiting_minutes is not None
        else "unavailable"
    )

    affected_cab_ids = sorted(
        {a.cabId for a in snapshot.allocations if a.guestId in affected_set}
        | {pa.cabId for pa in opt_output.proposed_assignments}
    )
    untouched_guest_ids = [g.guestId for g in snapshot.guests if g.guestId not in affected_set]

    moved_count = sum(1 for c in opt_output.changed_assignments if c.changed)
    if opt_output.solver_status in ("OPTIMAL", "FEASIBLE"):
        cost_note = (
            f"Estimated active fleet cost moves from {before_cost} to {after_cost}."
            if before_cost != "unavailable" and after_cost != "unavailable"
            else "One or more cab cost inputs are missing; cost delta is labeled unavailable."
        )
        tradeoff = (
            f"OR-Tools ({opt_output.solver_status}) reassigned {moved_count} of {len(affected_guest_ids)} affected guest(s) "
            f"while leaving {len(untouched_guest_ids)} unaffected guest(s) untouched. {cost_note}"
        )
    else:
        tradeoff = opt_output.infeasibility_reason or "No feasible allocation exists under current constraints."

    return DisruptionImpactAnalysis(
        booking_status="PROPOSED_NOT_COMMITTED",
        affected_guest_ids=affected_guest_ids,
        affected_cab_ids=affected_cab_ids,
        changed_assignments=opt_output.changed_assignments,
        untouched_guest_ids=untouched_guest_ids,
        before_estimated_cost=before_cost,  # type: ignore[arg-type]
        after_estimated_cost=after_cost,  # type: ignore[arg-type]
        before_avg_waiting_minutes=before_avg_wait,  # type: ignore[arg-type]
        after_avg_waiting_minutes=after_avg_wait,  # type: ignore[arg-type]
        hard_constraint_summary=validation.checks,
        tradeoff_explanation=tradeoff,
        objective_weights=weights,
    )
