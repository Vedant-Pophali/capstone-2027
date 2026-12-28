package com.capstone.fleetmanager.fl;

/**
 * Health & runtime capability snapshot for the FL service.
 */
public record FlHealthStatus(
    boolean available,
    String mode,
    boolean flwrAvailable,
    boolean torchAvailable,
    String message
) {}
