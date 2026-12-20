package com.kohra.booking.model;

/**
 * @param revisedArrival set when this guest no longer travels on the train's timetable
 *                       (e.g. missed it and arrives separately); null means "arrives with the train"
 */
public record Guest(
        String guestId,
        String name,
        String trainId,
        String groupId,
        boolean child,
        String guardianId,
        int seatsRequired,
        String revisedArrival
) {
    public Guest(String guestId, String name, String trainId, String groupId,
                 boolean child, String guardianId, int seatsRequired) {
        this(guestId, name, trainId, groupId, child, guardianId, seatsRequired, null);
    }

    public Guest withRevisedArrival(String arrival) {
        return new Guest(guestId, name, trainId, groupId, child, guardianId, seatsRequired, arrival);
    }
}
