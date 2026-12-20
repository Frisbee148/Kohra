package com.kohra.booking;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.*;
import com.kohra.booking.repository.BookingRepository;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;

/** Every booking rule, run unchanged against each storage backend. */
abstract class BookingRepositoryContract {

    protected static final String HOST_TOKEN = "host-secret-token";
    protected static final Duration TTL = Duration.ofMinutes(30);
    private static final HostDecisionRequest HOST = new HostDecisionRequest("Host Sharma", HOST_TOKEN, "ok");

    protected final MutableClock clock = new MutableClock();
    protected BookingRepository repo;

    abstract BookingRepository createRepository();

    @BeforeEach
    void setUp() {
        repo = createRepository();
        repo.loadSampleData();
    }

    protected static final class MutableClock extends Clock {
        private Instant now = Instant.parse("2026-12-19T06:00:00Z");

        void advance(Duration by) {
            now = now.plus(by);
        }

        @Override
        public Instant instant() {
            return now;
        }

        @Override
        public ZoneId getZone() {
            return ZoneOffset.UTC;
        }

        @Override
        public Clock withZone(ZoneId zone) {
            return this;
        }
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

    @Test
    void expiredProposalCannotBeApproved() {
        Proposal saved = repo.saveProposal(createValidReallocationProposal("PROP-OLD", 1L));
        assertEquals(clock.instant().plus(TTL), saved.expiresAt());

        clock.advance(TTL);

        BookingException ex = assertThrows(BookingException.class, () -> repo.approveProposal("PROP-OLD", HOST));
        assertEquals("PROPOSAL_EXPIRED", ex.getErrorCode());
        assertEquals(ProposalStatus.EXPIRED, repo.getProposal("PROP-OLD").orElseThrow().status());
    }

    @Test
    void proposalApprovedInTimeStillCannotBeCommittedAfterExpiry() {
        repo.saveProposal(createValidReallocationProposal("PROP-LATE", 1L));
        repo.approveProposal("PROP-LATE", HOST);
        clock.advance(TTL.plusSeconds(1));

        BookingException ex = assertThrows(BookingException.class, () ->
                repo.commitApprovedProposal("PROP-LATE", new CommitProposalRequest("commit-late", 1L, "Host")));
        assertEquals("PROPOSAL_EXPIRED", ex.getErrorCode());
        assertEquals(1L, repo.getStateSnapshot().stateVersion());
    }

    @Test
    void sweepExpiresOverdueProposalsOnceAndAuditsIt() {
        repo.saveProposal(createValidReallocationProposal("PROP-SWEEP", 1L));
        assertEquals(0, repo.expireOverdueProposals());

        clock.advance(TTL);

        assertEquals(1, repo.expireOverdueProposals());
        assertEquals(0, repo.expireOverdueProposals());
        assertEquals(1, auditCount("PROPOSAL_EXPIRED"));
    }

    @Test
    void callerCannotChooseItsOwnExpiry() {
        Proposal p = createValidReallocationProposal("PROP-FOREVER", 1L);
        Proposal forged = new Proposal(p.proposalId(), p.eventId(), p.sourceStateVersion(), p.status(), p.trainId(),
                p.delayMinutes(), p.revisedArrival(), p.solverStatus(), p.proposedAssignments(), p.unassignedGuestIds(),
                p.validationResult(), p.impactAnalysis(), null, p.createdAt(), p.updatedAt(), null,
                Instant.parse("2099-01-01T00:00:00Z"), Proposal.SCOPE_TRAIN);
        assertEquals(clock.instant().plus(TTL), repo.saveProposal(forged).expiresAt());
    }

    @Test
    void workflowTimeoutDoesNotOverrideAnApproval() {
        repo.saveProposal(createValidReallocationProposal("PROP-RACE", 1L));
        repo.approveProposal("PROP-RACE", HOST);
        assertEquals(ProposalStatus.APPROVED, repo.expireProposal("PROP-RACE").status());
    }

    @Test
    void retriedApproveAndCommitChangeNothingTheSecondTime() {
        repo.saveProposal(createValidReallocationProposal("PROP-RETRY", 1L));
        repo.approveProposal("PROP-RETRY", HOST);
        assertEquals(ProposalStatus.APPROVED, repo.approveProposal("PROP-RETRY", HOST).status());
        CommitProposalRequest commit = new CommitProposalRequest("commit-retry", 1L, "Host");
        repo.commitApprovedProposal("PROP-RETRY", commit);

        assertEquals(ProposalStatus.COMMITTED, repo.approveProposal("PROP-RETRY", HOST).status());
        assertTrue(repo.commitApprovedProposal("PROP-RETRY", commit).idempotentReplay());
        assertEquals(2L, repo.getStateSnapshot().stateVersion());
        assertEquals(1, auditCount("PROPOSAL_COMMITTED"));
    }

    @Test
    void retriedApprovalStillRequiresTheHostToken() {
        repo.saveProposal(createValidReallocationProposal("PROP-RETRY-AUTH", 1L));
        repo.approveProposal("PROP-RETRY-AUTH", HOST);
        BookingException ex = assertThrows(BookingException.class, () ->
                repo.approveProposal("PROP-RETRY-AUTH", new HostDecisionRequest("Bot", "guess", null)));
        assertEquals("UNAUTHORIZED_HOST", ex.getErrorCode());
    }

