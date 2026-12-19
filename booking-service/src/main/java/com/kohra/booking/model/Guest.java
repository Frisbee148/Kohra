package com.kohra.booking.model;

public record Guest(
        String guestId,
        String name,
        String trainId,
        String groupId,
        boolean child,
        String guardianId,
        int seatsRequired
) {}
