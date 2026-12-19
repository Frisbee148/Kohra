from __future__ import annotations

from collections import defaultdict
from ortools.sat.python import cp_model

from kohra_agent.models import (
    AssignmentChange,
    Cab,
    Guest,
    OptimizerInput,
    OptimizerOutput,
    ProposedAssignment,
)
from kohra_agent.time_utils import add_minutes_hhmm, format_hhmm, parse_hhmm

PICKUP_BUFFER_MINUTES = 15


def _build_atomic_groups(affected_guests: list[Guest]) -> list[tuple[str, list[Guest]]]:
    """
    Group affected guests so that every child is bound into the exact same atomic group
    as their designated guardian (and family groupId).
    """
    by_id = {g.guestId: g for g in affected_guests}
    parent: dict[str, str] = {g.guestId: g.guestId for g in affected_guests}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # Union by shared groupId
    group_anchor: dict[str, str] = {}
    for g in affected_guests:
        if g.groupId:
            if g.groupId in group_anchor:
                union(group_anchor[g.groupId], g.guestId)
            else:
                group_anchor[g.groupId] = g.guestId

    # Explicitly union every child with their designated guardian
    for g in affected_guests:
        if g.child and g.guardianId and g.guardianId in by_id:
            union(g.guestId, g.guardianId)

    buckets: dict[str, list[Guest]] = defaultdict(list)
    for g in affected_guests:
        buckets[find(g.guestId)].append(g)

    result: list[tuple[str, list[Guest]]] = []
    for root_id, members in buckets.items():
        members_sorted = sorted(members, key=lambda m: m.guestId)
        label = members_sorted[0].groupId or root_id
        result.append((label, members_sorted))
    return result


def _compute_pickup_and_wait(revised_arrival: str, cab: Cab) -> tuple[str | None, int | None]:
    """
    Returns (proposed_pickup_hhmm, waiting_minutes) if cab is available for the revised arrival,
    otherwise (None, None).
    """
    arrival_min = parse_hhmm(revised_arrival)
    earliest_pickup = arrival_min + PICKUP_BUFFER_MINUTES
    cab_start = parse_hhmm(cab.availableFrom)
    cab_end = parse_hhmm(cab.availableUntil)

    effective_pickup = max(earliest_pickup, cab_start)
    if effective_pickup > cab_end:
        return None, None
    waiting = effective_pickup - arrival_min
    return format_hhmm(effective_pickup), waiting


