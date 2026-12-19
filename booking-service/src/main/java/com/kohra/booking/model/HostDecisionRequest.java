package com.kohra.booking.model;

public record HostDecisionRequest(
        String hostActor,
        String authToken,
        String reason
) {}
