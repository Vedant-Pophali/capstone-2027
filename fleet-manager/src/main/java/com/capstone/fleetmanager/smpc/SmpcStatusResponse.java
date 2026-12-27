package com.capstone.fleetmanager.smpc;

/**
 * Status response returned when polling the SMPC component for a submitted job.
 * `status` values: PENDING | PROCESSING | COMPLETED | FAILED | UNKNOWN
 */
public record SmpcStatusResponse(
    String smpcJobId,
    String submissionId,
    String status,
    String resultRef,
    String errorCode,
    String errorMessage,
    boolean retryable
) {}
