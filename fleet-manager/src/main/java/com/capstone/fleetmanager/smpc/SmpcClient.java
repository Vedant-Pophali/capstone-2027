package com.capstone.fleetmanager.smpc;

/**
 * Clean application-level contract between Fleet Manager and the independently owned
 * SMPC processing component. No SMPC protocol internals leak past this interface.
 */
public interface SmpcClient {
    SmpcHandoffResponse submitForProcessing(SmpcHandoffRequest request);
    SmpcStatusResponse getProcessingStatus(String smpcJobId, String submissionId);
    SmpcHealthStatus checkHealth();
}
