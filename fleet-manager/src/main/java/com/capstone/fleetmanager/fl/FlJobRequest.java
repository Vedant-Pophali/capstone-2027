package com.capstone.fleetmanager.fl;

import java.util.List;
import java.util.Map;

/**
 * Application-level request initiating an asynchronous Flower FL execution job.
 * Supports `strategy` = "SecAggPlus" (default) or "MultiKrum" (preserved BFT baseline).
 */
public record FlJobRequest(
    String jobId,
    int roundId,
    int numRounds,
    int minClients,
    String parentVersionId,
    List<String> submissionIds,
    String strategy,
    Map<String, Object> secAggConfig
) {}
