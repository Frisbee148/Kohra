package com.kohra.booking.model;

import java.time.Instant;
import java.util.Map;

public record AuditEvent(
        String auditId,
        Instant timestamp,
        String eventType,
        String eventId,
        String proposalId,
        long stateVersion,
        String actor,
        String outcome,
        String message,
        Map<String, Object> details
) {}
