package com.kohra.booking;

import com.kohra.booking.http.BookingServer;
import com.kohra.booking.repository.LocalTransactionalBookingRepository;
import io.javalin.Javalin;

public class BookingApplication {
    public static void main(String[] args) {
        int port = Integer.parseInt(System.getenv().getOrDefault("BOOKING_PORT", "8080"));
        LocalTransactionalBookingRepository repository = new LocalTransactionalBookingRepository();
        // Auto-load simulated wedding data on boot so dashboard has an immediate working baseline
        if ("true".equalsIgnoreCase(System.getenv().getOrDefault("AUTO_LOAD_SAMPLE_DATA", "true"))) {
            repository.loadSampleData();
        }
        Javalin app = BookingServer.createApp(repository);
        app.start(port);
    }
}
