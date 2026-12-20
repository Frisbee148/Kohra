package com.kohra.booking;

import com.kohra.booking.repository.BookingRepository;
import com.kohra.booking.repository.LocalTransactionalBookingRepository;

class LocalBookingRepositoryTest extends BookingRepositoryContract {
    @Override
    BookingRepository createRepository() {
        return new LocalTransactionalBookingRepository(HOST_TOKEN, clock, TTL);
    }
}