    @Test
    void existingProposalCannotBeOverwritten() {
        repo.saveProposal(createValidReallocationProposal("PROP-ONCE", 1L));
        repo.approveProposal("PROP-ONCE", HOST);
        BookingException ex = assertThrows(BookingException.class, () ->
                repo.saveProposal(createValidReallocationProposal("PROP-ONCE", 1L)));
        assertEquals("PROPOSAL_ALREADY_EXISTS", ex.getErrorCode());
    }

    @Test
    void guestScopedEventLeavesTrainScheduleAndOtherGuestsAlone() {
        repo.ingestDisruptionEvent(new DisruptionEventRequest("EVT-G1", "TR-12002", 270, "13:00", "missed train",
                clock.instant(), List.of("G-01", "G-02", "G-03")));

        assertEquals(0, repo.getTrain("TR-12002").orElseThrow().delayMinutes());
        Map<String, String> arrivals = new java.util.HashMap<>();
        repo.getGuestsByTrain("TR-12002").forEach(g -> arrivals.put(g.guestId(), g.revisedArrival()));
        assertEquals("13:00", arrivals.get("G-01"));
        assertNull(arrivals.get("G-04"));
    }

    @Test
    void guestScopedEventRejectsGuestsFromAnotherTrain() {
        BookingException ex = assertThrows(BookingException.class, () -> repo.ingestDisruptionEvent(
                new DisruptionEventRequest("EVT-G2", "TR-12002", 60, "09:30", "x", clock.instant(), List.of("G-09"))));
        assertEquals("GUEST_NOT_ON_TRAIN", ex.getErrorCode());
    }

    @Test
    void newerAlertForTheSameGuestsSupersedesPendingProposal() {
        repo.saveProposal(createValidReallocationProposal("PROP-11H", 1L));
        repo.ingestDisruptionEvent(new DisruptionEventRequest("EVT-OTHER", "TR-12302", 30, "10:30", "x", clock.instant()));
        assertEquals(ProposalStatus.AWAITING_APPROVAL, repo.getProposal("PROP-11H").orElseThrow().status());

        repo.ingestDisruptionEvent(new DisruptionEventRequest("EVT-NEWER", "TR-12002", 270, "13:00", "x", clock.instant()));
        assertEquals(ProposalStatus.STALE, repo.getProposal("PROP-11H").orElseThrow().status());
    }

    @Test
    void manualAllocationRespectsExistingCabGuardianAndReleaseFlow() {
        assertErrorCode("GUEST_ALREADY_ALLOCATED", "G-04", "CAB-03");

        String childAllocation = repo.getAllocationsForGuests(List.of("G-03")).getFirst().allocationId();
        repo.releaseAllocation(childAllocation);
        assertErrorCode("GUARDIAN_CHILD_SEPARATION", "G-03", "CAB-02");

        Allocation back = repo.allocateSeats(new AllocateSeatsRequest("back", "G-03", "CAB-01", "08:45", 1));
        assertEquals(back, repo.allocateSeats(new AllocateSeatsRequest("back", "G-03", "CAB-01", "08:45", 1)));
        assertEquals(3L, repo.getStateSnapshot().stateVersion());
    }

    private void assertErrorCode(String code, String guestId, String cabId) {
        BookingException ex = assertThrows(BookingException.class, () ->
                repo.allocateSeats(new AllocateSeatsRequest(null, guestId, cabId, "09:45", 1)));
        assertEquals(code, ex.getErrorCode());
    }

    @Test
    void disruptionSessionKeepsCreationTimeAcrossUpdates() {
        Instant created = clock.instant();
        repo.saveDisruptionSession(session("NEEDS_CLARIFICATION", List.of()));
        clock.advance(Duration.ofMinutes(2));
        repo.saveDisruptionSession(session("PROCESSING", List.of("90 minutes")));

        DisruptionSession stored = repo.getDisruptionSession("EVT-S").orElseThrow();
        assertEquals(created, stored.createdAt());
        assertEquals(clock.instant(), stored.updatedAt());
        assertEquals(List.of("90 minutes"), stored.clarificationReplies());
        assertEquals(1, repo.listDisruptionSessions().size());
    }

    @Test
    void taskTokenIsStoredPerProposal() {
        repo.saveProposal(createValidReallocationProposal("PROP-TOKEN", 1L));
        assertTrue(repo.getTaskToken("PROP-TOKEN").isEmpty());
        repo.saveTaskToken("PROP-TOKEN", "token-abc");
        assertEquals("token-abc", repo.getTaskToken("PROP-TOKEN").orElseThrow());
        assertThrows(BookingException.class, () -> repo.saveTaskToken("PROP-MISSING", "t"));
    }

    private long auditCount(String eventType) {
        return repo.listAuditEvents().stream().filter(e -> eventType.equals(e.eventType())).count();
    }

    private static DisruptionSession session(String status, List<String> replies) {
        return new DisruptionSession("EVT-S", status, "Howrah Rajdhani is late", replies, List.of("How late?"),
                Map.of("train_id", "TR-12302"), null, null, null, null, null);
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
