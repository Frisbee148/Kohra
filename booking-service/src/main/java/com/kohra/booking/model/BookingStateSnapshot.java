package com.kohra.booking.model;

import java.util.List;
import java.util.Map;

public record BookingStateSnapshot(
        String weddingName,
        boolean simulatedData,
        long stateVersion,
        double hostBudget,
        List<Train> trains,
        List<Guest> guests,
        List<Cab> cabs,
        List<Allocation> allocations,
        Map<String, Integer> cabOccupiedSeats,
        List<Proposal> proposals
) {}
