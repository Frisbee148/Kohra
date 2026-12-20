package com.kohra.booking.repository;

import com.kohra.booking.http.ServiceSettings;
import software.amazon.awssdk.auth.credentials.AwsBasicCredentials;
import software.amazon.awssdk.auth.credentials.StaticCredentialsProvider;
import software.amazon.awssdk.http.urlconnection.UrlConnectionHttpClient;
import software.amazon.awssdk.regions.Region;
import software.amazon.awssdk.services.dynamodb.DynamoDbClient;
import software.amazon.awssdk.services.dynamodb.DynamoDbClientBuilder;

import java.net.URI;

/** Chooses the storage backend from STORAGE_BACKEND (local | dynamodb). */
public final class RepositoryFactory {

    public static final String DEFAULT_TABLE = "kohra-booking-state";

    private RepositoryFactory() {}

    public static BookingRepository fromSettings(ServiceSettings settings) {
        BookingRepository repository = switch (settings.get("STORAGE_BACKEND", "local").toLowerCase()) {
            case "local" -> new LocalTransactionalBookingRepository(settings.hostToken());
            case "dynamodb" -> dynamoDb(settings);
            default -> throw new IllegalArgumentException("STORAGE_BACKEND must be 'local' or 'dynamodb'");
        };
        // Only ever seed an empty store: a restart must not wipe persisted bookings
        boolean seed = Boolean.parseBoolean(settings.get("AUTO_LOAD_SAMPLE_DATA", "true"));
        if (seed && repository.getStateSnapshot().stateVersion() == 0L) {
            repository.loadSampleData();
        }
        return repository;
    }

    private static BookingRepository dynamoDb(ServiceSettings settings) {
        DynamoDbClientBuilder builder = DynamoDbClient.builder().httpClient(UrlConnectionHttpClient.create());
        String endpoint = settings.get("DYNAMODB_ENDPOINT", "");
        if (!endpoint.isBlank()) {
            // DynamoDB Local accepts any region and credentials but the SDK insists on having some
            builder.endpointOverride(URI.create(endpoint))
                    .region(Region.of(settings.get("AWS_REGION", "us-east-1")))
                    .credentialsProvider(StaticCredentialsProvider.create(AwsBasicCredentials.create("local", "local")));
        }
        DynamoDbBookingRepository repository = new DynamoDbBookingRepository(
                builder.build(), settings.get("DYNAMODB_TABLE", DEFAULT_TABLE), settings.hostToken());
        if (!endpoint.isBlank()) {
            repository.createTableIfMissing();
        }
        return repository;
    }
}
