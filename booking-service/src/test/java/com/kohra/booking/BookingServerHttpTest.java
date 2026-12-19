package com.kohra.booking;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kohra.booking.http.BookingServer;
import com.kohra.booking.repository.LocalTransactionalBookingRepository;
import io.javalin.Javalin;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;

import static org.junit.jupiter.api.Assertions.*;

class BookingServerHttpTest {

    private static final String HOST_TOKEN = "test-host-token";
    private Javalin app;
    private int port;
    private final HttpClient http = HttpClient.newHttpClient();
    private final ObjectMapper mapper = new ObjectMapper();

    @BeforeEach
    void setUp() {
        LocalTransactionalBookingRepository repo = new LocalTransactionalBookingRepository(HOST_TOKEN);
        app = BookingServer.createApp(repo);
        app.start(0);
        port = app.port();
    }

    @AfterEach
    void tearDown() {
        if (app != null) {
            app.stop();
        }
    }

    @Test
    void loadsSampleDataAndServesStateAndAuditViaHttp() throws Exception {
        HttpResponse<String> health = http.send(
                HttpRequest.newBuilder(uri("/health")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, health.statusCode());

        HttpResponse<String> loadResp = http.send(
                HttpRequest.newBuilder(uri("/api/sample-data/load"))
                        .POST(HttpRequest.BodyPublishers.noBody())
                        .build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, loadResp.statusCode());
        JsonNode loaded = mapper.readTree(loadResp.body());
        assertEquals(1, loaded.get("stateVersion").asLong());
        assertEquals(10, loaded.get("guests").size());

        HttpResponse<String> auditResp = http.send(
                HttpRequest.newBuilder(uri("/api/audit")).GET().build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(200, auditResp.statusCode());
        assertTrue(mapper.readTree(auditResp.body()).size() >= 1);
    }

    @Test
    void returnsConflictStatusOnCapacityViolationOverHttp() throws Exception {
        http.send(HttpRequest.newBuilder(uri("/api/sample-data/load"))
                .POST(HttpRequest.BodyPublishers.noBody()).build(), HttpResponse.BodyHandlers.ofString());

        // CAB-02 has capacity 4, 2 occupied -> requesting 3 seats must return 409
        String body = """
                {"idempotencyKey":"http-cap-1","guestId":"G-OVER","cabId":"CAB-02","pickupTime":"09:00","seats":3}
                """;
        HttpResponse<String> resp = http.send(
                HttpRequest.newBuilder(uri("/api/bookings/allocate"))
                        .header("Content-Type", "application/json")
                        .POST(HttpRequest.BodyPublishers.ofString(body))
                        .build(),
                HttpResponse.BodyHandlers.ofString());
        assertEquals(409, resp.statusCode());
        JsonNode err = mapper.readTree(resp.body());
        assertEquals("CAPACITY_EXCEEDED", err.get("errorCode").asText());
    }

    private URI uri(String path) {
        return URI.create("http://localhost:" + port + path);
    }
}
