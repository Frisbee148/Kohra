package com.kohra.booking.repository;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.logging.StructuredLog;
import com.kohra.booking.model.*;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalTime;
import java.util.*;
import java.util.concurrent.locks.ReentrantLock;

/**
 * In-memory booking engine holding every booking rule. Used directly for local development, and as the
 * per-operation rule engine inside {@link DynamoDbBookingRepository}.
 */
public class LocalTransactionalBookingRepository implements BookingRepository {

    public static final String DEFAULT_HOST_TOKEN = "kohra-host-approve";
    public static final Duration DEFAULT_PROPOSAL_TTL = Duration.ofMinutes(30);
    private static final String WEDDING_NAME = "Sharma-Verma Winter Wedding (Simulated - New Delhi)";
    private static final double DEFAULT_HOST_BUDGET = 25000.0;

    private final ReentrantLock txLock = new ReentrantLock(true);
    private final String requiredHostToken;
    private final Clock clock;
    private final Duration proposalTtl;
    private boolean logAudits = true;

    private long stateVersion = 0L;
    private double hostBudget = DEFAULT_HOST_BUDGET;

    private final Map<String, Train> trains = new LinkedHashMap<>();
    private final Map<String, Guest> guests = new LinkedHashMap<>();
    private final Map<String, Cab> cabs = new LinkedHashMap<>();
    private final Map<String, Allocation> allocations = new LinkedHashMap<>();
    private final Map<String, Proposal> proposals = new LinkedHashMap<>();
    private final Map<String, DisruptionSession> sessions = new LinkedHashMap<>();
    private final Map<String, String> taskTokens = new HashMap<>();
    private final List<AuditEvent> auditEvents = new ArrayList<>();

    private final Map<String, Allocation> allocationIdempotency = new HashMap<>();
    private final Map<String, EventIngestResult> processedEvents = new HashMap<>();
    private final Map<String, CommitResult> processedCommits = new HashMap<>();
    /** Keyed by trainId for train-wide events and by "GUEST:" + guestId for guest-scoped ones. */
    private final Map<String, Instant> latestEventTimestamps = new HashMap<>();

    public LocalTransactionalBookingRepository() {
        this(System.getenv().getOrDefault("KOHRA_HOST_TOKEN", DEFAULT_HOST_TOKEN));
    }

    public LocalTransactionalBookingRepository(String requiredHostToken) {
        this(requiredHostToken, Clock.systemUTC(), proposalTtlFromEnv());
    }

    public LocalTransactionalBookingRepository(String requiredHostToken, Clock clock, Duration proposalTtl) {
        this.requiredHostToken = requiredHostToken;
        this.clock = clock;
        this.proposalTtl = proposalTtl;
    }

    static Duration proposalTtlFromEnv() {
        String seconds = System.getenv("PROPOSAL_TTL_SECONDS");
        return seconds == null || seconds.isBlank()
                ? DEFAULT_PROPOSAL_TTL : Duration.ofSeconds(Long.parseLong(seconds.trim()));
    }

    /** For engines whose outcome is only final once an outer store has accepted it. */
    void disableAuditLogging() {
        logAudits = false;
    }

    void importState(RepositoryState state) {
        txLock.lock();
        try {
            clearUnsafe();
            stateVersion = state.stateVersion();
            hostBudget = state.hostBudget();
            trains.putAll(state.trains());
            guests.putAll(state.guests());
            cabs.putAll(state.cabs());
            allocations.putAll(state.allocations());
            proposals.putAll(state.proposals());
            sessions.putAll(state.sessions());
            taskTokens.putAll(state.taskTokens());
            allocationIdempotency.putAll(state.allocationIdempotency());
            processedEvents.putAll(state.processedEvents());
            processedCommits.putAll(state.processedCommits());
            latestEventTimestamps.putAll(state.latestEventTimestamps());
            auditEvents.addAll(state.auditEvents());
        } finally {
            txLock.unlock();
        }
    }

    RepositoryState exportState() {
        txLock.lock();
        try {
            return new RepositoryState(stateVersion, hostBudget,
                    new LinkedHashMap<>(trains), new LinkedHashMap<>(guests), new LinkedHashMap<>(cabs),
                    new LinkedHashMap<>(allocations), new LinkedHashMap<>(proposals), new LinkedHashMap<>(sessions),
                    new HashMap<>(taskTokens), new HashMap<>(allocationIdempotency), new HashMap<>(processedEvents),
                    new HashMap<>(processedCommits), new HashMap<>(latestEventTimestamps), new ArrayList<>(auditEvents));
        } finally {
            txLock.unlock();
        }
    }

    private void clearUnsafe() {
        trains.clear();
        guests.clear();
        cabs.clear();
        allocations.clear();
        proposals.clear();
        sessions.clear();
        taskTokens.clear();
        auditEvents.clear();
        allocationIdempotency.clear();
        processedEvents.clear();
        processedCommits.clear();
        latestEventTimestamps.clear();
    }

