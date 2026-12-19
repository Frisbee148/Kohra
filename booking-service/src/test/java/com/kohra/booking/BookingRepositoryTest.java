package com.kohra.booking;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.*;
import com.kohra.booking.repository.LocalTransactionalBookingRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

class BookingRepositoryTest {

    private static final String HOST_TOKEN = "host-secret-token";
    private LocalTransactionalBookingRepository repo;

    @BeforeEach
    void setUp() {
        repo = new LocalTransactionalBookingRepository(HOST_TOKEN);
        repo.loadSampleData();
    }

    @Test
    void loadsSampleWeddingDataInOneOperation() {
        BookingStateSnapshot snapshot = repo.getStateSnapshot();

        assertTrue(snapshot.simulatedData());
        assertEquals(1L, snapshot.stateVersion());
        assertEquals(3, snapshot.trains().size());
        assertEquals(10, snapshot.guests().size());
        assertEquals(5, snapshot.cabs().size());
        assertEquals(10, snapshot.allocations().size());
        assertTrue(snapshot.hostBudget() > 0);

        // Verify zero capacity violations in sample data
        for (Cab cab : snapshot.cabs()) {
            int occupied = snapshot.cabOccupiedSeats().getOrDefault(cab.cabId(), 0);
            assertTrue(occupied <= cab.capacity(), "Cab " + cab.cabId() + " exceeded capacity");
        }

        // Verify guardian-child data exists
        long childrenCount = snapshot.guests().stream().filter(Guest::child).count();
        assertTrue(childrenCount >= 2, "Sample data should include guardian-child pairs");
    }

    @Test
    void concurrentTwoSeatRequestsForTwoRemainingSeatsAllowOnlyOneSuccess() throws Exception {
        // CAB-02 has capacity 4 and 2 occupied seats initially -> exactly 2 seats remaining
        BookingStateSnapshot before = repo.getStateSnapshot();
        Cab cab02 = before.cabs().stream().filter(c -> c.cabId().equals("CAB-02")).findFirst().orElseThrow();
        assertEquals(4, cab02.capacity());
        assertEquals(2, before.cabOccupiedSeats().get("CAB-02"));

        CyclicBarrier barrier = new CyclicBarrier(2);
        ExecutorService executor = Executors.newFixedThreadPool(2);
        AtomicInteger successes = new AtomicInteger();
        AtomicInteger capacityFailures = new AtomicInteger();

        Callable<Void> task1 = () -> {
            barrier.await(5, TimeUnit.SECONDS);
            try {
                repo.allocateSeats(new AllocateSeatsRequest("idem-race-1", "G-EXTRA-1", "CAB-02", "09:00", 2));
                successes.incrementAndGet();
            } catch (BookingException ex) {
                if ("CAPACITY_EXCEEDED".equals(ex.getErrorCode())) {
                    capacityFailures.incrementAndGet();
                } else {
                    throw ex;
                }
            }
            return null;
        };

        Callable<Void> task2 = () -> {
            barrier.await(5, TimeUnit.SECONDS);
            try {
                repo.allocateSeats(new AllocateSeatsRequest("idem-race-2", "G-EXTRA-2", "CAB-02", "09:00", 2));
                successes.incrementAndGet();
            } catch (BookingException ex) {
                if ("CAPACITY_EXCEEDED".equals(ex.getErrorCode())) {
                    capacityFailures.incrementAndGet();
                } else {
                    throw ex;
                }
            }
            return null;
        };

        Future<Void> f1 = executor.submit(task1);
        Future<Void> f2 = executor.submit(task2);
        f1.get(5, TimeUnit.SECONDS);
        f2.get(5, TimeUnit.SECONDS);
        executor.shutdown();

        assertEquals(1, successes.get(), "Exactly one two-seat request must succeed");
        assertEquals(1, capacityFailures.get(), "Exactly one two-seat request must fail with CAPACITY_EXCEEDED");

        BookingStateSnapshot after = repo.getStateSnapshot();
        assertEquals(4, after.cabOccupiedSeats().get("CAB-02"), "CAB-02 must never exceed capacity 4");
    }

