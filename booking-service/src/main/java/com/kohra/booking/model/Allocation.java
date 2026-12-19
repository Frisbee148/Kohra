package com.kohra.booking.model;

public record Allocation(
        String allocationId,
        String guestId,
        String cabId,
        String pickupTime,
        int seats,
        String status
) {}
