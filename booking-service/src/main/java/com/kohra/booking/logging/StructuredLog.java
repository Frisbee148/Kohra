package com.kohra.booking.logging;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;

import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * One JSON object per line on stdout, which CloudWatch Logs indexes as-is.
 * Only identifiers and outcomes are accepted: audit messages and actors can contain guest or host
 * names, so there is deliberately no way to pass them in.
 */
public final class StructuredLog {

    private static final ObjectMapper MAPPER = new ObjectMapper();

    private StructuredLog() {}

    public static void info(String event, String eventId, String proposalId, long stateVersion, String outcome) {
        Map<String, Object> fields = base("INFO", event);
        putIfPresent(fields, "eventId", eventId);
        putIfPresent(fields, "proposalId", proposalId);
        fields.put("stateVersion", stateVersion);
        putIfPresent(fields, "outcome", outcome);
        write(fields);
    }

    public static void request(String method, String path, int status, String correlationId) {
        Map<String, Object> fields = base(status >= 500 ? "ERROR" : "INFO", "HTTP_REQUEST");
        fields.put("method", method);
        fields.put("path", path);
        fields.put("status", status);
        putIfPresent(fields, "correlationId", correlationId);
        write(fields);
    }

    public static void error(String event, Throwable error) {
        Map<String, Object> fields = base("ERROR", event);
        fields.put("errorType", error.getClass().getName());
        write(fields);
    }

    private static Map<String, Object> base(String level, String event) {
        Map<String, Object> fields = new LinkedHashMap<>();
        fields.put("timestamp", Instant.now().toString());
        fields.put("level", level);
        fields.put("service", "kohra-booking-service");
        fields.put("event", event);
        return fields;
    }

    private static void putIfPresent(Map<String, Object> fields, String key, String value) {
        if (value != null && !value.isBlank()) {
            fields.put(key, value);
        }
    }

    private static void write(Map<String, Object> fields) {
        try {
            System.out.println(MAPPER.writeValueAsString(fields));
        } catch (JsonProcessingException e) {
            System.out.println("{\"level\":\"ERROR\",\"event\":\"LOG_SERIALIZATION_FAILED\"}");
        }
    }
}
