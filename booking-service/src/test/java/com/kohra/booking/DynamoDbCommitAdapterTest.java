package com.kohra.booking;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.CommitProposalRequest;
import com.kohra.booking.model.Proposal;
import com.kohra.booking.model.ProposalStatus;
import com.kohra.booking.repository.DynamoDbCommitAdapter;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.model.CancellationReason;
import software.amazon.awssdk.services.dynamodb.model.TransactWriteItemsRequest;
import software.amazon.awssdk.services.dynamodb.model.TransactWriteItemsResponse;
import software.amazon.awssdk.services.dynamodb.model.TransactionCanceledException;

import java.time.Instant;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.*;

class DynamoDbCommitAdapterTest {

    @Test
    void buildsConditionalTransactWriteWithVersionAndIdempotencyChecks() {
        DynamoDbClient mockClient = mock(DynamoDbClient.class);
        when(mockClient.transactWriteItems(any(TransactWriteItemsRequest.class)))
                .thenReturn(TransactWriteItemsResponse.builder().build());

        DynamoDbCommitAdapter adapter = new DynamoDbCommitAdapter(mockClient, "kohra-booking-state");
        Proposal proposal = sampleApprovedProposal();
        CommitProposalRequest req = new CommitProposalRequest("commit-ddb-1", 3L, "Host Sharma");

        long nextVersion = adapter.commitProposalTransactionally(proposal, req);
        assertEquals(4L, nextVersion);

        ArgumentCaptor<TransactWriteItemsRequest> captor = ArgumentCaptor.forClass(TransactWriteItemsRequest.class);
        verify(mockClient, times(1)).transactWriteItems(captor.capture());

        TransactWriteItemsRequest sent = captor.getValue();
        assertEquals("commit-ddb-1", sent.clientRequestToken());
        assertTrue(sent.transactItems().size() >= 3, "Must include version update, idempotency put, and allocation puts");
        boolean hasVersionCondition = sent.transactItems().stream()
                .filter(i -> i.update() != null)
                .anyMatch(i -> i.update().conditionExpression().contains("stateVersion = :expectedVersion"));
        assertTrue(hasVersionCondition, "Must guard commit with stateVersion conditional expression");
    }

    @Test
    void translatesConditionalCheckFailureIntoConflictBookingException() {
        DynamoDbClient mockClient = mock(DynamoDbClient.class);
        TransactionCanceledException canceled = TransactionCanceledException.builder()
                .message("Transaction cancelled")
                .cancellationReasons(CancellationReason.builder()
                        .code("ConditionalCheckFailed")
                        .message("Version mismatch")
                        .build())
                .build();
        when(mockClient.transactWriteItems(any(TransactWriteItemsRequest.class))).thenThrow(canceled);

        DynamoDbCommitAdapter adapter = new DynamoDbCommitAdapter(mockClient, "kohra-booking-state");
        BookingException ex = assertThrows(BookingException.class, () ->
                adapter.commitProposalTransactionally(sampleApprovedProposal(), new CommitProposalRequest("commit-ddb-2", 3L, "Host")));
        assertEquals("DYNAMODB_CONDITIONAL_CHECK_FAILED", ex.getErrorCode());
        assertEquals(409, ex.getHttpStatus());
    }

    private Proposal sampleApprovedProposal() {
        return new Proposal(
                "PROP-DDB-1", "EVT-DDB-1", 3L, ProposalStatus.APPROVED,
                "TR-12002", 120, "10:30", "OPTIMAL",
                List.of(new Proposal.ProposedAssignment("G-01", "CAB-03", "10:45", 1)),
                List.of(), Map.of("valid", true), Map.of(), "Host Sharma",
                Instant.now(), Instant.now(), null
        );
    }
}
