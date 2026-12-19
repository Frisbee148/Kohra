package com.kohra.booking.model;

public record AllocateSeatsRequest(
        String idempotencyKey,
        String guestId,
        String cabId,
        String pickupTime,
        int seats
) {}
