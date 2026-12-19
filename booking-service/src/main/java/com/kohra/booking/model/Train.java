package com.kohra.booking.model;

import java.time.Instant;

public record Train(
        String trainId,
        String name,
        String station,
        String scheduledArrival,
        String revisedArrival,
        int delayMinutes,
        String status,
        Instant lastUpdatedAt
) {
    public Train withDelay(int newDelayMinutes, String newRevisedArrival, Instant updatedAt) {
        String newStatus = newDelayMinutes > 0 ? "DELAYED" : "ON_TIME";
        return new Train(trainId, name, station, scheduledArrival, newRevisedArrival, newDelayMinutes, newStatus, updatedAt);
    }
}
