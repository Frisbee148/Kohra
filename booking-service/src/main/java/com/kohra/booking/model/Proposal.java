package com.kohra.booking.model;

import java.time.Instant;
import java.util.List;
import java.util.Map;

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
        String failureReason
) {
    public record ProposedAssignment(
            String guestId,
            String cabId,
            String pickupTime,
            int seats
    ) {}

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
                reason != null ? reason : failureReason
        );
    }
}
