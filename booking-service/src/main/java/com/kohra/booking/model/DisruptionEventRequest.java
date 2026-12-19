package com.kohra.booking.model;

import java.time.Instant;

public record DisruptionEventRequest(
        String eventId,
        String trainId,
        int delayMinutes,
        String revisedArrival,
        String rawMessage,
        Instant eventTimestamp
) {}
