package com.kohra.booking.model;

public record Cab(
        String cabId,
        String label,
        String vendor,
        int capacity,
        String availableFrom,
        String availableUntil,
        double estimatedCost,
        String pickupLocation,
        int pickupInconvenienceScore,
        boolean simulated
) {}
