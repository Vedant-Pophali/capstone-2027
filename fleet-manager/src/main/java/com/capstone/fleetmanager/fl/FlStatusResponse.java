package com.capstone.fleetmanager.fl;

/**
 * Live status and result metadata returned by the FL service for an execution job.
 */
public record FlStatusResponse(
    String flJobId,
    String jobId,
    String status,
    long durationMs,
    Integer exitCode,
    String artifactFilename,
    String artifactSha256,
    Long artifactSizeBytes,
    String schemaHash,
    String metricsJson,
    String errorCode,
    String errorMessage,
    boolean retryable
) {}
