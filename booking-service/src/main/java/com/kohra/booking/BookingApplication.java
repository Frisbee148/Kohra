package com.kohra.booking;

import com.kohra.booking.http.BookingServer;
import com.kohra.booking.http.ServiceSettings;
import com.kohra.booking.logging.StructuredLog;
import com.kohra.booking.repository.BookingRepository;
import com.kohra.booking.repository.RepositoryFactory;

import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public class BookingApplication {

    private static final long EXPIRY_SWEEP_SECONDS = 30;

    public static void main(String[] args) {
        ServiceSettings settings = ServiceSettings.fromEnvironment();
        BookingRepository repository = RepositoryFactory.fromSettings(settings);
        startExpirySweep(repository);
        BookingServer.createApp(repository, settings).start(Integer.parseInt(settings.get("BOOKING_PORT", "8080")));
    }

    /** Expiry is enforced on approve/commit regardless; the sweep records it promptly for the audit trail. */
    private static void startExpirySweep(BookingRepository repository) {
        ScheduledExecutorService sweeper = Executors.newSingleThreadScheduledExecutor(runnable -> {
            Thread thread = new Thread(runnable, "proposal-expiry-sweep");
            thread.setDaemon(true);
            return thread;
        });
        sweeper.scheduleWithFixedDelay(() -> {
            try {
                repository.expireOverdueProposals();
            } catch (RuntimeException ex) {
                StructuredLog.error("EXPIRY_SWEEP_FAILED", ex);
            }
        }, EXPIRY_SWEEP_SECONDS, EXPIRY_SWEEP_SECONDS, TimeUnit.SECONDS);
    }
}