def solve_cab_allocation(opt_input: OptimizerInput) -> OptimizerOutput:
    """
    Deterministic Google OR-Tools CP-SAT optimization engine (PRD Section 5).
    Never writes bookings; never silently emits an invalid plan.
    """
    affected_guests = opt_input.affected_guests
    if not affected_guests:
        return OptimizerOutput(
            solver_status="OPTIMAL",
            proposed_assignments=[],
            unassigned_guest_ids=[],
            changed_assignments=[],
            estimated_total_cost=0.0,
            estimated_avg_waiting_minutes=0.0,
            objective_value=0.0,
            constraint_notes=["No affected guests to reallocate."],
        )

    affected_ids = {g.guestId for g in affected_guests}
    cabs_by_id = {c.cabId: c for c in opt_input.cabs}
    alloc_by_guest = {a.guestId: a for a in opt_input.current_allocations}

    # Compute seats occupied by UNAFFECTED guests (these stay fixed)
    unaffected_seats: dict[str, int] = defaultdict(int)
    unaffected_active_cabs: set[str] = set()
    for alloc in opt_input.current_allocations:
        if alloc.guestId not in affected_ids:
            unaffected_seats[alloc.cabId] += alloc.seats
            unaffected_active_cabs.add(alloc.cabId)

    groups = _build_atomic_groups(affected_guests)
    total_affected_seats = sum(g.seatsRequired for g in affected_guests)

    # Pre-compute feasible (group, cab) pairs & pickup times
    cab_pickup_info: dict[str, tuple[str | None, int | None]] = {
        cab.cabId: _compute_pickup_and_wait(opt_input.revised_arrival, cab)
        for cab in opt_input.cabs
    }

    available_capacity_total = 0
    for cab in opt_input.cabs:
        pickup_hhmm, _ = cab_pickup_info[cab.cabId]
        if pickup_hhmm is not None:
            rem = max(0, cab.capacity - unaffected_seats[cab.cabId])
            available_capacity_total += rem

    if available_capacity_total < total_affected_seats:
        return OptimizerOutput(
            solver_status="INFEASIBLE",
            proposed_assignments=[],
            unassigned_guest_ids=[g.guestId for g in affected_guests],
            infeasibility_reason=(
                f"Insufficient available cab capacity for revised arrival {opt_input.revised_arrival}: "
                f"need {total_affected_seats} seat(s) across {len(groups)} group(s), "
                f"but only {available_capacity_total} seat(s) are available in compatible cab windows."
            ),
            constraint_notes=["Capacity/availability pre-check failed before solver search."],
        )

    model = cp_model.CpModel()

    # Decision variables: x[(group_idx, cab_id)] in {0, 1}
    x: dict[tuple[int, str], cp_model.IntVar] = {}
    for gi, (group_label, members) in enumerate(groups):
        group_seats = sum(m.seatsRequired for m in members)
        for cab in opt_input.cabs:
            pickup_hhmm, _ = cab_pickup_info[cab.cabId]
            rem_cap = cab.capacity - unaffected_seats[cab.cabId]
            var = model.NewBoolVar(f"x_{gi}_{cab.cabId}")
            x[(gi, cab.cabId)] = var
            # Hard constraint: Cab must be available in window & have enough capacity for the atomic group
            if pickup_hhmm is None or group_seats > rem_cap:
                model.Add(var == 0)

    # Hard constraint 1: Every guest group assigned to exactly one cab: sum_j x(i, j) = 1
    for gi in range(len(groups)):
        model.Add(sum(x[(gi, cab.cabId)] for cab in opt_input.cabs) == 1)

    # Hard constraint 2: Cab capacity: sum_i seats(i) * x(i, j) <= available_capacity(j)
    for cab in opt_input.cabs:
        rem_cap = max(0, cab.capacity - unaffected_seats[cab.cabId])
        model.Add(
            sum(
                sum(m.seatsRequired for m in groups[gi][1]) * x[(gi, cab.cabId)]
                for gi in range(len(groups))
            )
            <= rem_cap
        )

    # Cab activation binary variable y[cab_id]
    y: dict[str, cp_model.IntVar] = {}
    for cab in opt_input.cabs:
        y[cab.cabId] = model.NewBoolVar(f"y_{cab.cabId}")
        if cab.cabId in unaffected_active_cabs:
            model.Add(y[cab.cabId] == 1)
        for gi in range(len(groups)):
            model.Add(y[cab.cabId] >= x[(gi, cab.cabId)])

    # Hard constraint 3: Host budget (scaled by 100 for integer CP-SAT precision)
    # Only constrain cabs with known cost; missing cost treated as 0 in solver and flagged unavailable in metrics
    scale = 100
    budget_scaled = int(round(opt_input.host_budget * scale))
    cost_terms = []
    for cab in opt_input.cabs:
        cab_cost = cab.estimatedCost if cab.estimatedCost is not None else 0.0
        cost_terms.append(int(round(cab_cost * scale)) * y[cab.cabId])
    model.Add(sum(cost_terms) <= budget_scaled)

    # Soft objective function (PRD Section 5.2):
    # Z = alpha * transportation_cost + beta * guest_waiting_time
    #   + gamma * reassignment_penalty + delta * pickup_inconvenience
    w = opt_input.weights
    obj_terms = []

    for cab in opt_input.cabs:
        cab_cost = cab.estimatedCost if cab.estimatedCost is not None else 0.0
        obj_terms.append(int(round(w.alpha_cost * cab_cost * 10)) * y[cab.cabId])

    for gi, (_, members) in enumerate(groups):
        seats = sum(m.seatsRequired for m in members)
        orig_cabs = {alloc_by_guest[m.guestId].cabId for m in members if m.guestId in alloc_by_guest}
        for cab in opt_input.cabs:
            _, wait_min = cab_pickup_info[cab.cabId]
            if wait_min is None:
                continue
            wait_cost = int(round(w.beta_waiting_time * wait_min * seats * 10))
            reassigned = 0 if (len(orig_cabs) == 1 and cab.cabId in orig_cabs) else 1
            reassign_cost = int(round(w.gamma_reassignment * reassigned * seats * 10))
            inconv_cost = int(round(w.delta_inconvenience * cab.pickupInconvenienceScore * seats * 10))
            obj_terms.append((wait_cost + reassign_cost + inconv_cost) * x[(gi, cab.cabId)])

    model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.05, float(opt_input.time_limit_seconds))
    status = solver.Solve(model)

    if status == cp_model.OPTIMAL:
        solver_status = "OPTIMAL"
    elif status == cp_model.FEASIBLE:
        solver_status = "FEASIBLE"
    elif status == cp_model.INFEASIBLE:
        # Diagnose whether budget caused infeasibility
        min_active_cost = sum(
            (cabs_by_id[cid].estimatedCost or 0.0) for cid in unaffected_active_cabs if cid in cabs_by_id
        )
        reason = (
            f"No feasible cab assignment satisfies all hard constraints (capacity, guardian-child grouping, "
            f"availability window for {opt_input.revised_arrival}, and host budget {opt_input.host_budget:.0f})."
        )
        if min_active_cost > opt_input.host_budget:
            reason = (
                f"Host budget ({opt_input.host_budget:.0f}) is exceeded even by unaffected active cabs "
                f"({min_active_cost:.0f}); no feasible plan within budget."
            )
        return OptimizerOutput(
            solver_status="INFEASIBLE",
            proposed_assignments=[],
            unassigned_guest_ids=[g.guestId for g in affected_guests],
            infeasibility_reason=reason,
            constraint_notes=["OR-Tools CP-SAT proved infeasibility under current hard constraints."],
        )
    else:
        return OptimizerOutput(
            solver_status="TIMEOUT_OR_UNKNOWN",
            proposed_assignments=[],
            unassigned_guest_ids=[g.guestId for g in affected_guests],
            infeasibility_reason="OR-Tools solver timed out or terminated without a feasible solution.",
            constraint_notes=[f"CP-SAT raw status: {solver.StatusName(status)}"],
        )

    # Extract feasible/optimal solution
    proposed: list[ProposedAssignment] = []
    changes: list[AssignmentChange] = []
    active_cabs_after = set(unaffected_active_cabs)
    total_wait_minutes = 0
    total_affected_guests = 0

    for gi, (_, members) in enumerate(groups):
        chosen_cab_id = None
        for cab in opt_input.cabs:
            if solver.Value(x[(gi, cab.cabId)]) == 1:
                chosen_cab_id = cab.cabId
                break
        assert chosen_cab_id is not None
        active_cabs_after.add(chosen_cab_id)
        pickup_hhmm, wait_min = cab_pickup_info[chosen_cab_id]
        assert pickup_hhmm is not None and wait_min is not None

        for m in members:
            proposed.append(
                ProposedAssignment(
                    guestId=m.guestId,
                    cabId=chosen_cab_id,
                    pickupTime=pickup_hhmm,
                    seats=m.seatsRequired,
                )
            )
            prev = alloc_by_guest.get(m.guestId)
            from_cab = prev.cabId if prev else None
            from_pickup = prev.pickupTime if prev else None
            changes.append(
                AssignmentChange(
                    guestId=m.guestId,
                    guestName=m.name,
                    fromCabId=from_cab,
                    toCabId=chosen_cab_id,
                    fromPickupTime=from_pickup,
                    toPickupTime=pickup_hhmm,
                    changed=(from_cab != chosen_cab_id or from_pickup != pickup_hhmm),
                )
            )
            total_wait_minutes += wait_min
            total_affected_guests += 1

    # Compute real cost only if every active cab has a defined cost (Section 13)
    if all(cabs_by_id[cid].estimatedCost is not None for cid in active_cabs_after):
        est_cost: float | None = round(sum(float(cabs_by_id[cid].estimatedCost) for cid in active_cabs_after), 2)
    else:
        est_cost = None

    avg_wait = round(total_wait_minutes / total_affected_guests, 1) if total_affected_guests > 0 else 0.0

    return OptimizerOutput(
        solver_status=solver_status,
        proposed_assignments=proposed,
        unassigned_guest_ids=[],
        changed_assignments=changes,
        estimated_total_cost=est_cost,
        estimated_avg_waiting_minutes=avg_wait,
        objective_value=round(solver.ObjectiveValue() / 10.0, 2),
        constraint_notes=[
            f"Solved by Google OR-Tools CP-SAT ({solver_status}).",
            f"Preserved {len(groups)} atomic family/guardian-child groups.",
            f"Active fleet count after reallocation: {len(active_cabs_after)} cab(s).",
        ],
    )
