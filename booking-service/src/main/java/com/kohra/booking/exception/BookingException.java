package com.kohra.booking.exception;

public class BookingException extends RuntimeException {
    private final String errorCode;
    private final int httpStatus;

    public BookingException(String errorCode, int httpStatus, String message) {
        super(message);
        this.errorCode = errorCode;
        this.httpStatus = httpStatus;
    }

    public String getErrorCode() {
        return errorCode;
    }

    public int getHttpStatus() {
        return httpStatus;
    }
}
