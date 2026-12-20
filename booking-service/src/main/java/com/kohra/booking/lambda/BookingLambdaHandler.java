package com.kohra.booking.lambda;

import com.amazonaws.services.lambda.runtime.Context;
import com.amazonaws.services.lambda.runtime.RequestStreamHandler;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.kohra.booking.http.BookingServer;
import com.kohra.booking.http.ServiceSettings;
import com.kohra.booking.repository.RepositoryFactory;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.Base64;
import java.util.Map;
import java.util.Set;

/**
 * Runs the same HTTP application inside AWS Lambda. The server starts once on the loopback interface
 * (captured by SnapStart) and each API Gateway v2 event is replayed against it, so there is no second
 * set of routes to keep in step with {@link BookingServer}.
 */
public class BookingLambdaHandler implements RequestStreamHandler {

    private static final Set<String> FORWARDED_HEADERS =
            Set.of("content-type", BookingServer.SERVICE_TOKEN_HEADER.toLowerCase(), "x-correlation-id");

    private static final class Server {
        static final int PORT = start();

        private static int start() {
            ServiceSettings settings = ServiceSettings.fromEnvironment();
            return BookingServer.createApp(RepositoryFactory.fromSettings(settings), settings).start(0).port();
        }
    }

    private final ObjectMapper mapper = new ObjectMapper();
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(5)).build();
    private final int port;

    public BookingLambdaHandler() {
        this(Server.PORT);
    }

    public BookingLambdaHandler(int port) {
        this.port = port;
    }

    @Override
    public void handleRequest(InputStream input, OutputStream output, Context context) throws IOException {
        JsonNode event = mapper.readTree(input);
        String query = event.path("rawQueryString").asText("");
        URI uri = URI.create("http://localhost:" + port + event.path("rawPath").asText("/")
                + (query.isEmpty() ? "" : "?" + query));

        HttpRequest.Builder request = HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(25))
                .method(event.path("requestContext").path("http").path("method").asText("GET"), bodyOf(event));
        event.path("headers").fields().forEachRemaining(header -> {
            if (FORWARDED_HEADERS.contains(header.getKey().toLowerCase())) {
                request.header(header.getKey(), header.getValue().asText());
            }
        });

        try {
            HttpResponse<String> response = http.send(request.build(), HttpResponse.BodyHandlers.ofString());
            mapper.writeValue(output, Map.of(
                    "statusCode", response.statusCode(),
                    "headers", Map.of("content-type",
                            response.headers().firstValue("content-type").orElse("application/json")),
                    "body", response.body(),
                    "isBase64Encoded", false));
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new IOException("Interrupted while handling request", ex);
        }
    }

    private static HttpRequest.BodyPublisher bodyOf(JsonNode event) {
        String body = event.path("body").asText("");
        if (body.isEmpty()) {
            return HttpRequest.BodyPublishers.noBody();
        }
        byte[] bytes = event.path("isBase64Encoded").asBoolean(false)
                ? Base64.getDecoder().decode(body) : body.getBytes(StandardCharsets.UTF_8);
        return HttpRequest.BodyPublishers.ofByteArray(bytes);
    }
}
