package com.capstone.fleetmanager.smpc;

/**
 * Application-level response returned when handing a submission to the SMPC component.
 * `status` values: ACCEPTED | PROCESSING | COMPLETED | FAILED
 */
public record SmpcHandoffResponse(
    String smpcJobId,
    String submissionId,
    String status,
    String resultRef,
    String errorCode,
    String errorMessage,
    boolean retryable
) {}
