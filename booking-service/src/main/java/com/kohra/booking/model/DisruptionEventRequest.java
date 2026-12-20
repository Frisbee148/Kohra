package com.kohra.booking.model;

import java.time.Instant;
import java.util.List;

/**
 * @param affectedGuestIds when non-empty the event only concerns these guests, and the train's own
 *                         schedule is left untouched; null or empty means the whole train is affected
 */
public record DisruptionEventRequest(
        String eventId,
        String trainId,
        int delayMinutes,
        String revisedArrival,
        String rawMessage,
        Instant eventTimestamp,
        List<String> affectedGuestIds
) {
    public DisruptionEventRequest(String eventId, String trainId, int delayMinutes, String revisedArrival,
                                  String rawMessage, Instant eventTimestamp) {
        this(eventId, trainId, delayMinutes, revisedArrival, rawMessage, eventTimestamp, List.of());
    }

    public boolean guestScoped() {
        return affectedGuestIds != null && !affectedGuestIds.isEmpty();
    }
}
