package com.capstone.fleetmanager.fl;

/**
 * Response returned immediately by the FL service upon accepting a job.
 */
public record FlJobResponse(
    String flJobId,
    String jobId,
    String status,
    boolean duplicate,
    String errorCode,
    String errorMessage
) {}