    @Override
    public BookingStateSnapshot loadSampleData() {
        txLock.lock();
        try {
            clearUnsafe();

            Instant now = clock.instant();
            hostBudget = DEFAULT_HOST_BUDGET;
            stateVersion = 1L;

            // Simulated winter trains arriving at New Delhi Railway Station (NDLS)
            putTrain(new Train("TR-12002", "Bhopal Shatabdi Express", "NDLS", "08:30", "08:30", 0, "ON_TIME", now));
            putTrain(new Train("TR-12302", "Howrah Rajdhani Express", "NDLS", "10:00", "10:00", 0, "ON_TIME", now));
            putTrain(new Train("TR-12952", "Mumbai Rajdhani Express", "NDLS", "11:30", "11:30", 0, "ON_TIME", now));

            // Simulated wedding guests (including guardian-child families)
            putGuest(new Guest("G-01", "Rajesh Sharma", "TR-12002", "GRP-SHARMA", false, null, 1));
            putGuest(new Guest("G-02", "Meera Sharma", "TR-12002", "GRP-SHARMA", false, null, 1));
            putGuest(new Guest("G-03", "Aarav Sharma", "TR-12002", "GRP-SHARMA", true, "G-01", 1));
            putGuest(new Guest("G-04", "Vikram Malhotra", "TR-12002", "GRP-MALHOTRA", false, null, 1));
            putGuest(new Guest("G-05", "Sunita Malhotra", "TR-12002", "GRP-MALHOTRA", false, null, 1));

            putGuest(new Guest("G-06", "Ananya Sen", "TR-12302", "GRP-SEN", false, null, 1));
            putGuest(new Guest("G-07", "Kabir Sen", "TR-12302", "GRP-SEN", true, "G-06", 1));
            putGuest(new Guest("G-08", "Devendra Bose", "TR-12302", "GRP-BOSE", false, null, 1));

            putGuest(new Guest("G-09", "Priya Nair", "TR-12952", "GRP-NAIR", false, null, 1));
            putGuest(new Guest("G-10", "Rohan Nair", "TR-12952", "GRP-NAIR", false, null, 1));

            // Simulated cabs with shift availability windows, capacities, and pickup costs
            putCab(new Cab("CAB-01", "Innova Crysta (Morning)", "Simulated Delhi Cabs", 6, "08:00", "10:00", 2800.0, "NDLS Gate 1", 1, true));
            putCab(new Cab("CAB-02", "Swift Dzire (Morning)", "Simulated Delhi Cabs", 4, "08:00", "10:30", 1800.0, "NDLS Gate 1", 1, true));
            putCab(new Cab("CAB-03", "Innova Hycross (Midday)", "Simulated Capital Fleet", 6, "09:30", "13:30", 3000.0, "NDLS Gate 2", 2, true));
            putCab(new Cab("CAB-04", "Ertiga XL6 (Late Morning)", "Simulated Capital Fleet", 5, "10:30", "14:30", 2400.0, "NDLS Gate 2", 2, true));
            putCab(new Cab("CAB-05", "Tempo Mini-Van (Reserve)", "Simulated Winter Reserve", 6, "09:00", "16:00", 3800.0, "NDLS Ajmeri Gate", 4, true));

            // Initial valid allocations
            putAllocation(new Allocation("ALLOC-01", "G-01", "CAB-01", "08:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-02", "G-02", "CAB-01", "08:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-03", "G-03", "CAB-01", "08:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-04", "G-04", "CAB-02", "08:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-05", "G-05", "CAB-02", "08:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-06", "G-06", "CAB-03", "10:15", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-07", "G-07", "CAB-03", "10:15", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-08", "G-08", "CAB-03", "10:15", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-09", "G-09", "CAB-04", "11:45", 1, "CONFIRMED"));
            putAllocation(new Allocation("ALLOC-10", "G-10", "CAB-04", "11:45", 1, "CONFIRMED"));

            appendAudit("SAMPLE_DATA_LOADED", null, null, "SYSTEM", "SUCCESS",
                    "Loaded simulated wedding dataset: 3 trains, 10 guests, 5 cabs, 10 allocations",
                    Map.of("trains", 3, "guests", 10, "cabs", 5, "allocations", 10, "simulated", true));

            return buildSnapshotUnsafe();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public BookingStateSnapshot getStateSnapshot() {
        txLock.lock();
        try {
            expireOverdueUnsafe();
            return buildSnapshotUnsafe();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Optional<Train> getTrain(String trainId) {
        txLock.lock();
        try {
            return Optional.ofNullable(trains.get(trainId));
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public List<Guest> getGuestsByTrain(String trainId) {
        txLock.lock();
        try {
            return guests.values().stream()
                    .filter(g -> g.trainId().equals(trainId))
                    .toList();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public List<Allocation> getAllocationsForGuests(List<String> guestIds) {
        txLock.lock();
        try {
            Set<String> ids = new HashSet<>(guestIds);
            return allocations.values().stream()
                    .filter(a -> ids.contains(a.guestId()))
                    .toList();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Allocation allocateSeats(AllocateSeatsRequest request) {
        if (request == null || request.cabId() == null || request.guestId() == null || request.seats() <= 0) {
            throw new BookingException("INVALID_REQUEST", 400, "cabId, guestId and positive seats are required");
        }
        txLock.lock();
        try {
            if (request.idempotencyKey() != null && !request.idempotencyKey().isBlank()) {
                Allocation existing = allocationIdempotency.get(request.idempotencyKey());
                if (existing != null) {
                    return existing;
                }
            }

            Cab cab = cabs.get(request.cabId());
            if (cab == null) {
                throw new BookingException("CAB_NOT_FOUND", 404, "Cab not found: " + request.cabId());
            }

            // Recompute seat occupancy atomically under lock (conditional write invariant)
            int currentlyOccupied = computeCabOccupiedUnsafe(cab.cabId());
            if (currentlyOccupied + request.seats() > cab.capacity()) {
                appendAudit("BOOKING_REJECTED", null, null, "BOOKING_SERVICE", "FAILED",
                        "Capacity exceeded on " + cab.cabId() + ": requested " + request.seats()
                                + " seats, remaining " + (cab.capacity() - currentlyOccupied),
                        Map.of("cabId", cab.cabId(), "occupied", currentlyOccupied, "capacity", cab.capacity(), "requested", request.seats()));
                throw new BookingException("CAPACITY_EXCEEDED", 409,
                        "Cab " + cab.cabId() + " has only " + (cab.capacity() - currentlyOccupied)
                                + " seat(s) remaining; cannot allocate " + request.seats());
            }

            if (request.pickupTime() != null && !isWithinWindow(request.pickupTime(), cab.availableFrom(), cab.availableUntil())) {
                throw new BookingException("CAB_UNAVAILABLE", 409,
                        "Cab " + cab.cabId() + " is not available at " + request.pickupTime()
                                + " (window " + cab.availableFrom() + "-" + cab.availableUntil() + ")");
            }

            verifyManualAssignmentUnsafe(request, cab);

            String allocationId = "ALLOC-" + UUID.randomUUID().toString().substring(0, 8).toUpperCase();
            Allocation created = new Allocation(allocationId, request.guestId(), cab.cabId(),
                    request.pickupTime() != null ? request.pickupTime() : cab.availableFrom(),
                    request.seats(), "CONFIRMED");
            allocations.put(allocationId, created);
            stateVersion++;

            if (request.idempotencyKey() != null && !request.idempotencyKey().isBlank()) {
                allocationIdempotency.put(request.idempotencyKey(), created);
            }

            appendAudit("SEATS_ALLOCATED", null, null, "BOOKING_SERVICE", "SUCCESS",
                    "Allocated " + request.seats() + " seat(s) for " + request.guestId() + " on " + cab.cabId(),
                    Map.of("allocationId", allocationId, "cabId", cab.cabId(), "guestId", request.guestId(), "seats", request.seats()));

            return created;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public void releaseAllocation(String allocationId) {
        txLock.lock();
        try {
            Allocation removed = allocations.remove(allocationId);
            if (removed == null) {
                throw new BookingException("ALLOCATION_NOT_FOUND", 404, "Allocation not found: " + allocationId);
            }
            stateVersion++;
            appendAudit("ALLOCATION_RELEASED", null, null, "BOOKING_SERVICE", "SUCCESS",
                    "Released allocation " + allocationId + " for guest " + removed.guestId(),
                    Map.of("allocationId", allocationId, "cabId", removed.cabId(), "guestId", removed.guestId()));
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public EventIngestResult ingestDisruptionEvent(DisruptionEventRequest request) {
        if (request == null || request.eventId() == null || request.eventId().isBlank()) {
            throw new BookingException("INVALID_EVENT", 400, "eventId is required");
        }
        txLock.lock();
        try {
            // Persistent idempotency check
            if (processedEvents.containsKey(request.eventId())) {
                EventIngestResult prev = processedEvents.get(request.eventId());
                EventIngestResult dup = new EventIngestResult(
                        request.eventId(), "DUPLICATE_IGNORED", true, false, stateVersion,
                        "Duplicate disruption event ignored: " + request.eventId());
                appendAudit("DISRUPTION_EVENT_DUPLICATE", request.eventId(), null, "EVENT_PROCESSOR", "IGNORED",
                        dup.message(), Map.of("originalStatus", prev.status()));
                return dup;
            }

            Instant ts = request.eventTimestamp() != null ? request.eventTimestamp() : clock.instant();

            if (request.trainId() != null && !request.trainId().isBlank()) {
                Train train = trains.get(request.trainId());
                if (train == null) {
                    throw new BookingException("TRAIN_NOT_FOUND", 404, "Train not found: " + request.trainId());
                }

                // Out-of-order protection: per train for train-wide events, per guest for guest-scoped ones
                List<String> scopedGuestIds = request.guestScoped() ? request.affectedGuestIds() : List.of();
                for (String guestId : scopedGuestIds) {
                    Guest guest = guests.get(guestId);
                    if (guest == null || !guest.trainId().equals(request.trainId())) {
                        throw new BookingException("GUEST_NOT_ON_TRAIN", 422,
                                "Guest " + guestId + " is not booked on " + request.trainId());
                    }
                }
                List<String> orderingKeys = request.guestScoped()
                        ? scopedGuestIds.stream().map(id -> "GUEST:" + id).toList()
                        : List.of(request.trainId());
                Instant latestTs = orderingKeys.stream().map(latestEventTimestamps::get)
                        .filter(Objects::nonNull).max(Comparator.naturalOrder()).orElse(null);
                if (latestTs != null && ts.isBefore(latestTs)) {
                    EventIngestResult stale = new EventIngestResult(
                            request.eventId(), "OUT_OF_ORDER_IGNORED", false, true, stateVersion,
                            "Older event (" + ts + ") arrived after newer update (" + latestTs + ") for " + request.trainId());
                    processedEvents.put(request.eventId(), stale);
                    appendAudit("DISRUPTION_EVENT_OUT_OF_ORDER", request.eventId(), null, "EVENT_PROCESSOR", "IGNORED",
                            stale.message(), Map.of("trainId", request.trainId()));
                    return stale;
                }

                Set<String> touchedGuests = new HashSet<>();
                if (request.guestScoped()) {
                    for (String guestId : scopedGuestIds) {
                        guests.computeIfPresent(guestId, (id, g) -> g.withRevisedArrival(request.revisedArrival()));
                    }
                    touchedGuests.addAll(scopedGuestIds);
                } else {
                    trains.put(train.trainId(), train.withDelay(request.delayMinutes(), request.revisedArrival(), ts));
                    guests.values().stream()
                            .filter(g -> g.trainId().equals(train.trainId()) && g.revisedArrival() == null)
                            .forEach(g -> touchedGuests.add(g.guestId()));
                }
                orderingKeys.forEach(key -> latestEventTimestamps.put(key, ts));
                supersedePendingProposalsUnsafe(request.eventId(), touchedGuests);
            }

            EventIngestResult accepted = new EventIngestResult(
                    request.eventId(), "ACCEPTED", false, false, stateVersion,
                    "Disruption event accepted for processing");
            processedEvents.put(request.eventId(), accepted);
            appendAudit("DISRUPTION_EVENT_RECEIVED", request.eventId(), null, "EVENT_PROCESSOR", "ACCEPTED",
                    "Received disruption event for "
                            + (request.guestScoped() ? request.affectedGuestIds().size() + " guest(s) on train " : "train ")
                            + request.trainId() + " (delay " + request.delayMinutes() + " min)",
                    Map.of("trainId", String.valueOf(request.trainId()), "delayMinutes", request.delayMinutes(),
                            "revisedArrival", String.valueOf(request.revisedArrival())));
            return accepted;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Proposal saveProposal(Proposal proposal) {
        if (proposal == null || proposal.proposalId() == null || proposal.proposalId().isBlank()) {
            throw new BookingException("INVALID_PROPOSAL", 400, "proposalId is required");
        }
        txLock.lock();
        try {
            // Agent can never directly submit an APPROVED or COMMITTED proposal
            ProposalStatus safeStatus = proposal.status();
            if (safeStatus == ProposalStatus.APPROVED || safeStatus == ProposalStatus.COMMITTED) {
                throw new BookingException("APPROVAL_BYPASS_FORBIDDEN", 403,
                        "Proposals cannot be created in APPROVED or COMMITTED status; explicit host approval is required");
            }
            if (proposals.containsKey(proposal.proposalId())) {
                throw new BookingException("PROPOSAL_ALREADY_EXISTS", 409,
                        "Proposal " + proposal.proposalId() + " already exists and cannot be overwritten");
            }
            Instant now = clock.instant();
            Proposal toSave = new Proposal(
                    proposal.proposalId(),
                    proposal.eventId(),
                    proposal.sourceStateVersion(),
                    safeStatus != null ? safeStatus : ProposalStatus.AWAITING_APPROVAL,
                    proposal.trainId(),
                    proposal.delayMinutes(),
                    proposal.revisedArrival(),
                    proposal.solverStatus(),
                    proposal.proposedAssignments() != null ? List.copyOf(proposal.proposedAssignments()) : List.of(),
                    proposal.unassignedGuestIds() != null ? List.copyOf(proposal.unassignedGuestIds()) : List.of(),
                    proposal.validationResult() != null ? Map.copyOf(proposal.validationResult()) : Map.of(),
                    proposal.impactAnalysis() != null ? Map.copyOf(proposal.impactAnalysis()) : Map.of(),
                    null,
                    proposal.createdAt() != null ? proposal.createdAt() : now,
                    now,
                    proposal.failureReason(),
                    // Always server-assigned, so a caller cannot extend a proposal's lifetime
                    now.plus(proposalTtl),
                    proposal.disruptionScope() != null ? proposal.disruptionScope() : Proposal.SCOPE_TRAIN
            );
            proposals.put(toSave.proposalId(), toSave);
            appendAudit("PROPOSAL_CREATED", toSave.eventId(), toSave.proposalId(), "AGENT_ORCHESTRATOR", toSave.status().name(),
                    "Saved proposal " + toSave.proposalId() + " bound to state v" + toSave.sourceStateVersion()
                            + " (solver=" + toSave.solverStatus() + ")",
                    Map.of("sourceStateVersion", toSave.sourceStateVersion(), "solverStatus", String.valueOf(toSave.solverStatus())));
            return toSave;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Optional<Proposal> getProposal(String proposalId) {
        txLock.lock();
        try {
            expireOverdueUnsafe();
            return Optional.ofNullable(proposals.get(proposalId));
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public List<Proposal> listProposals() {
        txLock.lock();
        try {
            expireOverdueUnsafe();
            return new ArrayList<>(proposals.values());
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Proposal approveProposal(String proposalId, HostDecisionRequest decision) {
        txLock.lock();
        try {
            verifyHostAuthorization(decision);
            Proposal proposal = proposals.get(proposalId);
            if (proposal == null) {
                throw new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId);
            }
            // Retrying an approval whose response was lost must not fail or change anything
            if (proposal.status() == ProposalStatus.COMMITTED) {
                return proposal;
            }
            proposal = expireIfOverdueUnsafe(proposal);
            failIfExpired(proposal);
            if (proposal.status() == ProposalStatus.APPROVED) {
                return proposal;
            }
            if (proposal.status() != ProposalStatus.AWAITING_APPROVAL && proposal.status() != ProposalStatus.PROPOSED) {
                throw new BookingException("INVALID_PROPOSAL_STATE", 409,
                        "Proposal " + proposalId + " cannot be approved from status " + proposal.status());
            }
            if (proposal.sourceStateVersion() != stateVersion) {
                Proposal stale = proposal.withStatus(ProposalStatus.STALE, decision.hostActor(),
                        "Proposal based on stale state v" + proposal.sourceStateVersion() + " (current v" + stateVersion + ")",
                        clock.instant());
                proposals.put(proposalId, stale);
                appendAudit("PROPOSAL_STALE_AT_APPROVAL", proposal.eventId(), proposalId, decision.hostActor(), "REJECTED",
                        stale.failureReason(), Map.of("sourceVersion", proposal.sourceStateVersion(), "currentVersion", stateVersion));
                throw new BookingException("STALE_PROPOSAL", 409, stale.failureReason());
            }

            Proposal approved = proposal.withStatus(ProposalStatus.APPROVED, decision.hostActor(), null, clock.instant());
            proposals.put(proposalId, approved);
            appendAudit("PROPOSAL_APPROVED", proposal.eventId(), proposalId, decision.hostActor(), "APPROVED",
                    "Host " + decision.hostActor() + " explicitly approved proposal " + proposalId,
                    Map.of("sourceStateVersion", proposal.sourceStateVersion(), "reason", String.valueOf(decision.reason())));
            return approved;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Proposal rejectProposal(String proposalId, HostDecisionRequest decision) {
        txLock.lock();
        try {
            verifyHostAuthorization(decision);
            Proposal proposal = proposals.get(proposalId);
            if (proposal == null) {
                throw new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId);
            }
            if (proposal.status() == ProposalStatus.REJECTED) {
                return proposal;
            }
            proposal = expireIfOverdueUnsafe(proposal);
            failIfExpired(proposal);
            if (!proposal.isPending()) {
                throw new BookingException("INVALID_PROPOSAL_STATE", 409,
                        "Proposal " + proposalId + " cannot be rejected from status " + proposal.status());
            }
            String reason = (decision.reason() != null && !decision.reason().isBlank())
                    ? decision.reason() : "Rejected by host";
            Proposal rejected = proposal.withStatus(ProposalStatus.REJECTED, decision.hostActor(), reason, clock.instant());
            proposals.put(proposalId, rejected);
            appendAudit("PROPOSAL_REJECTED", proposal.eventId(), proposalId, decision.hostActor(), "REJECTED",
                    "Host " + decision.hostActor() + " rejected proposal " + proposalId + ": " + reason,
                    Map.of("stateVersionUnchanged", stateVersion));
            return rejected;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public CommitResult commitApprovedProposal(String proposalId, CommitProposalRequest request) {
        if (request == null || request.commitIdempotencyKey() == null || request.commitIdempotencyKey().isBlank()) {
            throw new BookingException("INVALID_COMMIT_REQUEST", 400, "commitIdempotencyKey is required");
        }
        txLock.lock();
        try {
            // Idempotent commit replay check
            if (processedCommits.containsKey(request.commitIdempotencyKey())) {
                CommitResult prior = processedCommits.get(request.commitIdempotencyKey());
                CommitResult replay = new CommitResult(
                        prior.proposalId(), prior.commitIdempotencyKey(), prior.status(),
                        prior.newStateVersion(), true, "Idempotent commit replay; state unchanged");
                appendAudit("COMMIT_IDEMPOTENT_REPLAY", null, proposalId,
                        request.actor() != null ? request.actor() : "BOOKING_SERVICE", "REPLAYED",
                        replay.message(), Map.of("commitKey", request.commitIdempotencyKey(), "stateVersion", prior.newStateVersion()));
                return replay;
            }

            Proposal proposal = proposals.get(proposalId);
            if (proposal == null) {
                throw new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId);
            }

            proposal = expireIfOverdueUnsafe(proposal);
            failIfExpired(proposal);

            // Independent approval verification
            if (proposal.status() != ProposalStatus.APPROVED) {
                appendAudit("COMMIT_REJECTED_UNAPPROVED", proposal.eventId(), proposalId,
                        request.actor() != null ? request.actor() : "BOOKING_SERVICE", "REJECTED",
                        "Commit blocked: proposal status is " + proposal.status() + " (must be APPROVED)",
                        Map.of("status", proposal.status().name()));
                throw new BookingException("APPROVAL_REQUIRED", 403,
                        "Proposal " + proposalId + " is not approved (current status: " + proposal.status() + ")");
            }

            // Independent version freshness verification (source version & expected version == current version)
            if (proposal.sourceStateVersion() != stateVersion || request.expectedVersion() != stateVersion) {
                String msg = "Stale proposal rejected at commit: proposal version v" + proposal.sourceStateVersion()
                        + ", expected v" + request.expectedVersion() + ", current state v" + stateVersion;
                Proposal stale = proposal.withStatus(ProposalStatus.STALE, proposal.approvedBy(), msg, clock.instant());
                proposals.put(proposalId, stale);
                appendAudit("COMMIT_REJECTED_STALE", proposal.eventId(), proposalId,
                        request.actor() != null ? request.actor() : "BOOKING_SERVICE", "REJECTED",
                        msg, Map.of("proposalVersion", proposal.sourceStateVersion(), "expectedVersion", request.expectedVersion(), "currentVersion", stateVersion));
                throw new BookingException("STALE_PROPOSAL", 409, msg);
            }

            // Build candidate post-commit allocations map and independently revalidate ALL hard constraints
            Map<String, Allocation> candidateAllocations = new LinkedHashMap<>(allocations);
            Map<String, Proposal.ProposedAssignment> byGuest = new HashMap<>();
            for (Proposal.ProposedAssignment pa : proposal.proposedAssignments()) {
                byGuest.put(pa.guestId(), pa);
            }

            // Remove old allocations for reassigned guests and add proposed ones
            candidateAllocations.values().removeIf(a -> byGuest.containsKey(a.guestId()));
            for (Proposal.ProposedAssignment pa : proposal.proposedAssignments()) {
                String allocId = "ALLOC-" + pa.guestId() + "-V" + (stateVersion + 1);
                candidateAllocations.put(allocId, new Allocation(allocId, pa.guestId(), pa.cabId(), pa.pickupTime(), pa.seats(), "CONFIRMED"));
            }

            validateHardConstraintsOrThrow(proposal, candidateAllocations);

            // Atomic state commit
            allocations.clear();
            allocations.putAll(candidateAllocations);

            if (!proposal.isGuestScoped() && proposal.trainId() != null && trains.containsKey(proposal.trainId()) && proposal.revisedArrival() != null) {
                Train t = trains.get(proposal.trainId());
                trains.put(t.trainId(), t.withDelay(proposal.delayMinutes(), proposal.revisedArrival(), clock.instant()));
            }

            stateVersion++;
            Proposal committed = proposal.withStatus(ProposalStatus.COMMITTED, proposal.approvedBy(), null, clock.instant());
            proposals.put(proposalId, committed);

            CommitResult result = new CommitResult(
                    proposalId,
                    request.commitIdempotencyKey(),
                    ProposalStatus.COMMITTED,
                    stateVersion,
                    false,
                    "Committed proposal " + proposalId + " atomically to state v" + stateVersion
            );
            processedCommits.put(request.commitIdempotencyKey(), result);

            appendAudit("PROPOSAL_COMMITTED", proposal.eventId(), proposalId,
                    request.actor() != null ? request.actor() : proposal.approvedBy(), "COMMITTED",
                    result.message(),
                    Map.of("newStateVersion", stateVersion, "updatedAssignments", proposal.proposedAssignments().size()));
            return result;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public int expireOverdueProposals() {
        txLock.lock();
        try {
            return expireOverdueUnsafe();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Proposal expireProposal(String proposalId) {
        txLock.lock();
        try {
            Proposal proposal = requireProposalUnsafe(proposalId);
            // An approval that beat the timeout wins; only an undecided proposal is expired here
            boolean undecided = proposal.status() == ProposalStatus.AWAITING_APPROVAL
                    || proposal.status() == ProposalStatus.PROPOSED;
            return undecided ? markExpiredUnsafe(proposal, "Host approval window elapsed") : proposal;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public void saveTaskToken(String proposalId, String taskToken) {
        if (taskToken == null || taskToken.isBlank()) {
            throw new BookingException("INVALID_TASK_TOKEN", 400, "taskToken is required");
        }
        txLock.lock();
        try {
            requireProposalUnsafe(proposalId);
            taskTokens.put(proposalId, taskToken);
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Optional<String> getTaskToken(String proposalId) {
        txLock.lock();
        try {
            return Optional.ofNullable(taskTokens.get(proposalId));
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public DisruptionSession saveDisruptionSession(DisruptionSession session) {
        if (session == null || session.eventId() == null || session.eventId().isBlank() || session.status() == null) {
            throw new BookingException("INVALID_SESSION", 400, "eventId and status are required");
        }
        txLock.lock();
        try {
            DisruptionSession previous = sessions.get(session.eventId());
            Instant now = clock.instant();
            DisruptionSession saved = new DisruptionSession(
                    session.eventId(), session.status(), session.originalMessage(),
                    session.clarificationReplies() != null ? session.clarificationReplies() : List.of(),
                    session.clarificationQuestions() != null ? session.clarificationQuestions() : List.of(),
                    session.extractedFacts(), session.weights(), session.proposalId(), session.error(),
                    previous != null ? previous.createdAt() : now, now);
            sessions.put(saved.eventId(), saved);
            return saved;
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public Optional<DisruptionSession> getDisruptionSession(String eventId) {
        txLock.lock();
        try {
            return Optional.ofNullable(sessions.get(eventId));
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public List<DisruptionSession> listDisruptionSessions() {
        txLock.lock();
        try {
            return sessions.values().stream()
                    .sorted(Comparator.comparing(DisruptionSession::updatedAt).reversed())
                    .toList();
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public void recordAuditEvent(AuditEvent event) {
        txLock.lock();
        try {
            auditEvents.add(event);
        } finally {
            txLock.unlock();
        }
    }

    @Override
    public List<AuditEvent> listAuditEvents() {
        txLock.lock();
        try {
            return List.copyOf(auditEvents);
        } finally {
            txLock.unlock();
        }
    }

    private Proposal requireProposalUnsafe(String proposalId) {
        Proposal proposal = proposals.get(proposalId);
        if (proposal == null) {
            throw new BookingException("PROPOSAL_NOT_FOUND", 404, "Proposal not found: " + proposalId);
        }
        return proposal;
    }

    private int expireOverdueUnsafe() {
        int expired = 0;
        for (Proposal proposal : List.copyOf(proposals.values())) {
            if (expireIfOverdueUnsafe(proposal) != proposal) {
                expired++;
            }
        }
        return expired;
    }

    private Proposal expireIfOverdueUnsafe(Proposal proposal) {
        boolean overdue = proposal.isPending() && proposal.expiresAt() != null
                && !clock.instant().isBefore(proposal.expiresAt());
        return overdue ? markExpiredUnsafe(proposal, "Proposal expired at " + proposal.expiresAt()) : proposal;
    }

    private Proposal markExpiredUnsafe(Proposal proposal, String reason) {
        Proposal expired = proposal.withStatus(ProposalStatus.EXPIRED, null, reason, clock.instant());
        proposals.put(proposal.proposalId(), expired);
        appendAudit("PROPOSAL_EXPIRED", proposal.eventId(), proposal.proposalId(), "BOOKING_SERVICE", "EXPIRED",
                reason, Map.of("previousStatus", proposal.status().name()));
        return expired;
    }

    private void failIfExpired(Proposal proposal) {
        if (proposal.status() == ProposalStatus.EXPIRED) {
            throw new BookingException("PROPOSAL_EXPIRED", 409,
                    "Proposal " + proposal.proposalId() + " has expired; submit the disruption again to replan");
        }
    }

    /** A newer alert about the same guests makes any plan built on the older arrival time obsolete. */
    private void supersedePendingProposalsUnsafe(String eventId, Set<String> touchedGuests) {
        for (Proposal proposal : List.copyOf(proposals.values())) {
            boolean overlaps = proposal.proposedAssignments().stream().anyMatch(a -> touchedGuests.contains(a.guestId()));
            if (proposal.isPending() && overlaps) {
                String reason = "Superseded by newer disruption event " + eventId;
                proposals.put(proposal.proposalId(),
                        proposal.withStatus(ProposalStatus.STALE, null, reason, clock.instant()));
                appendAudit("PROPOSAL_SUPERSEDED", eventId, proposal.proposalId(), "EVENT_PROCESSOR", "STALE",
                        reason, Map.of("supersededEventId", String.valueOf(proposal.eventId())));
            }
        }
    }

    /** Hard constraints that a direct allocation must respect for guests on the wedding list. */
    private void verifyManualAssignmentUnsafe(AllocateSeatsRequest request, Cab cab) {
        Guest guest = guests.get(request.guestId());
        if (guest != null) {
            if (cabOfGuestUnsafe(guest.guestId()) != null) {
                throw new BookingException("GUEST_ALREADY_ALLOCATED", 409,
                        "Guest " + guest.guestId() + " already has a cab; release that allocation first");
            }
            for (Guest other : guests.values()) {
                boolean linked = other.guestId().equals(guest.guardianId())
                        || guest.guestId().equals(other.guardianId());
                String otherCab = linked ? cabOfGuestUnsafe(other.guestId()) : null;
                if (otherCab != null && !otherCab.equals(cab.cabId())) {
                    throw new BookingException("GUARDIAN_CHILD_SEPARATION", 409,
                            "Guest " + guest.guestId() + " must travel in " + otherCab + " with " + other.guestId());
                }
            }
        }
        Set<String> activeCabs = new HashSet<>(Set.of(cab.cabId()));
        allocations.values().forEach(a -> activeCabs.add(a.cabId()));
        double cost = activeCabs.stream().map(cabs::get).filter(Objects::nonNull).mapToDouble(Cab::estimatedCost).sum();
        if (cost > hostBudget) {
            throw new BookingException("BUDGET_EXCEEDED", 409,
                    "Using " + cab.cabId() + " raises fleet cost to " + cost + ", above budget " + hostBudget);
        }
    }

    private String cabOfGuestUnsafe(String guestId) {
        return allocations.values().stream().filter(a -> a.guestId().equals(guestId))
                .map(Allocation::cabId).findFirst().orElse(null);
    }

    private void verifyHostAuthorization(HostDecisionRequest decision) {
        if (decision == null || decision.hostActor() == null || decision.hostActor().isBlank()) {
            throw new BookingException("UNAUTHORIZED_HOST", 401, "Host actor identity is required");
        }
        if (requiredHostToken != null && !requiredHostToken.isBlank()) {
            String presented = decision.authToken() != null ? decision.authToken() : "";
            if (!MessageDigest.isEqual(requiredHostToken.getBytes(StandardCharsets.UTF_8),
                    presented.getBytes(StandardCharsets.UTF_8))) {
                appendAudit("HOST_AUTH_FAILED", null, null, decision.hostActor(), "DENIED",
                        "Unauthorized host approval/rejection attempt by " + decision.hostActor(), Map.of());
                throw new BookingException("UNAUTHORIZED_HOST", 403, "Invalid host authorization token");
            }
        }
    }

    private void validateHardConstraintsOrThrow(Proposal proposal, Map<String, Allocation> candidateAllocations) {
        // 1. No unassigned guests if proposal claims commit
        if (proposal.unassignedGuestIds() != null && !proposal.unassignedGuestIds().isEmpty()) {
            failGuardrail(proposal, "Cannot commit proposal with unassigned guests: " + proposal.unassignedGuestIds());
        }

        // 2. Cab existence, capacity, and availability window checks
        Map<String, Integer> cabSeats = new HashMap<>();
        Set<String> activeCabs = new HashSet<>();
        Map<String, String> guestCabMap = new HashMap<>();

        for (Allocation alloc : candidateAllocations.values()) {
            Cab cab = cabs.get(alloc.cabId());
            if (cab == null) {
                failGuardrail(proposal, "Unknown cab in proposal: " + alloc.cabId());
            }
            cabSeats.merge(cab.cabId(), alloc.seats(), Integer::sum);
            activeCabs.add(cab.cabId());
            guestCabMap.put(alloc.guestId(), cab.cabId());

            if (alloc.pickupTime() != null && !isWithinWindow(alloc.pickupTime(), cab.availableFrom(), cab.availableUntil())) {
                failGuardrail(proposal, "Cab " + cab.cabId() + " unavailable at pickup time " + alloc.pickupTime()
                        + " (window " + cab.availableFrom() + "-" + cab.availableUntil() + ")");
            }
        }

        for (Map.Entry<String, Integer> entry : cabSeats.entrySet()) {
            Cab cab = cabs.get(entry.getKey());
            if (entry.getValue() > cab.capacity()) {
                failGuardrail(proposal, "Cab capacity exceeded on " + cab.cabId()
                        + ": " + entry.getValue() + " > " + cab.capacity());
            }
        }

        // 3. Guardian-child separation check
        for (Guest guest : guests.values()) {
            if (guest.child() && guest.guardianId() != null) {
                String childCab = guestCabMap.get(guest.guestId());
                String guardianCab = guestCabMap.get(guest.guardianId());
                // Both unassigned (e.g. released together by hand) is not a separation
                if (!Objects.equals(childCab, guardianCab)) {
                    failGuardrail(proposal, "Guardian-child separation violated: child " + guest.name()
                            + " (" + guest.guestId() + ") in " + childCab
                            + " separated from guardian " + guest.guardianId() + " in " + guardianCab);
                }
            }
        }

        // 4. Host budget check
        double totalCost = activeCabs.stream()
                .map(cabs::get)
                .mapToDouble(Cab::estimatedCost)
                .sum();
        if (totalCost > hostBudget) {
            failGuardrail(proposal, "Host budget exceeded: total cost " + totalCost + " > budget " + hostBudget);
        }
    }

    private void failGuardrail(Proposal proposal, String reason) {
        appendAudit("COMMIT_GUARDRAIL_VIOLATION", proposal.eventId(), proposal.proposalId(),
                "BOOKING_SERVICE", "REJECTED", reason, Map.of());
        throw new BookingException("GUARDRAIL_VIOLATION", 422, reason);
    }

    private boolean isWithinWindow(String timeStr, String startStr, String endStr) {
        try {
            LocalTime t = LocalTime.parse(timeStr);
            LocalTime start = LocalTime.parse(startStr);
            LocalTime end = LocalTime.parse(endStr);
            return !t.isBefore(start) && !t.isAfter(end);
        } catch (Exception e) {
            return false;
        }
    }

    private int computeCabOccupiedUnsafe(String cabId) {
        return allocations.values().stream()
                .filter(a -> a.cabId().equals(cabId))
                .mapToInt(Allocation::seats)
                .sum();
    }

    private BookingStateSnapshot buildSnapshotUnsafe() {
        Map<String, Integer> occupied = new LinkedHashMap<>();
        for (Cab cab : cabs.values()) {
            occupied.put(cab.cabId(), computeCabOccupiedUnsafe(cab.cabId()));
        }
        return new BookingStateSnapshot(
                WEDDING_NAME,
                true,
                stateVersion,
                hostBudget,
                new ArrayList<>(trains.values()),
                new ArrayList<>(guests.values()),
                new ArrayList<>(cabs.values()),
                new ArrayList<>(allocations.values()),
                occupied,
                new ArrayList<>(proposals.values())
        );
    }

    private void appendAudit(String eventType, String eventId, String proposalId, String actor,
                             String outcome, String message, Map<String, Object> details) {
        String id = "AUD-" + UUID.randomUUID().toString().substring(0, 12).toUpperCase();
        if (logAudits) {
            StructuredLog.info(eventType, eventId, proposalId, stateVersion, outcome);
        }
        auditEvents.add(new AuditEvent(id, clock.instant(), eventType, eventId, proposalId, stateVersion,
                actor, outcome, message, details));
    }

    private void putTrain(Train t) { trains.put(t.trainId(), t); }
    private void putGuest(Guest g) { guests.put(g.guestId(), g); }
    private void putCab(Cab c) { cabs.put(c.cabId(), c); }
    private void putAllocation(Allocation a) { allocations.put(a.allocationId(), a); }
}
