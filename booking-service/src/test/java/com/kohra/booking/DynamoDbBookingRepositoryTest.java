package com.kohra.booking;

import com.kohra.booking.exception.BookingException;
import com.kohra.booking.model.*;
import com.kohra.booking.repository.BookingRepository;
import com.kohra.booking.repository.DynamoDbBookingRepository;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.*;

import static org.junit.jupiter.api.Assertions.*;

/**
 * Runs against a real DynamoDB endpoint:
 * {@code docker compose up -d dynamodb && DYNAMODB_TEST_ENDPOINT=http://localhost:8001 mvn test}
 */
@EnabledIfEnvironmentVariable(named = "DYNAMODB_TEST_ENDPOINT", matches = "http.+")
class DynamoDbBookingRepositoryTest extends BookingRepositoryContract {

    private final String table = "kohra-test-" + UUID.randomUUID();
    private final DynamoDbClient client = DynamoDbClient.builder()
            .endpointOverride(URI.create(System.getenv("DYNAMODB_TEST_ENDPOINT")))
            .region(Region.US_EAST_1)
            .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("local", "local")))
            .httpClient(UrlConnectionHttpClient.create())
            .build();

    @Override
    BookingRepository createRepository() {
        DynamoDbBookingRepository repository = newInstance();
        repository.createTableIfMissing();
        return repository;
    }

    private DynamoDbBookingRepository newInstance() {
        return new DynamoDbBookingRepository(client, table, HOST_TOKEN, clock, TTL);
    }

    @Test
    void stateAndIdempotencySurviveARestart() {
        AllocateSeatsRequest request = new AllocateSeatsRequest("idem-1", "G-LATE", "CAB-05", "11:00", 1);
        Allocation first = repo.allocateSeats(request);

        BookingRepository restarted = newInstance();
        assertEquals(2L, restarted.getStateSnapshot().stateVersion());
        assertEquals(first, restarted.allocateSeats(request));
        assertEquals(2L, restarted.getStateSnapshot().stateVersion());
    }

    @Test
    void separateInstancesNeverOversellACab() throws Exception {
        // Ten service instances race for the four free seats of CAB-05 left after one booking of two
        repo.allocateSeats(new AllocateSeatsRequest("seed", "G-SEED", "CAB-05", "11:00", 2));
        try (ExecutorService pool = Executors.newFixedThreadPool(10)) {
            List<Future<Boolean>> attempts = new ArrayList<>();
            for (int i = 0; i < 10; i++) {
                int n = i;
                attempts.add(pool.submit(() -> {
                    try {
                        newInstance().allocateSeats(new AllocateSeatsRequest("r-" + n, "G-R" + n, "CAB-05", "11:00", 1));
                        return true;
                    } catch (BookingException ex) {
                        assertEquals("CAPACITY_EXCEEDED", ex.getErrorCode());
                        return false;
                    }
                }));
            }
            int successes = 0;
            for (Future<Boolean> attempt : attempts) {
                successes += attempt.get(60, TimeUnit.SECONDS) ? 1 : 0;
            }
            assertEquals(4, successes);
        }
        assertEquals(6, repo.getStateSnapshot().cabOccupiedSeats().get("CAB-05"));
        assertEquals(6L, repo.getStateSnapshot().stateVersion());
    }

    @Test
    void reloadingSampleDataForgetsOldIdempotencyRecords() {
        repo.allocateSeats(new AllocateSeatsRequest("reused", "G-A", "CAB-05", "11:00", 1));
        repo.loadSampleData();
        repo.allocateSeats(new AllocateSeatsRequest("reused", "G-B", "CAB-05", "11:00", 1));
        assertEquals(1, repo.getStateSnapshot().cabOccupiedSeats().get("CAB-05"));
    }
}
