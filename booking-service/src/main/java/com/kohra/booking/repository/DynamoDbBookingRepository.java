package com.kohra.booking.repository;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;
import com.fasterxml.jackson.datatype.jsr310.JavaTimeModule;
import com.kohra.booking.exception.BookingException;
import com.kohra.booking.logging.StructuredLog;
import com.kohra.booking.model.*;
import software.amazon.awssdk.core.exception.SdkException;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.*;

import java.time.Clock;
import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.ThreadLocalRandom;
import java.util.function.Function;

/**
 * Durable booking repository on a single DynamoDB table.
 *
 * <p>Each mutation loads the wedding into a {@link LocalTransactionalBookingRepository}, applies the
 * operation there, and writes only the changed items in one TransactWriteItems call. That transaction
 * is conditional on {@code META.revision}, which every write increments, so two writers that started
 * from the same state can never both succeed: the loser reloads and re-evaluates every rule. All
 * booking rules therefore live in one place and behave identically on both backends.
 *
 * <p>{@code revision} counts writes of any kind; {@code stateVersion} only moves when bookings change
 * and is what proposals are bound to.
 */
public class DynamoDbBookingRepository implements BookingRepository {

    static final String STATE_PK = "WEDDING#DEFAULT";
    static final String META_SK = "META";
    static final String AUDIT_PK = "AUDIT#DEFAULT";
    static final String IDEMPOTENCY_SK = "IDEMPOTENCY";

    private static final int MAX_ATTEMPTS = 12;
    private static final int MAX_TRANSACTION_ITEMS = 100;
    private static final int BATCH_WRITE_LIMIT = 25;

    private final DynamoDbClient client;
    private final String tableName;
    private final String hostToken;
    private final Clock clock;
    private final Duration proposalTtl;
    private final ObjectMapper mapper = new ObjectMapper()
            .registerModule(new JavaTimeModule())
            .disable(SerializationFeature.WRITE_DATES_AS_TIMESTAMPS)
            .disable(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES);

    private record Key(String pk, String sk) {}

    private record Loaded(long revision, RepositoryState state) {}

    /** Idempotency records live outside the state partition; each operation names the ones it needs. */
    private record IdempotencyKeys(String allocationKey, String eventId, String commitKey) {
        static final IdempotencyKeys NONE = new IdempotencyKeys(null, null, null);
    }

    public DynamoDbBookingRepository(DynamoDbClient client, String tableName, String hostToken) {
        this(client, tableName, hostToken, Clock.systemUTC(),
                LocalTransactionalBookingRepository.proposalTtlFromEnv());
    }

    public DynamoDbBookingRepository(DynamoDbClient client, String tableName, String hostToken,
                                     Clock clock, Duration proposalTtl) {
        this.client = client;
        this.tableName = tableName;
        this.hostToken = hostToken;
        this.clock = clock;
        this.proposalTtl = proposalTtl;
    }

    /** Creates the table when missing. Intended for DynamoDB Local; AWS tables come from infra/template.yaml. */
    public void createTableIfMissing() {
        try {
            client.createTable(CreateTableRequest.builder()
                    .tableName(tableName)
                    .billingMode(BillingMode.PAY_PER_REQUEST)
                    .attributeDefinitions(
                            AttributeDefinition.builder().attributeName("pk").attributeType(ScalarAttributeType.S).build(),
                            AttributeDefinition.builder().attributeName("sk").attributeType(ScalarAttributeType.S).build())
                    .keySchema(
                            KeySchemaElement.builder().attributeName("pk").keyType(KeyType.HASH).build(),
                            KeySchemaElement.builder().attributeName("sk").keyType(KeyType.RANGE).build())
                    .build());
            client.waiter().waitUntilTableExists(b -> b.tableName(tableName));
        } catch (ResourceInUseException alreadyExists) {
            // Another instance created it first
        }
    }

    // ------------------------------------------------------------------ mutations

    /** Replaces everything. Not atomic with respect to the clean-up of old records; a demo/setup operation. */
    @Override
    public BookingStateSnapshot loadSampleData() {
        deleteEverythingExceptMeta();
        return mutate(IdempotencyKeys.NONE, LocalTransactionalBookingRepository::loadSampleData);
    }

    @Override
    public Allocation allocateSeats(AllocateSeatsRequest request) {
        String key = request != null ? blankToNull(request.idempotencyKey()) : null;
        return mutate(new IdempotencyKeys(key, null, null), engine -> engine.allocateSeats(request));
    }