    @Test
    void rejectsUnapprovedProposalCommitAndKeepsStateUnchanged() {
        Proposal proposal = createValidReallocationProposal("PROP-UNAPPROVED", 1L);
        repo.saveProposal(proposal);

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.commitApprovedProposal("PROP-UNAPPROVED", new CommitProposalRequest("commit-1", 1L, "coordinator")));
        assertEquals("APPROVAL_REQUIRED", ex.getErrorCode());
        assertEquals(1L, repo.getStateSnapshot().stateVersion());
    }

    @Test
    void hostRejectionLeavesBookingStateUnchangedAndBlocksCommit() {
        Proposal proposal = createValidReallocationProposal("PROP-REJECT", 1L);
        repo.saveProposal(proposal);

        Proposal rejected = repo.rejectProposal("PROP-REJECT", new HostDecisionRequest("Host Sharma", HOST_TOKEN, "Prefer waiting for family bus"));
        assertEquals(ProposalStatus.REJECTED, rejected.status());
        assertEquals(1L, repo.getStateSnapshot().stateVersion());

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.commitApprovedProposal("PROP-REJECT", new CommitProposalRequest("commit-rej", 1L, "Host Sharma")));
        assertEquals("APPROVAL_REQUIRED", ex.getErrorCode());
    }

    @Test
    void hostApprovalRejectsUnauthorizedActor() {
        Proposal proposal = createValidReallocationProposal("PROP-AUTH", 1L);
        repo.saveProposal(proposal);

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.approveProposal("PROP-AUTH", new HostDecisionRequest("AgentBot", "wrong-token", "auto")));
        assertEquals("UNAUTHORIZED_HOST", ex.getErrorCode());
        assertEquals(ProposalStatus.AWAITING_APPROVAL, repo.getProposal("PROP-AUTH").orElseThrow().status());
    }

    @Test
    void staleProposalRejectedWhenStateVersionAdvances() {
        Proposal proposal = createValidReallocationProposal("PROP-STALE", 1L);
        repo.saveProposal(proposal);
        repo.approveProposal("PROP-STALE", new HostDecisionRequest("Host Sharma", HOST_TOKEN, "Looks good"));

        // Advance state version via another concurrent booking mutation
        repo.allocateSeats(new AllocateSeatsRequest("idem-bump", "G-LATE", "CAB-05", "11:00", 1));
        assertEquals(2L, repo.getStateSnapshot().stateVersion());

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.commitApprovedProposal("PROP-STALE", new CommitProposalRequest("commit-stale", 1L, "Host Sharma")));
        assertEquals("STALE_PROPOSAL", ex.getErrorCode());
        assertEquals(ProposalStatus.STALE, repo.getProposal("PROP-STALE").orElseThrow().status());
    }

    @Test
    void approvedProposalCommitsAtomicallyAndIdempotently() {
        Proposal proposal = createValidReallocationProposal("PROP-OK", 1L);
        repo.saveProposal(proposal);
        repo.approveProposal("PROP-OK", new HostDecisionRequest("Host Sharma", HOST_TOKEN, "Approved"));

        CommitResult first = repo.commitApprovedProposal("PROP-OK", new CommitProposalRequest("commit-ok-1", 1L, "Host Sharma"));
        assertEquals(ProposalStatus.COMMITTED, first.status());
        assertEquals(2L, first.newStateVersion());
        assertFalse(first.idempotentReplay());

        // Verify allocations were updated to CAB-03 and CAB-04
        BookingStateSnapshot after = repo.getStateSnapshot();
        Map<String, String> guestToCab = new java.util.HashMap<>();
        for (Allocation a : after.allocations()) {
            guestToCab.put(a.guestId(), a.cabId());
        }
        assertEquals("CAB-03", guestToCab.get("G-01"));
        assertEquals("CAB-03", guestToCab.get("G-02"));
        assertEquals("CAB-03", guestToCab.get("G-03"));
        assertEquals("CAB-04", guestToCab.get("G-04"));
        assertEquals("CAB-04", guestToCab.get("G-05"));

        // Idempotent replay with same commit key does not bump version again
        CommitResult replay = repo.commitApprovedProposal("PROP-OK", new CommitProposalRequest("commit-ok-1", 1L, "Host Sharma"));
        assertTrue(replay.idempotentReplay());
        assertEquals(2L, replay.newStateVersion());
        assertEquals(2L, repo.getStateSnapshot().stateVersion());

        // Audit log contains proposal, approval, and commit records
        assertTrue(repo.listAuditEvents().stream().anyMatch(e -> "PROPOSAL_COMMITTED".equals(e.eventType())));
    }

    @Test
    void duplicateAndOutOfOrderDisruptionEventsHandledSafely() {
        Instant tNewer = Instant.parse("2026-12-19T06:30:00Z");
        Instant tOlder = Instant.parse("2026-12-19T06:00:00Z");

        EventIngestResult first = repo.ingestDisruptionEvent(new DisruptionEventRequest(
                "EVT-100", "TR-12002", 150, "11:00", "Bhopal Shatabdi delayed 2.5h due to fog", tNewer));
        assertFalse(first.duplicate());
        assertFalse(first.outOfOrder());
        assertEquals("ACCEPTED", first.status());

        // Duplicate event ID
        EventIngestResult dup = repo.ingestDisruptionEvent(new DisruptionEventRequest(
                "EVT-100", "TR-12002", 150, "11:00", "Bhopal Shatabdi delayed 2.5h due to fog", tNewer));
        assertTrue(dup.duplicate());
        assertEquals("DUPLICATE_IGNORED", dup.status());

        // Older out-of-order alert for same train
        EventIngestResult staleAlert = repo.ingestDisruptionEvent(new DisruptionEventRequest(
                "EVT-099", "TR-12002", 60, "09:30", "Earlier 1h delay notice", tOlder));
        assertTrue(staleAlert.outOfOrder());
        assertEquals("OUT_OF_ORDER_IGNORED", staleAlert.status());

        // Train state still reflects newer 150 min delay
        Train train = repo.getTrain("TR-12002").orElseThrow();
        assertEquals(150, train.delayMinutes());
        assertEquals("11:00", train.revisedArrival());
    }

    @Test
    void commitIndependentlyRejectsGuardianChildSeparation() {
        // Attempt to put child G-03 in CAB-04 while guardian G-01 is in CAB-03
        List<Proposal.ProposedAssignment> invalidSplit = List.of(
                new Proposal.ProposedAssignment("G-01", "CAB-03", "11:15", 1),
                new Proposal.ProposedAssignment("G-02", "CAB-03", "11:15", 1),
                new Proposal.ProposedAssignment("G-03", "CAB-04", "11:15", 1),
                new Proposal.ProposedAssignment("G-04", "CAB-04", "11:15", 1),
                new Proposal.ProposedAssignment("G-05", "CAB-04", "11:15", 1)
        );
        Proposal badProposal = new Proposal(
                "PROP-BAD-SPLIT", "EVT-BAD", 1L, ProposalStatus.AWAITING_APPROVAL,
                "TR-12002", 150, "11:00", "FEASIBLE", invalidSplit, List.of(),
                Map.of("valid", false), Map.of(), null, Instant.now(), Instant.now(), null
        );
        repo.saveProposal(badProposal);
        repo.approveProposal("PROP-BAD-SPLIT", new HostDecisionRequest("Host Sharma", HOST_TOKEN, "Override attempt"));

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.commitApprovedProposal("PROP-BAD-SPLIT", new CommitProposalRequest("commit-bad-split", 1L, "Host Sharma")));
        assertEquals("GUARDRAIL_VIOLATION", ex.getErrorCode());
        assertTrue(ex.getMessage().toLowerCase().contains("guardian"));
    }

    private Proposal createValidReallocationProposal(String proposalId, long sourceVersion) {
        List<Proposal.ProposedAssignment> assignments = new ArrayList<>();
        // Move GRP-SHARMA (G-01, G-02, G-03) -> CAB-03 (3 free seats)
        assignments.add(new Proposal.ProposedAssignment("G-01", "CAB-03", "11:15", 1));
        assignments.add(new Proposal.ProposedAssignment("G-02", "CAB-03", "11:15", 1));
        assignments.add(new Proposal.ProposedAssignment("G-03", "CAB-03", "11:15", 1));
        // Move GRP-MALHOTRA (G-04, G-05) -> CAB-04 (3 free seats)
        assignments.add(new Proposal.ProposedAssignment("G-04", "CAB-04", "11:15", 1));
        assignments.add(new Proposal.ProposedAssignment("G-05", "CAB-04", "11:15", 1));

        return new Proposal(
                proposalId,
                "EVT-TEST-" + proposalId,
                sourceVersion,
                ProposalStatus.AWAITING_APPROVAL,
                "TR-12002",
                150,
                "11:00",
                "OPTIMAL",
                assignments,
                List.of(),
                Map.of("valid", true),
                Map.of("summary", "Reassigned delayed Bhopal Shatabdi guests"),
                null,
                Instant.now(),
                Instant.now(),
                null
        );
    }
}
