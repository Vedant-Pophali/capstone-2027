package com.capstone.fleetmanager.smpc;

/**
 * Raised when the independently owned SMPC component cannot be reached or times out.
 */
public class SmpcUnavailableException extends RuntimeException {
    private final String errorCode;

    public SmpcUnavailableException(String message) {
        super(message);
        this.errorCode = "SMPC_UNAVAILABLE";
    }

    public SmpcUnavailableException(String errorCode, String message, Throwable cause) {
        super(message, cause);
        this.errorCode = errorCode;
    }

    public String getErrorCode() {
        return errorCode;
    }
}
