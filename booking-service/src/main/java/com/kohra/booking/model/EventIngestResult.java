package com.kohra.booking.model;

public record EventIngestResult(
        String eventId,
        String status,
        boolean duplicate,
        boolean outOfOrder,
        long stateVersion,
        String message
) {}
