package com.kohra.booking.model;

import com.fasterxml.jackson.annotation.JsonIgnore;

import java.time.Instant;
import java.util.List;
import java.util.Map;

/**
 * @param expiresAt       assigned by the booking service on save; approval and commit are refused after it
 * @param disruptionScope TRAIN (everyone on the train) or GUESTS (only the guests in the assignments)
 */
public record Proposal(
        String proposalId,
        String eventId,
        long sourceStateVersion,
        ProposalStatus status,
        String trainId,
        int delayMinutes,
        String revisedArrival,
        String solverStatus,
        List<ProposedAssignment> proposedAssignments,
        List<String> unassignedGuestIds,
        Map<String, Object> validationResult,
        Map<String, Object> impactAnalysis,
        String approvedBy,
        Instant createdAt,
        Instant updatedAt,
        String failureReason,
        Instant expiresAt,
        String disruptionScope
) {
    public static final String SCOPE_TRAIN = "TRAIN";
    public static final String SCOPE_GUESTS = "GUESTS";

    public record ProposedAssignment(
            String guestId,
            String cabId,
            String pickupTime,
            int seats
    ) {}

    public Proposal(String proposalId, String eventId, long sourceStateVersion, ProposalStatus status,
                    String trainId, int delayMinutes, String revisedArrival, String solverStatus,
                    List<ProposedAssignment> proposedAssignments, List<String> unassignedGuestIds,
                    Map<String, Object> validationResult, Map<String, Object> impactAnalysis,
                    String approvedBy, Instant createdAt, Instant updatedAt, String failureReason) {
        this(proposalId, eventId, sourceStateVersion, status, trainId, delayMinutes, revisedArrival, solverStatus,
                proposedAssignments, unassignedGuestIds, validationResult, impactAnalysis, approvedBy,
                createdAt, updatedAt, failureReason, null, SCOPE_TRAIN);
    }

    @JsonIgnore
    public boolean isGuestScoped() {
        return SCOPE_GUESTS.equals(disruptionScope);
    }

    /** True while the proposal could still lead to a booking change. */
    @JsonIgnore
    public boolean isPending() {
        return status == ProposalStatus.PROPOSED
                || status == ProposalStatus.AWAITING_APPROVAL
                || status == ProposalStatus.APPROVED;
    }

    public Proposal withStatus(ProposalStatus newStatus, String actor, String reason, Instant now) {
        return new Proposal(
                proposalId,
                eventId,
                sourceStateVersion,
                newStatus,
                trainId,
                delayMinutes,
                revisedArrival,
                solverStatus,
                proposedAssignments,
                unassignedGuestIds,
                validationResult,
                impactAnalysis,
                actor != null ? actor : approvedBy,
                createdAt,
                now,
                reason != null ? reason : failureReason,
                expiresAt,
                disruptionScope
        );
    }
}
