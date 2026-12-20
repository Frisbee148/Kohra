package com.kohra.booking;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kohra.booking.http.BookingServer;
import com.kohra.booking.http.ServiceSettings;
import com.kohra.booking.lambda.BookingLambdaHandler;
import com.kohra.booking.repository.LocalTransactionalBookingRepository;
import io.javalin.Javalin;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.util.Map;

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

    @Test
    void rejectsApiCallsWithoutServiceTokenWhenOneIsConfigured() throws Exception {
        app.stop();
        app = BookingServer.createApp(new LocalTransactionalBookingRepository(HOST_TOKEN),
                new ServiceSettings(Map.of("KOHRA_SERVICE_TOKEN", "s3cret")));
        app.start(0);
        port = app.port();

        assertEquals(200, get("/health", null).statusCode());
        assertEquals(401, get("/api/state", null).statusCode());
        assertEquals(401, get("/api/state", "wrong").statusCode());
        assertEquals(200, get("/api/state", "s3cret").statusCode());
    }

    @Test
    void productionRefusesDevelopmentDefaults() {
        assertThrows(IllegalStateException.class, () ->
                new ServiceSettings(Map.of("KOHRA_ENV", "production")).requireSafeProductionValues());
        assertThrows(IllegalStateException.class, () -> new ServiceSettings(Map.of(
                "KOHRA_ENV", "production", "KOHRA_HOST_TOKEN", "private")).requireSafeProductionValues());
        new ServiceSettings(Map.of("KOHRA_ENV", "production", "KOHRA_HOST_TOKEN", "private",
                "KOHRA_SERVICE_TOKEN", "s3cret")).requireSafeProductionValues();
    }

    @Test
    void taskTokenNeverAppearsInProposalResponses() throws Exception {
        String proposal = """
                {"proposalId":"PROP-HTTP","sourceStateVersion":0,"status":"AWAITING_APPROVAL","trainId":"TR-12002"}
                """;
        assertEquals(201, send("POST", "/api/proposals", proposal).statusCode());
        assertEquals(204, send("PUT", "/api/proposals/PROP-HTTP/task-token", "{\"taskToken\":\"sfn-secret\"}").statusCode());

        assertFalse(get("/api/proposals", null).body().contains("sfn-secret"));
        assertFalse(get("/api/state", null).body().contains("sfn-secret"));
        assertTrue(get("/api/proposals/PROP-HTTP/task-token", null).body().contains("sfn-secret"));
        assertNotNull(mapper.readTree(get("/api/proposals/PROP-HTTP", null).body()).get("expiresAt"));
    }

    @Test
    void lambdaHandlerServesTheSameApi() throws Exception {
        String event = """
                {"rawPath":"/api/sample-data/load","requestContext":{"http":{"method":"POST"}},
                 "headers":{"Content-Type":"application/json","Host":"ignored"},"isBase64Encoded":false}
                """;
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        new BookingLambdaHandler(port).handleRequest(
                new ByteArrayInputStream(event.getBytes(StandardCharsets.UTF_8)), out, null);

        JsonNode response = mapper.readTree(out.toByteArray());
        assertEquals(200, response.get("statusCode").asInt());
        assertEquals(1, mapper.readTree(response.get("body").asText()).get("stateVersion").asLong());
    }

    private HttpResponse<String> get(String path, String serviceToken) throws Exception {
        HttpRequest.Builder request = HttpRequest.newBuilder(uri(path)).GET();
        if (serviceToken != null) {
            request.header(BookingServer.SERVICE_TOKEN_HEADER, serviceToken);
        }
        return http.send(request.build(), HttpResponse.BodyHandlers.ofString());
    }

    private HttpResponse<String> send(String method, String path, String json) throws Exception {
        return http.send(HttpRequest.newBuilder(uri(path)).header("Content-Type", "application/json")
                .method(method, HttpRequest.BodyPublishers.ofString(json)).build(), HttpResponse.BodyHandlers.ofString());
    }

    private URI uri(String path) {
        return URI.create("http://localhost:" + port + path);
    }
}
