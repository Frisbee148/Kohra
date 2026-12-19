package com.kohra.booking.model;

public record CommitResult(
        String proposalId,
        String commitIdempotencyKey,
        ProposalStatus status,
        long newStateVersion,
        boolean idempotentReplay,
        String message
) {}
