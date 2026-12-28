package com.capstone.fleetmanager.fl;

public class FlUnavailableException extends RuntimeException {
    private final String errorCode;

    public FlUnavailableException(String message) {
        super(message);
        this.errorCode = "FL_UNAVAILABLE";
    }

    public FlUnavailableException(String errorCode, String message, Throwable cause) {
        super(message, cause);
        this.errorCode = errorCode;
    }

    public String getErrorCode() {
        return errorCode;
    }
}
