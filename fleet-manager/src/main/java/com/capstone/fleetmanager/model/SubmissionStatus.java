package com.capstone.fleetmanager.model;

/**
 * Authoritative cloud-side lifecycle states for a vehicle submission.
 *
 * Allowed progression:
 *   RECEIVED -> ACKNOWLEDGED -> PROCESSING_REQUESTED -> PROCESSING -> COMPLETED
 * Failure / degraded branches:
 *   PROCESSING_REQUESTED | ACKNOWLEDGED -> DEPENDENCY_UNAVAILABLE (retryable)
 *   PROCESSING_REQUESTED | PROCESSING   -> FAILED (retryable or terminal)
 */
public enum SubmissionStatus {
    RECEIVED,
    ACKNOWLEDGED,
    PENDING_PROCESSING,
    PROCESSING_REQUESTED,
    PROCESSING,
    COMPLETED,
    FAILED,
    DEPENDENCY_UNAVAILABLE;

    public boolean isTerminal() {
        return this == COMPLETED;
    }

    public boolean isIncomplete() {
        return this == RECEIVED
                || this == ACKNOWLEDGED
                || this == PENDING_PROCESSING
                || this == PROCESSING_REQUESTED
                || this == PROCESSING
                || this == DEPENDENCY_UNAVAILABLE;
    }
}