    @Override
    public void releaseAllocation(String allocationId) {
        mutate(IdempotencyKeys.NONE, engine -> {
            engine.releaseAllocation(allocationId);
            return null;
        });
    }

    @Override
    public EventIngestResult ingestDisruptionEvent(DisruptionEventRequest request) {
        String eventId = request != null ? blankToNull(request.eventId()) : null;
        return mutate(new IdempotencyKeys(null, eventId, null), engine -> engine.ingestDisruptionEvent(request));
    }

    @Override
    public Proposal saveProposal(Proposal proposal) {
        return mutate(IdempotencyKeys.NONE, engine -> engine.saveProposal(proposal));
    }

    @Override
    public Proposal approveProposal(String proposalId, HostDecisionRequest decision) {
        return mutate(IdempotencyKeys.NONE, engine -> engine.approveProposal(proposalId, decision));
    }

    @Override
    public Proposal rejectProposal(String proposalId, HostDecisionRequest decision) {
        return mutate(IdempotencyKeys.NONE, engine -> engine.rejectProposal(proposalId, decision));
    }

    @Override
    public CommitResult commitApprovedProposal(String proposalId, CommitProposalRequest request) {
        String key = request != null ? blankToNull(request.commitIdempotencyKey()) : null;
        return mutate(new IdempotencyKeys(null, null, key),
                engine -> engine.commitApprovedProposal(proposalId, request));
    }

    @Override
    public int expireOverdueProposals() {
        return mutate(IdempotencyKeys.NONE, LocalTransactionalBookingRepository::expireOverdueProposals);
    }

    @Override
    public Proposal expireProposal(String proposalId) {
        return mutate(IdempotencyKeys.NONE, engine -> engine.expireProposal(proposalId));
    }

    @Override
    public void saveTaskToken(String proposalId, String taskToken) {
        mutate(IdempotencyKeys.NONE, engine -> {
            engine.saveTaskToken(proposalId, taskToken);
            return null;
        });
    }

    @Override
    public DisruptionSession saveDisruptionSession(DisruptionSession session) {
        return mutate(IdempotencyKeys.NONE, engine -> engine.saveDisruptionSession(session));
    }

