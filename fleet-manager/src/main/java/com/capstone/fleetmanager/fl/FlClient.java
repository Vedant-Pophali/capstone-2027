package com.capstone.fleetmanager.fl;

/**
 * Clean application-level contract between Fleet Manager orchestration and
 * the standalone Python Flower FL runner service (`src/fl_service/`).
 */
public interface FlClient {
    FlJobResponse startJob(FlJobRequest request);
    FlStatusResponse getJobStatus(String flJobId);
    byte[] downloadArtifact(String flJobId);
    FlHealthStatus checkHealth();
}
