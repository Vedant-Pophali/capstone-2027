package com.capstone.fleetmanager.smpc;

/**
 * Health summary for the SMPC integration boundary.
 */
public record SmpcHealthStatus(
    boolean available,
    String mode,
    String message
) {}
