package com.kohra.booking.repository;

import com.kohra.booking.model.*;

import java.time.Instant;
import java.util.List;
import java.util.Map;

/**
 * Full contents of the in-memory engine. DynamoDbBookingRepository hydrates an engine from this,
 * runs one operation, and persists only what changed, so both backends share one set of rules.
 */
record RepositoryState(
        long stateVersion,
        double hostBudget,
        Map<String, Train> trains,
        Map<String, Guest> guests,
        Map<String, Cab> cabs,
        Map<String, Allocation> allocations,
        Map<String, Proposal> proposals,
        Map<String, DisruptionSession> sessions,
        Map<String, String> taskTokens,
        Map<String, Allocation> allocationIdempotency,
        Map<String, EventIngestResult> processedEvents,
        Map<String, CommitResult> processedCommits,
        Map<String, Instant> latestEventTimestamps,
        List<AuditEvent> auditEvents
) {}
