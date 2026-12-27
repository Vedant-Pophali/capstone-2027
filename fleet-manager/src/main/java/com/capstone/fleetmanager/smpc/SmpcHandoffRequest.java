package com.capstone.fleetmanager.smpc;

/**
 * Application-level handoff request sent across the boundary to the
 * independently owned SMPC processing component.
 *
 * Intentionally excludes SMPC protocol and cryptographic internals.
 */
public record SmpcHandoffRequest(
    String submissionId,
    String correlationId,
    String vehicleId,
    String payloadId,
    String payloadType,
    String recipientId,
    int roundId,
    String modelSchemaHash,
    String payloadDigest,
    long payloadSizeBytes
) {}
