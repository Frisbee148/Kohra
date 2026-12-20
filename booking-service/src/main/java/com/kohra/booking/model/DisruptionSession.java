package com.kohra.booking.model;

import java.time.Instant;
import java.util.List;
import java.util.Map;

/**
 * Server-side progress of one disruption report, keyed by eventId. Lets multi-turn clarification
 * survive page reloads and lets the dashboard follow events that are processed asynchronously.
 */
public record DisruptionSession(
        String eventId,
        String status,
        String originalMessage,
        List<String> clarificationReplies,
        List<String> clarificationQuestions,
        Map<String, Object> extractedFacts,
        Map<String, Object> weights,
        String proposalId,
        String error,
        Instant createdAt,
        Instant updatedAt
) {}
