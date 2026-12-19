from kohra_agent.models import ObjectiveWeights, OptimizerInput
from kohra_agent.optimizer import solve_cab_allocation


def test_optimizer_finds_optimal_allocation_preserving_capacity_and_guardian_child(sample_snapshot):
    affected = [g for g in sample_snapshot.guests if g.trainId == "TR-12002"]
    result = solve_cab_allocation(
        OptimizerInput(
            affected_guests=affected,
            all_guests=sample_snapshot.guests,
            cabs=sample_snapshot.cabs,
            current_allocations=sample_snapshot.allocations,
            revised_arrival="11:00",
            host_budget=sample_snapshot.hostBudget,
        )
    )

    assert result.solver_status in ("OPTIMAL", "FEASIBLE")
    assert result.unassigned_guest_ids == []
    assert len(result.proposed_assignments) == len(affected)

    assigned = {a.guestId: a.cabId for a in result.proposed_assignments}
    # Child G-03 MUST share cab with guardian G-01
    assert assigned["G-03"] == assigned["G-01"]
    assert assigned["G-02"] == assigned["G-01"]
    # Morning cabs CAB-01 and CAB-02 are unavailable at 11:00
    for cab_id in assigned.values():
        assert cab_id not in ("CAB-01", "CAB-02")

    # Verify total seats per cab (unaffected + proposed) <= cab capacity
    unaffected_ids = {g.guestId for g in sample_snapshot.guests if g.trainId != "TR-12002"}
    cab_counts = {}
    for alloc in sample_snapshot.allocations:
        if alloc.guestId in unaffected_ids:
            cab_counts[alloc.cabId] = cab_counts.get(alloc.cabId, 0) + alloc.seats
    for pa in result.proposed_assignments:
        cab_counts[pa.cabId] = cab_counts.get(pa.cabId, 0) + pa.seats
    cabs_by_id = {c.cabId: c for c in sample_snapshot.cabs}
    for cid, seats in cab_counts.items():
        assert seats <= cabs_by_id[cid].capacity


def test_optimizer_returns_explicit_infeasible_when_no_cabs_available_in_window(sample_snapshot):
    affected = [g for g in sample_snapshot.guests if g.trainId == "TR-12002"]
    # Arrival at 22:00 when no cabs are available
    result = solve_cab_allocation(
        OptimizerInput(
            affected_guests=affected,
            all_guests=sample_snapshot.guests,
            cabs=sample_snapshot.cabs,
            current_allocations=sample_snapshot.allocations,
            revised_arrival="22:00",
            host_budget=sample_snapshot.hostBudget,
        )
    )

    assert result.solver_status == "INFEASIBLE"
    assert result.proposed_assignments == []
    assert set(result.unassigned_guest_ids) == {g.guestId for g in affected}
    assert result.infeasibility_reason is not None and len(result.infeasibility_reason) > 0


def test_optimizer_returns_explicit_infeasible_when_budget_too_low(sample_snapshot):
    affected = [g for g in sample_snapshot.guests if g.trainId == "TR-12002"]
    # Budget of 1000 is far below active cab costs
    result = solve_cab_allocation(
        OptimizerInput(
            affected_guests=affected,
            all_guests=sample_snapshot.guests,
            cabs=sample_snapshot.cabs,
            current_allocations=sample_snapshot.allocations,
            revised_arrival="11:00",
            host_budget=1000.0,
        )
    )

    assert result.solver_status == "INFEASIBLE"
    assert result.proposed_assignments == []
    assert "budget" in (result.infeasibility_reason or "").lower()


def test_optimizer_respects_configurable_objective_weights(sample_snapshot):
    affected = [g for g in sample_snapshot.guests if g.trainId == "TR-12002"]
    # When cost weight dominates, should avoid activating reserve CAB-05 (cost 3800) if already-active CAB-03 & CAB-04 fit
    cost_focused = solve_cab_allocation(
        OptimizerInput(
            affected_guests=affected,
            all_guests=sample_snapshot.guests,
            cabs=sample_snapshot.cabs,
            current_allocations=sample_snapshot.allocations,
            revised_arrival="11:00",
            host_budget=sample_snapshot.hostBudget,
            weights=ObjectiveWeights(alpha_cost=100.0, beta_waiting_time=1.0, gamma_reassignment=1.0, delta_inconvenience=1.0),
        )
    )

    assert cost_focused.solver_status == "OPTIMAL"
    used_cabs = {pa.cabId for pa in cost_focused.proposed_assignments}
    assert "CAB-05" not in used_cabs
