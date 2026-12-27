package com.capstone.fleetmanager.smpc;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

/**
 * SUBSTITUTE implementation of SmpcClient for local integration development and testing
 * when the independently owned SMPC component is unavailable.
 *
 * NOTE: This class does NOT perform SMPC cryptography or secret sharing.
 * Behavior can be controlled via `smpc.stub-behavior`:
 *   ACCEPT_AND_COMPLETE | ACCEPT_DELAYED | UNAVAILABLE | FAIL
 */
@Component
@ConditionalOnProperty(name = "smpc.mode", havingValue = "stub", matchIfMissing = true)
public class StubSmpcClient implements SmpcClient {

    private static final Logger log = LoggerFactory.getLogger(StubSmpcClient.class);

    private final String behavior;
    private final Map<String, SmpcStatusResponse> jobs = new ConcurrentHashMap<>();

    public StubSmpcClient(@Value("${smpc.stub-behavior:ACCEPT_DELAYED}") String behavior) {
        this.behavior = behavior.toUpperCase();
        log.info("[SMPC-SUBSTITUTE] StubSmpcClient active (behavior={}). Not a real SMPC implementation.", this.behavior);
    }

    @Override
    public SmpcHandoffResponse submitForProcessing(SmpcHandoffRequest request) {
        if ("UNAVAILABLE".equals(behavior)) {
            throw new SmpcUnavailableException("SMPC substitute configured as UNAVAILABLE.");
        }
        String jobId = "smpc-stub-" + request.submissionId();
        if ("FAIL".equals(behavior)) {
            SmpcStatusResponse failed = new SmpcStatusResponse(
                    jobId, request.submissionId(), "FAILED", null,
                    "SUBSTITUTE_PROCESSING_ERROR", "Controlled substitute failure", true);
            jobs.put(jobId, failed);
            return new SmpcHandoffResponse(jobId, request.submissionId(), "FAILED", null,
                    "SUBSTITUTE_PROCESSING_ERROR", "Controlled substitute failure", true);
        }
        if ("ACCEPT_AND_COMPLETE".equals(behavior)) {
            String resultRef = "stub-result://" + request.roundId() + "/" + request.submissionId();
            jobs.put(jobId, new SmpcStatusResponse(
                    jobId, request.submissionId(), "COMPLETED", resultRef, null, null, false));
            return new SmpcHandoffResponse(jobId, request.submissionId(), "COMPLETED", resultRef, null, null, false);
        }
        // Default: ACCEPT_DELAYED — acknowledges handoff without falsely marking COMPLETED
        jobs.put(jobId, new SmpcStatusResponse(
                jobId, request.submissionId(), "PROCESSING", null, null, null, false));
        return new SmpcHandoffResponse(jobId, request.submissionId(), "ACCEPTED", null, null, null, false);
    }

    @Override
    public SmpcStatusResponse getProcessingStatus(String smpcJobId, String submissionId) {
        if ("UNAVAILABLE".equals(behavior)) {
            throw new SmpcUnavailableException("SMPC substitute configured as UNAVAILABLE.");
        }
        SmpcStatusResponse existing = jobs.get(smpcJobId);
        if (existing == null) {
            return new SmpcStatusResponse(smpcJobId, submissionId, "UNKNOWN", null,
                    "JOB_NOT_FOUND", "No stub job recorded for " + smpcJobId, false);
        }
        return existing;
    }

    @Override
    public SmpcHealthStatus checkHealth() {
        boolean available = !"UNAVAILABLE".equals(behavior);
        return new SmpcHealthStatus(available, "stub",
                "Controlled SMPC substitute (behavior=" + behavior + "). Not the real SMPC component.");
    }
}
