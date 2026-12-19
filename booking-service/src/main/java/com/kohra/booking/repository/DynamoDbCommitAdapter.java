package com.kohra.booking.repository;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.CommitProposalRequest;
import com.kohra.booking.model.Proposal;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.*;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/**
 * AWS SDK v2 DynamoDB transactional commit adapter.
 * Performs conditional TransactWriteItems to enforce state version freshness,
 * idempotency key uniqueness, and atomic allocation updates.
 */
public class DynamoDbCommitAdapter {

    private final DynamoDbClient dynamoDbClient;
    private final String tableName;

    public DynamoDbCommitAdapter(DynamoDbClient dynamoDbClient, String tableName) {
        this.dynamoDbClient = dynamoDbClient;
        this.tableName = tableName;
    }

    public long commitProposalTransactionally(Proposal proposal, CommitProposalRequest request) {
        long nextVersion = request.expectedVersion() + 1L;
        List<TransactWriteItem> items = new ArrayList<>();

        // 1. Optimistic concurrency check & monotonic increment on WEDDING#DEFAULT metadata item
        items.add(TransactWriteItem.builder()
                .update(Update.builder()
                        .tableName(tableName)
                        .key(Map.of(
                                "pk", AttributeValue.fromS("WEDDING#DEFAULT"),
                                "sk", AttributeValue.fromS("META")))
                        .updateExpression("SET stateVersion = :nextVersion, updatedAt = :now")
                        .conditionExpression("stateVersion = :expectedVersion")
                        .expressionAttributeValues(Map.of(
                                ":expectedVersion", AttributeValue.fromN(String.valueOf(request.expectedVersion())),
                                ":nextVersion", AttributeValue.fromN(String.valueOf(nextVersion)),
                                ":now", AttributeValue.fromS(Instant.now().toString())))
                        .build())
                .build());

        // 2. Persistent idempotency guard record
        items.add(TransactWriteItem.builder()
                .put(Put.builder()
                        .tableName(tableName)
                        .item(Map.of(
                                "pk", AttributeValue.fromS("COMMIT#" + request.commitIdempotencyKey()),
                                "sk", AttributeValue.fromS("IDEMPOTENCY"),
                                "proposalId", AttributeValue.fromS(proposal.proposalId()),
                                "newStateVersion", AttributeValue.fromN(String.valueOf(nextVersion)),
                                "committedAt", AttributeValue.fromS(Instant.now().toString())))
                        .conditionExpression("attribute_not_exists(pk)")
                        .build())
                .build());

        // 3. Mark proposal COMMITTED only if currently APPROVED
        items.add(TransactWriteItem.builder()
                .update(Update.builder()
                        .tableName(tableName)
                        .key(Map.of(
                                "pk", AttributeValue.fromS("PROPOSAL#" + proposal.proposalId()),
                                "sk", AttributeValue.fromS("META")))
                        .updateExpression("SET #st = :committed, updatedAt = :now")
                        .conditionExpression("#st = :approved")
                        .expressionAttributeNames(Map.of("#st", "status"))
                        .expressionAttributeValues(Map.of(
                                ":approved", AttributeValue.fromS("APPROVED"),
                                ":committed", AttributeValue.fromS("COMMITTED"),
                                ":now", AttributeValue.fromS(Instant.now().toString())))
                        .build())
                .build());

        // 4. Write updated allocations atomically
        for (Proposal.ProposedAssignment pa : proposal.proposedAssignments()) {
            items.add(TransactWriteItem.builder()
                    .put(Put.builder()
                            .tableName(tableName)
                            .item(Map.of(
                                    "pk", AttributeValue.fromS("ALLOCATION#" + pa.guestId()),
                                    "sk", AttributeValue.fromS("CURRENT"),
                                    "guestId", AttributeValue.fromS(pa.guestId()),
                                    "cabId", AttributeValue.fromS(pa.cabId()),
                                    "pickupTime", AttributeValue.fromS(pa.pickupTime()),
                                    "seats", AttributeValue.fromN(String.valueOf(pa.seats())),
                                    "stateVersion", AttributeValue.fromN(String.valueOf(nextVersion))))
                            .build())
                    .build());
        }

        try {
            dynamoDbClient.transactWriteItems(TransactWriteItemsRequest.builder()
                    .clientRequestToken(request.commitIdempotencyKey())
                    .transactItems(items)
                    .build());
            return nextVersion;
        } catch (TransactionCanceledException ex) {
            throw new BookingException("DYNAMODB_CONDITIONAL_CHECK_FAILED", 409,
                    "DynamoDB conditional transaction rejected commit for proposal " + proposal.proposalId()
                            + ": " + ex.getMessage());
        }
    }
}
