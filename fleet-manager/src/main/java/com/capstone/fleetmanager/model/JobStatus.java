package com.capstone.fleetmanager.model;

/**
 * Lifecycle states for cloud-coordinated asynchronous FL processing jobs.
 */
public enum JobStatus {
    QUEUED,
    RUNNING,
    COMPLETED,
    FAILED,
    INTERRUPTED,
    RETRY_PENDING,
    DEPENDENCY_UNAVAILABLE;

    public boolean isTerminal() {
        return this == COMPLETED;
    }

    public boolean isIncomplete() {
        return this != COMPLETED && this != FAILED;
    }
}