    @Override
    public void recordAuditEvent(AuditEvent event) {
        try {
            client.putItem(PutItemRequest.builder().tableName(tableName)
                    .item(item(auditKey(event), toJson(event))).build());
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    // ------------------------------------------------------------------ reads

    @Override
    public BookingStateSnapshot getStateSnapshot() {
        return read(LocalTransactionalBookingRepository::getStateSnapshot);
    }

    @Override
    public Optional<Train> getTrain(String trainId) {
        return read(engine -> engine.getTrain(trainId));
    }

    @Override
    public List<Guest> getGuestsByTrain(String trainId) {
        return read(engine -> engine.getGuestsByTrain(trainId));
    }

    @Override
    public List<Allocation> getAllocationsForGuests(List<String> guestIds) {
        return read(engine -> engine.getAllocationsForGuests(guestIds));
    }

    @Override
    public Optional<Proposal> getProposal(String proposalId) {
        return read(engine -> engine.getProposal(proposalId));
    }

    @Override
    public List<Proposal> listProposals() {
        return read(LocalTransactionalBookingRepository::listProposals);
    }

    @Override
    public Optional<String> getTaskToken(String proposalId) {
        return read(engine -> engine.getTaskToken(proposalId));
    }

    @Override
    public Optional<DisruptionSession> getDisruptionSession(String eventId) {
        return read(engine -> engine.getDisruptionSession(eventId));
    }

    @Override
    public List<DisruptionSession> listDisruptionSessions() {
        return read(LocalTransactionalBookingRepository::listDisruptionSessions);
    }

    @Override
    public List<AuditEvent> listAuditEvents() {
        try {
            return queryPartition(AUDIT_PK).values().stream().map(json -> fromJson(json, AuditEvent.class)).toList();
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    // ------------------------------------------------------------------ optimistic transaction

    private <T> T mutate(IdempotencyKeys idempotency, Function<LocalTransactionalBookingRepository, T> operation) {
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Loaded loaded = load(idempotency);
            LocalTransactionalBookingRepository engine = engineFor(loaded.state());

            T result = null;
            BookingException ruleFailure = null;
            try {
                result = operation.apply(engine);
            } catch (BookingException ex) {
                // A refusal still has effects worth keeping: its audit entry and STALE/EXPIRED transitions
                ruleFailure = ex;
            }

            RepositoryState after = engine.exportState();
            if (tryPersist(loaded, after)) {
                after.auditEvents().forEach(a -> StructuredLog.info(
                        a.eventType(), a.eventId(), a.proposalId(), a.stateVersion(), a.outcome()));
                if (ruleFailure != null) {
                    throw ruleFailure;
                }
                return result;
            }
            backOff(attempt);
        }
        throw new BookingException("CONCURRENT_MODIFICATION", 409,
                "Booking state kept changing while this request was processed; please retry");
    }

    private <T> T read(Function<LocalTransactionalBookingRepository, T> query) {
        for (int attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
            Loaded loaded = load(IdempotencyKeys.NONE);
            // A transaction may land between the pages of the query; an unchanged revision rules that out
            if (readMeta().map(this::revisionOf).orElse(0L) == loaded.revision()) {
                return query.apply(engineFor(loaded.state()));
            }
            backOff(attempt);
        }
        throw new BookingException("CONCURRENT_MODIFICATION", 409, "Booking state is changing rapidly; please retry");
    }

    private LocalTransactionalBookingRepository engineFor(RepositoryState state) {
        LocalTransactionalBookingRepository engine =
                new LocalTransactionalBookingRepository(hostToken, clock, proposalTtl);
        engine.disableAuditLogging();
        engine.importState(state);
        return engine;
    }

    /** @return false when another writer got there first and the operation must be re-evaluated */
    private boolean tryPersist(Loaded loaded, RepositoryState after) {
        Map<Key, String> oldItems = toItems(loaded.state());
        Map<Key, String> newItems = toItems(after);

        List<TransactWriteItem> writes = new ArrayList<>();
        newItems.forEach((key, json) -> {
            if (!json.equals(oldItems.get(key))) {
                writes.add(TransactWriteItem.builder()
                        .put(Put.builder().tableName(tableName).item(item(key, json)).build()).build());
            }
        });
        oldItems.keySet().stream().filter(key -> !newItems.containsKey(key)).forEach(key ->
                writes.add(TransactWriteItem.builder()
                        .delete(Delete.builder().tableName(tableName).key(keyAttributes(key)).build()).build()));

        if (writes.isEmpty() && loaded.state().stateVersion() == after.stateVersion()) {
            return true;
        }
        writes.add(metaWrite(loaded.revision(), after));
        if (writes.size() > MAX_TRANSACTION_ITEMS) {
            throw new BookingException("TRANSACTION_TOO_LARGE", 422,
                    "This change touches " + writes.size() + " records; DynamoDB allows " + MAX_TRANSACTION_ITEMS);
        }

        try {
            client.transactWriteItems(TransactWriteItemsRequest.builder().transactItems(writes).build());
            return true;
        } catch (TransactionCanceledException ex) {
            boolean retryable = ex.cancellationReasons().stream().map(CancellationReason::code)
                    .anyMatch(code -> "ConditionalCheckFailed".equals(code) || "TransactionConflict".equals(code)
                            || "ThrottlingError".equals(code) || "ProvisionedThroughputExceeded".equals(code));
            if (retryable) {
                return false;
            }
            throw storageUnavailable(ex);
        } catch (TransactionInProgressException ex) {
            return false;
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    private TransactWriteItem metaWrite(long expectedRevision, RepositoryState after) {
        Put.Builder put = Put.builder().tableName(tableName).item(Map.of(
                "pk", AttributeValue.fromS(STATE_PK),
                "sk", AttributeValue.fromS(META_SK),
                "revision", number(expectedRevision + 1),
                "stateVersion", number(after.stateVersion()),
                "hostBudget", AttributeValue.fromN(String.valueOf(after.hostBudget())),
                "updatedAt", AttributeValue.fromS(clock.instant().toString())));
        if (expectedRevision == 0) {
            put.conditionExpression("attribute_not_exists(pk)");
        } else {
            put.conditionExpression("revision = :expected")
                    .expressionAttributeValues(Map.of(":expected", number(expectedRevision)));
        }
        return TransactWriteItem.builder().put(put.build()).build();
    }

    private static void backOff(int attempt) {
        try {
            long ceiling = Math.min(400L, 10L << Math.min(attempt, 6));
            Thread.sleep(ThreadLocalRandom.current().nextLong(1, ceiling));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new BookingException("INTERRUPTED", 503, "Request was interrupted");
        }
    }

    // ------------------------------------------------------------------ loading

    private Loaded load(IdempotencyKeys idempotency) {
        try {
            // META is read before the rest on purpose. Anything committed after this read changes the
            // revision and fails our conditional write, so stale data can never be written back.
            Optional<Map<String, AttributeValue>> meta = readMeta();
            Map<Key, String> items = queryPartition(STATE_PK);

            Map<String, Allocation> allocationIdempotency = new HashMap<>();
            getIdempotencyRecord("ALLOCATE#", idempotency.allocationKey(), Allocation.class)
                    .ifPresent(a -> allocationIdempotency.put(idempotency.allocationKey(), a));
            Map<String, EventIngestResult> processedEvents = new HashMap<>();
            getIdempotencyRecord("EVENT#", idempotency.eventId(), EventIngestResult.class)
                    .ifPresent(e -> processedEvents.put(idempotency.eventId(), e));
            Map<String, CommitResult> processedCommits = new HashMap<>();
            getIdempotencyRecord("COMMIT#", idempotency.commitKey(), CommitResult.class)
                    .ifPresent(c -> processedCommits.put(idempotency.commitKey(), c));

            Map<String, String> taskTokens = new HashMap<>(entities(items, "TASKTOKEN#", String.class));
            Map<String, Instant> ordering = new HashMap<>(entities(items, "ORDERING#", Instant.class));
            RepositoryState state = new RepositoryState(
                    meta.map(m -> Long.parseLong(m.get("stateVersion").n())).orElse(0L),
                    meta.map(m -> Double.parseDouble(m.get("hostBudget").n())).orElse(0.0),
                    entities(items, "TRAIN#", Train.class),
                    entities(items, "GUEST#", Guest.class),
                    entities(items, "CAB#", Cab.class),
                    entities(items, "ALLOCATION#", Allocation.class),
                    sortedByCreation(entities(items, "PROPOSAL#", Proposal.class)),
                    entities(items, "SESSION#", DisruptionSession.class),
                    taskTokens, allocationIdempotency, processedEvents, processedCommits, ordering,
                    List.of());
            return new Loaded(meta.map(this::revisionOf).orElse(0L), state);
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    /** The dashboard treats the last proposal as the latest, so insertion order has to be restored. */
    private static Map<String, Proposal> sortedByCreation(Map<String, Proposal> proposals) {
        Map<String, Proposal> sorted = new LinkedHashMap<>();
        proposals.values().stream()
                .sorted(Comparator.comparing(Proposal::createdAt).thenComparing(Proposal::proposalId))
                .forEach(p -> sorted.put(p.proposalId(), p));
        return sorted;
    }

    private Optional<Map<String, AttributeValue>> readMeta() {
        try {
            GetItemResponse response = client.getItem(GetItemRequest.builder().tableName(tableName)
                    .key(keyAttributes(new Key(STATE_PK, META_SK))).consistentRead(true).build());
            return response.hasItem() && !response.item().isEmpty() ? Optional.of(response.item()) : Optional.empty();
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    private long revisionOf(Map<String, AttributeValue> meta) {
        return Long.parseLong(meta.get("revision").n());
    }

    private Map<Key, String> queryPartition(String pk) {
        Map<Key, String> items = new LinkedHashMap<>();
        client.queryPaginator(QueryRequest.builder().tableName(tableName)
                        .keyConditionExpression("pk = :pk")
                        .expressionAttributeValues(Map.of(":pk", AttributeValue.fromS(pk)))
                        .consistentRead(true).build())
                .items().forEach(i -> {
                    if (i.containsKey("body")) {
                        items.put(new Key(pk, i.get("sk").s()), i.get("body").s());
                    }
                });
        return items;
    }

    private <T> Optional<T> getIdempotencyRecord(String prefix, String id, Class<T> type) {
        if (id == null) {
            return Optional.empty();
        }
        GetItemResponse response = client.getItem(GetItemRequest.builder().tableName(tableName)
                .key(keyAttributes(new Key(prefix + id, IDEMPOTENCY_SK))).consistentRead(true).build());
        return response.hasItem() && !response.item().isEmpty()
                ? Optional.of(fromJson(response.item().get("body").s(), type)) : Optional.empty();
    }

    private <T> Map<String, T> entities(Map<Key, String> items, String prefix, Class<T> type) {
        Map<String, T> result = new LinkedHashMap<>();
        items.forEach((key, json) -> {
            if (key.sk().startsWith(prefix)) {
                result.put(key.sk().substring(prefix.length()), fromJson(json, type));
            }
        });
        return result;
    }

    private void deleteEverythingExceptMeta() {
        try {
            List<WriteRequest> deletes = new ArrayList<>();
            client.scanPaginator(ScanRequest.builder().tableName(tableName)
                            .projectionExpression("pk, sk").consistentRead(true).build())
                    .items().forEach(i -> {
                        if (!META_SK.equals(i.get("sk").s())) {
                            deletes.add(WriteRequest.builder().deleteRequest(DeleteRequest.builder()
                                    .key(Map.of("pk", i.get("pk"), "sk", i.get("sk"))).build()).build());
                        }
                    });
            for (int from = 0; from < deletes.size(); from += BATCH_WRITE_LIMIT) {
                Map<String, List<WriteRequest>> pending = Map.of(tableName,
                        deletes.subList(from, Math.min(deletes.size(), from + BATCH_WRITE_LIMIT)));
                for (int attempt = 1; !pending.isEmpty(); attempt++) {
                    if (attempt > MAX_ATTEMPTS) {
                        throw new BookingException("STORAGE_UNAVAILABLE", 503, "Could not clear previous data");
                    }
                    pending = client.batchWriteItem(BatchWriteItemRequest.builder().requestItems(pending).build())
                            .unprocessedItems();
                    if (!pending.isEmpty()) {
                        backOff(attempt);
                    }
                }
            }
        } catch (SdkException ex) {
            throw storageUnavailable(ex);
        }
    }

    // ------------------------------------------------------------------ item mapping

    private Map<Key, String> toItems(RepositoryState state) {
        Map<Key, String> items = new LinkedHashMap<>();
        putAll(items, "TRAIN#", state.trains());
        putAll(items, "GUEST#", state.guests());
        putAll(items, "CAB#", state.cabs());
        putAll(items, "ALLOCATION#", state.allocations());
        putAll(items, "PROPOSAL#", state.proposals());
        putAll(items, "SESSION#", state.sessions());
        putAll(items, "TASKTOKEN#", state.taskTokens());
        putAll(items, "ORDERING#", state.latestEventTimestamps());
        state.allocationIdempotency().forEach((id, v) -> items.put(new Key("ALLOCATE#" + id, IDEMPOTENCY_SK), toJson(v)));
        state.processedEvents().forEach((id, v) -> items.put(new Key("EVENT#" + id, IDEMPOTENCY_SK), toJson(v)));
        state.processedCommits().forEach((id, v) -> items.put(new Key("COMMIT#" + id, IDEMPOTENCY_SK), toJson(v)));
        state.auditEvents().forEach(event -> items.put(auditKey(event), toJson(event)));
        return items;
    }

    private void putAll(Map<Key, String> items, String prefix, Map<String, ?> entities) {
        entities.forEach((id, value) -> items.put(new Key(STATE_PK, prefix + id), toJson(value)));
    }

    private Key auditKey(AuditEvent event) {
        Instant timestamp = event.timestamp() != null ? event.timestamp() : clock.instant();
        // Fixed-width nanoseconds: Instant.toString() drops trailing zeros, which would break sort order
        String sortable = "%012d.%09d".formatted(timestamp.getEpochSecond(), timestamp.getNano());
        return new Key(AUDIT_PK, "TS#" + sortable + "#" + event.auditId());
    }

    private static Map<String, AttributeValue> keyAttributes(Key key) {
        return Map.of("pk", AttributeValue.fromS(key.pk()), "sk", AttributeValue.fromS(key.sk()));
    }

    private static Map<String, AttributeValue> item(Key key, String json) {
        return Map.of("pk", AttributeValue.fromS(key.pk()), "sk", AttributeValue.fromS(key.sk()),
                "body", AttributeValue.fromS(json));
    }

    private static AttributeValue number(long value) {
        return AttributeValue.fromN(String.valueOf(value));
    }

    private String toJson(Object value) {
        try {
            return mapper.writeValueAsString(value);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Cannot serialize " + value.getClass().getSimpleName(), ex);
        }
    }

    private <T> T fromJson(String json, Class<T> type) {
        try {
            return mapper.readValue(json, type);
        } catch (JsonProcessingException ex) {
            throw new IllegalStateException("Cannot read stored " + type.getSimpleName(), ex);
        }
    }

    private static BookingException storageUnavailable(SdkException ex) {
        StructuredLog.error("DYNAMODB_REQUEST_FAILED", ex);
        return new BookingException("STORAGE_UNAVAILABLE", 503,
                "Booking storage is temporarily unavailable; retry with the same idempotency key");
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? null : value;
    }
}
