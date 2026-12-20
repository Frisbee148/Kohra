from __future__ import annotations

from collections import defaultdict

from kohra_agent.models import (
    BookingStateSnapshot,
    ProposedAssignment,
    ValidationCheck,
    ValidationResult,
)
from kohra_agent.time_utils import is_within_window


def validate_proposal_deterministically(
    snapshot: BookingStateSnapshot,
    affected_guest_ids: list[str],
    proposed_assignments: list[ProposedAssignment],
    source_state_version: int,
) -> ValidationResult:
    """
    Independent deterministic hard-constraint validator (PRD Section 4.1 & FR-06).
    Never trusts the LLM or optimizer blindly; checks every hard rule against current state.
    """
    checks: list[ValidationCheck] = []
    reasons: list[str] = []

    cabs_by_id = {c.cabId: c for c in snapshot.cabs}
    guests_by_id = {g.guestId: g for g in snapshot.guests}
    proposed_by_guest = {pa.guestId: pa for pa in proposed_assignments}

    # Combine unaffected allocations with proposed assignments
    final_guest_cab: dict[str, str] = {}
    final_guest_pickup: dict[str, str] = {}
    cab_seat_totals: dict[str, int] = defaultdict(int)
    active_cabs: set[str] = set()

    for alloc in snapshot.allocations:
        if alloc.guestId not in proposed_by_guest:
            final_guest_cab[alloc.guestId] = alloc.cabId
            final_guest_pickup[alloc.guestId] = alloc.pickupTime
            cab_seat_totals[alloc.cabId] += alloc.seats
            active_cabs.add(alloc.cabId)

    unknown_cabs: list[str] = []
    for pa in proposed_assignments:
        if pa.cabId not in cabs_by_id:
            unknown_cabs.append(pa.cabId)
            continue
        final_guest_cab[pa.guestId] = pa.cabId
        final_guest_pickup[pa.guestId] = pa.pickupTime
        cab_seat_totals[pa.cabId] += pa.seats
        active_cabs.add(pa.cabId)

    # Rule 1: Every affected guest must be assigned
    missing_guests = [gid for gid in affected_guest_ids if gid not in proposed_by_guest]
    if missing_guests:
        detail = f"Unassigned affected guest(s): {', '.join(missing_guests)}"
        checks.append(ValidationCheck(rule="ALL_AFFECTED_ASSIGNED", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="ALL_AFFECTED_ASSIGNED",
                passed=True,
                detail=f"All {len(affected_guest_ids)} affected guest(s) assigned.",
            )
        )

    # Rule 2: Cab capacity must never be exceeded
    cap_violations: list[str] = []
    if unknown_cabs:
        cap_violations.append(f"Unknown cab IDs: {', '.join(sorted(set(unknown_cabs)))}")
    for cab_id, total_seats in cab_seat_totals.items():
        cab = cabs_by_id.get(cab_id)
        if cab and total_seats > cab.capacity:
            cap_violations.append(f"{cab_id} assigned {total_seats} seats > capacity {cab.capacity}")
    if cap_violations:
        detail = "Cab capacity violation: " + "; ".join(cap_violations)
        checks.append(ValidationCheck(rule="CAB_CAPACITY", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="CAB_CAPACITY",
                passed=True,
                detail="Zero cab capacity violations across all active vehicles.",
            )
        )

    # Rule 3: Guardian-child pairs must never be separated
    guardian_violations: list[str] = []
    for guest in snapshot.guests:
        if guest.child and guest.guardianId:
            child_cab = final_guest_cab.get(guest.guestId)
            guardian_cab = final_guest_cab.get(guest.guardianId)
            # Both unassigned (e.g. released together by hand) is not a separation
            if child_cab != guardian_cab:
                guardian = guests_by_id.get(guest.guardianId)
                g_name = guardian.name if guardian else guest.guardianId
                guardian_violations.append(
                    f"Child {guest.name} ({child_cab}) separated from guardian {g_name} ({guardian_cab})"
                )
    if guardian_violations:
        detail = "Guardian-child grouping violation: " + "; ".join(guardian_violations)
        checks.append(ValidationCheck(rule="GUARDIAN_CHILD_GROUPING", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="GUARDIAN_CHILD_GROUPING",
                passed=True,
                detail="All guardian-child pairs share the same cab.",
            )
        )

    # Rule 4: Cab availability window
    window_violations: list[str] = []
    for pa in proposed_assignments:
        cab = cabs_by_id.get(pa.cabId)
        if cab and not is_within_window(pa.pickupTime, cab.availableFrom, cab.availableUntil):
            window_violations.append(
                f"{cab.cabId} is not available at {pa.pickupTime} (window {cab.availableFrom}-{cab.availableUntil})"
            )
    if window_violations:
        detail = "Cab availability violation: " + "; ".join(sorted(set(window_violations)))
        checks.append(ValidationCheck(rule="CAB_AVAILABILITY", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="CAB_AVAILABILITY",
                passed=True,
                detail="All proposed pickups fall within cab availability windows.",
            )
        )

    # Rule 5: Host budget
    known_cost_total = sum(
        float(cabs_by_id[cid].estimatedCost)
        for cid in active_cabs
        if cid in cabs_by_id and cabs_by_id[cid].estimatedCost is not None
    )
    if known_cost_total > snapshot.hostBudget:
        detail = f"Host budget exceeded: estimated active fleet cost {known_cost_total:.0f} > budget {snapshot.hostBudget:.0f}"
        checks.append(ValidationCheck(rule="HOST_BUDGET", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="HOST_BUDGET",
                passed=True,
                detail=f"Estimated active fleet cost {known_cost_total:.0f} is within budget {snapshot.hostBudget:.0f}.",
            )
        )

    # Rule 6: Proposal state version freshness
    if source_state_version != snapshot.stateVersion:
        detail = f"State version mismatch: proposal based on v{source_state_version}, current state is v{snapshot.stateVersion}"
        checks.append(ValidationCheck(rule="STATE_VERSION_FRESH", passed=False, detail=detail))
        reasons.append(detail)
    else:
        checks.append(
            ValidationCheck(
                rule="STATE_VERSION_FRESH",
                passed=True,
                detail=f"Proposal bound to current booking state v{snapshot.stateVersion}.",
            )
        )

    return ValidationResult(valid=len(reasons) == 0, checks=checks, reasons=reasons)
