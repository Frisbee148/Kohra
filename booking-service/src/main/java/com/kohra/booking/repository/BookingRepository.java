package com.kohra.booking.repository;

import com.kohra.booking.model.*;
import java.util.List;
import java.util.Optional;

public interface BookingRepository {
    BookingStateSnapshot loadSampleData();

    BookingStateSnapshot getStateSnapshot();

    Optional<Train> getTrain(String trainId);

    List<Guest> getGuestsByTrain(String trainId);

    List<Allocation> getAllocationsForGuests(List<String> guestIds);

    Allocation allocateSeats(AllocateSeatsRequest request);

    void releaseAllocation(String allocationId);

    EventIngestResult ingestDisruptionEvent(DisruptionEventRequest request);

    Proposal saveProposal(Proposal proposal);

    Optional<Proposal> getProposal(String proposalId);

    List<Proposal> listProposals();

    Proposal approveProposal(String proposalId, HostDecisionRequest decision);

    Proposal rejectProposal(String proposalId, HostDecisionRequest decision);

    CommitResult commitApprovedProposal(String proposalId, CommitProposalRequest request);

    /** Moves every pending proposal past its expiresAt to EXPIRED and returns how many changed. */
    int expireOverdueProposals();

    /** Expires one pending proposal now (Step Functions approval timeout). No-op once it is settled. */
    Proposal expireProposal(String proposalId);

    void saveTaskToken(String proposalId, String taskToken);

    Optional<String> getTaskToken(String proposalId);

    DisruptionSession saveDisruptionSession(DisruptionSession session);

    Optional<DisruptionSession> getDisruptionSession(String eventId);

    List<DisruptionSession> listDisruptionSessions();

    void recordAuditEvent(AuditEvent event);

    List<AuditEvent> listAuditEvents();
}
