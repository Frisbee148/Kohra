package com.kohra.booking.model;

public record CommitProposalRequest(
        String commitIdempotencyKey,
        long expectedVersion,
        String actor
) {}
