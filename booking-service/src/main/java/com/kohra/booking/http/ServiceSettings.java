package com.kohra.booking.http;

import com.kohra.booking.repository.LocalTransactionalBookingRepository;

import java.util.Arrays;
import java.util.List;
import java.util.Map;

/**
 * Environment-driven settings. With KOHRA_ENV=production the service refuses to start on development
 * defaults instead of silently running unprotected.
 */
public record ServiceSettings(Map<String, String> env) {

    public static ServiceSettings fromEnvironment() {
        ServiceSettings settings = new ServiceSettings(System.getenv());
        settings.requireSafeProductionValues();
        return settings;
    }

    public String get(String name, String fallback) {
        String value = env.get(name);
        return value == null || value.isBlank() ? fallback : value.trim();
    }

    public boolean production() {
        return "production".equalsIgnoreCase(get("KOHRA_ENV", "local"));
    }

    public String hostToken() {
        return get("KOHRA_HOST_TOKEN", LocalTransactionalBookingRepository.DEFAULT_HOST_TOKEN);
    }

    /** Shared secret every /api caller must present; empty disables the check (local development only). */
    public String serviceToken() {
        return get("KOHRA_SERVICE_TOKEN", "");
    }

    public List<String> allowedOrigins() {
        return Arrays.stream(get("KOHRA_ALLOWED_ORIGINS", "").split(","))
                .map(String::trim).filter(s -> !s.isEmpty()).toList();
    }

    public void requireSafeProductionValues() {
        if (!production()) {
            return;
        }
        if (LocalTransactionalBookingRepository.DEFAULT_HOST_TOKEN.equals(hostToken())) {
            throw new IllegalStateException("KOHRA_HOST_TOKEN must be set to a private value in production");
        }
        if (serviceToken().isEmpty()) {
            throw new IllegalStateException("KOHRA_SERVICE_TOKEN must be set in production");
        }
    }
}
