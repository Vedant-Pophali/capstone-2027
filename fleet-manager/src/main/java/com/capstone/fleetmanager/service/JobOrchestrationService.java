package com.capstone.fleetmanager.service;

import com.capstone.fleetmanager.fl.*;
import com.capstone.fleetmanager.model.*;
import com.capstone.fleetmanager.repository.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;

/**
 * Lightweight in-process background job orchestrator coordinating eligible submissions
 * through the Flower FL runner service, storing resulting artifacts and model lineage.
 */
@Service
public class JobOrchestrationService {

    private static final Logger log = LoggerFactory.getLogger(JobOrchestrationService.class);
    private static final List<JobStatus> INCOMPLETE_JOB_STATUSES = List.of(
            JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.INTERRUPTED,
            JobStatus.RETRY_PENDING, JobStatus.DEPENDENCY_UNAVAILABLE
    );

    private final ProcessingJobRepository jobRepository;
    private final JobEventRepository jobEventRepository;
    private final ModelVersionRepository modelVersionRepository;
    private final SubmissionRepository submissionRepository;
    private final ArtifactStorageService artifactStorageService;
    private final FlClient flClient;
    private final ObjectMapper objectMapper;
    private final ExecutorService executor;
    private final boolean recoverOnStartup;
    private final int defaultNumRounds;
    private final int defaultMinClients;
    private final String defaultStrategy;
    private final int secAggNumShares;
    private final int secAggThreshold;

    public JobOrchestrationService(
            ProcessingJobRepository jobRepository,
            JobEventRepository jobEventRepository,
            ModelVersionRepository modelVersionRepository,
            SubmissionRepository submissionRepository,
            ArtifactStorageService artifactStorageService,
            FlClient flClient,
            ObjectMapper objectMapper,
            @Value("${jobs.recover-on-startup:true}") boolean recoverOnStartup,
            @Value("${fl.default-num-rounds:1}") int defaultNumRounds,
            @Value("${fl.default-min-clients:3}") int defaultMinClients,
            @Value("${fl.default-strategy:SecAggPlus}") String defaultStrategy,
            @Value("${fl.secagg.num-shares:3}") int secAggNumShares,
            @Value("${fl.secagg.reconstruction-threshold:2}") int secAggThreshold) {
        this.jobRepository = jobRepository;
        this.jobEventRepository = jobEventRepository;
        this.modelVersionRepository = modelVersionRepository;
        this.submissionRepository = submissionRepository;
        this.artifactStorageService = artifactStorageService;
        this.flClient = flClient;
        this.objectMapper = objectMapper;
        this.recoverOnStartup = recoverOnStartup;
        this.defaultNumRounds = defaultNumRounds;
        this.defaultMinClients = defaultMinClients;
        this.defaultStrategy = defaultStrategy;
        this.secAggNumShares = secAggNumShares;
        this.secAggThreshold = secAggThreshold;
        this.executor = Executors.newFixedThreadPool(2, r -> {
            Thread t = new Thread(r, "fl-job-orchestrator");
            t.setDaemon(true);
            return t;
        });
    }

    @PreDestroy
    public void shutdown() {
        executor.shutdownNow();
    }

    @EventListener(ApplicationReadyEvent.class)
    public void onStartupRecover() {
        if (!recoverOnStartup) return;
        try {
            artifactStorageService.cleanupOrphanedTempFiles(300);
            Map<String, Object> summary = recoverIncompleteJobs();
            log.info("[JobOrch] Startup recovery summary: {}", summary);
        } catch (Exception ex) {
            log.warn("[JobOrch] Startup recovery error: {}", ex.getMessage());
        }
    }

    /**
     * Create (or idempotently return) a processing job from eligible submission IDs.
     * Execution runs asynchronously outside the caller's HTTP request thread.
     */
    @Transactional
    public Map<String, Object> createJob(
            List<String> submissionIds,
            int roundId,
            String idempotencyKey,
            String parentVersionId,
            Integer numRounds,
            Integer minClients,
            boolean dispatchAsync) {
        if (submissionIds == null || submissionIds.isEmpty()) {
            throw new IllegalArgumentException("At least one submissionId is required to create a processing job.");
        }

        List<String> sortedIds = submissionIds.stream().distinct().sorted().toList();
        String key = (idempotencyKey != null && !idempotencyKey.isBlank())
                ? idempotencyKey.trim()
                : "round-" + roundId + ":" + String.join(",", sortedIds);

        Optional<ProcessingJob> existing = jobRepository.findByIdempotencyKey(key);
        if (existing.isPresent()) {
            log.info("[JobOrch] Duplicate job creation prevented for idempotencyKey={} (jobId={})",
                    key, existing.get().getJobId());
            return toResponse(existing.get(), true);
        }

        // Validate every referenced submission exists
        for (String sid : sortedIds) {
            if (!submissionRepository.existsById(sid)) {
                throw new IllegalArgumentException("Referenced submission does not exist: " + sid);
            }
        }

        String jobId = "job-" + UUID.randomUUID();
        ProcessingJob job = new ProcessingJob();
        job.setJobId(jobId);
        job.setIdempotencyKey(key);
        job.setRoundId(roundId);
        job.setSubmissionIdsJson(toJson(sortedIds));
        job.setStatus(JobStatus.QUEUED);
        job.setCreatedAt(Instant.now());
        jobRepository.save(job);
        recordEvent(jobId, null, JobStatus.QUEUED.name(), "job-orchestrator",
                "Job queued for round=" + roundId + " submissions=" + sortedIds);

        int rounds = (numRounds != null && numRounds > 0) ? numRounds : defaultNumRounds;
        int clients = (minClients != null && minClients > 0) ? minClients : defaultMinClients;
        if (dispatchAsync) {
            executor.submit(() -> executeJob(jobId, parentVersionId, rounds, clients));
        }
        return toResponse(job, false);
    }

    /**
     * Initiate or continue a single job against the Flower FL service boundary.
     */
    public Map<String, Object> executeJob(String jobId, String parentVersionId, int numRounds, int minClients) {
        ProcessingJob job = jobRepository.findById(jobId)
                .orElseThrow(() -> new IllegalArgumentException("Job not found: " + jobId));
        if (job.getStatus() == JobStatus.COMPLETED) {
            return toResponse(job, false);
        }

        List<String> submissionIds = parseSubmissionIds(job.getSubmissionIdsJson());
        job.setAttemptCount(job.getAttemptCount() + 1);
        job.setStartedAt(Instant.now());
        transition(job, JobStatus.RUNNING, "job-orchestrator",
                "Dispatching to FL service (attempt " + job.getAttemptCount() + ")");

        try {
            Map<String, Object> secAggConfig = "SecAggPlus".equals(defaultStrategy)
                    ? Map.of("numShares", secAggNumShares, "reconstructionThreshold", secAggThreshold)
                    : null;
            FlJobRequest req = new FlJobRequest(
                    job.getJobId(), job.getRoundId(), numRounds, minClients,
                    parentVersionId, submissionIds, defaultStrategy, secAggConfig
            );
            FlJobResponse started = flClient.startJob(req);
            job.setFlJobId(started.flJobId());
            jobRepository.save(job);
            recordEvent(jobId, JobStatus.RUNNING.name(), JobStatus.RUNNING.name(), "fl-service",
                    "Accepted by FL service (flJobId=" + started.flJobId() + ", status=" + started.status() + ")");
            return refreshJob(jobId, parentVersionId);
        } catch (FlUnavailableException ex) {
            job.setErrorCode(ex.getErrorCode());
            job.setErrorMessage(ex.getMessage());
            job.setRetryable(true);
            transition(job, JobStatus.DEPENDENCY_UNAVAILABLE, "fl-boundary", ex.getMessage());
            log.warn("[JobOrch] FL service unavailable for jobId={}: {}", jobId, ex.getMessage());
            return toResponse(job, false);
        }
    }

    public Map<String, Object> refreshJob(String jobId, String parentVersionId) {
        ProcessingJob job = jobRepository.findById(jobId)
                .orElseThrow(() -> new IllegalArgumentException("Job not found: " + jobId));
        if (job.getStatus() == JobStatus.COMPLETED || job.getFlJobId() == null) {
            return toResponse(job, false);
        }

        try {
            FlStatusResponse flStatus = flClient.getJobStatus(job.getFlJobId());
            String normalized = flStatus.status() == null ? "UNKNOWN" : flStatus.status().toUpperCase();

            switch (normalized) {
                case "COMPLETED" -> finalizeCompletedJob(job, flStatus, parentVersionId);
                case "FAILED" -> {
                    job.setErrorCode(flStatus.errorCode() != null ? flStatus.errorCode() : "FL_FAILED");
                    job.setErrorMessage(flStatus.errorMessage());
                    job.setRetryable(flStatus.retryable());
                    job.setDurationMs(flStatus.durationMs());
                    transition(job, JobStatus.FAILED, "fl-service", "FL execution failed: " + flStatus.errorMessage());
                }
                case "INTERRUPTED" -> {
                    job.setErrorCode("FL_INTERRUPTED");
                    job.setErrorMessage(flStatus.errorMessage());
                    job.setRetryable(true);
                    transition(job, JobStatus.INTERRUPTED, "fl-service", "FL execution interrupted");
                }
                default -> {
                    job.setDurationMs(flStatus.durationMs());
                    jobRepository.save(job);
                }
            }
        } catch (FlUnavailableException ex) {
            job.setErrorCode(ex.getErrorCode());
            job.setErrorMessage(ex.getMessage());
            job.setRetryable(true);
            transition(job, JobStatus.DEPENDENCY_UNAVAILABLE, "fl-boundary", ex.getMessage());
        }
        return toResponse(job, false);
    }

    private void finalizeCompletedJob(ProcessingJob job, FlStatusResponse flStatus, String parentVersionId) {
        String versionId = "model-r" + job.getRoundId() + "-" + job.getJobId().substring(0, Math.min(12, job.getJobId().length()));
        String artifactId = null;

        if (flStatus.artifactFilename() != null && !flStatus.artifactFilename().isBlank()) {
            byte[] artifactBytes = flClient.downloadArtifact(job.getFlJobId());
            ArtifactRecord art = artifactStorageService.storeArtifact(
                    job.getJobId(), versionId, flStatus.artifactFilename(),
                    "application/octet-stream", artifactBytes, flStatus.artifactSha256()
            );
            artifactId = art.getArtifactId();
        }

        ModelVersion mv = new ModelVersion();
        mv.setVersionId(versionId);
        mv.setJobId(job.getJobId());
        mv.setParentVersionId(parentVersionId);
        mv.setRoundId(job.getRoundId());
        mv.setStatus("READY");
        mv.setSchemaHash(flStatus.schemaHash());
        mv.setArtifactId(artifactId);
        mv.setMetricsJson(flStatus.metricsJson());
        mv.setConfigJson(toJson(Map.of(
                "strategy", defaultStrategy,
                "flJobId", job.getFlJobId(),
                "secAggNumShares", secAggNumShares,
                "secAggThreshold", secAggThreshold
        )));
        modelVersionRepository.save(mv);

        Instant now = Instant.now();
        long duration = flStatus.durationMs() > 0
                ? flStatus.durationMs()
                : (job.getStartedAt() != null ? Duration.between(job.getStartedAt(), now).toMillis() : 0L);

        job.setModelVersionId(versionId);
        job.setArtifactId(artifactId);
        job.setDurationMs(duration);
        job.setCompletedAt(now);
        job.setErrorCode(null);
        job.setErrorMessage(null);
        job.setRetryable(false);
        transition(job, JobStatus.COMPLETED, "job-orchestrator",
                "Model version " + versionId + " persisted (artifactId=" + artifactId + ")");
    }

    public Map<String, Object> recoverIncompleteJobs() {
        List<ProcessingJob> incomplete = jobRepository.findByStatusInOrderByCreatedAtAsc(INCOMPLETE_JOB_STATUSES);
        int polled = 0;
        int markedInterrupted = 0;
        int completed = 0;

        for (ProcessingJob job : incomplete) {
            if (job.getFlJobId() != null) {
                polled++;
                refreshJob(job.getJobId(), null);
                if (jobRepository.findById(job.getJobId()).map(ProcessingJob::getStatus).orElse(null) == JobStatus.COMPLETED) {
                    completed++;
                }
            } else if (job.getStatus() == JobStatus.RUNNING) {
                markedInterrupted++;
                job.setRetryable(true);
                job.setErrorCode("RESTART_INTERRUPTED");
                job.setErrorMessage("Job was RUNNING when service restarted without an active FL job ID.");
                transition(job, JobStatus.INTERRUPTED, "recovery", job.getErrorMessage());
            }
        }
        return Map.of(
                "inspected", incomplete.size(),
                "polled", polled,
                "markedInterrupted", markedInterrupted,
                "completed", completed
        );
    }

    public Map<String, Object> getJob(String jobId) {
        ProcessingJob job = jobRepository.findById(jobId)
                .orElseThrow(() -> new IllegalArgumentException("Job not found: " + jobId));
        return toResponse(job, false);
    }

    public List<Map<String, Object>> listJobs(String statusStr) {
        List<ProcessingJob> jobs = (statusStr != null && !statusStr.isBlank())
                ? jobRepository.findByStatusOrderByCreatedAtAsc(JobStatus.valueOf(statusStr.toUpperCase()))
                : jobRepository.findAllByOrderByCreatedAtDesc();
        return jobs.stream().map(j -> toResponse(j, false)).toList();
    }

    public List<JobEvent> getJobHistory(String jobId) {
        return jobEventRepository.findByJobIdOrderByIdAsc(jobId);
    }

    public FlHealthStatus checkFlHealth() {
        return flClient.checkHealth();
    }

    private void transition(ProcessingJob job, JobStatus to, String actor, String detail) {
        String from = job.getStatus() != null ? job.getStatus().name() : null;
        job.setStatus(to);
        jobRepository.save(job);
        recordEvent(job.getJobId(), from, to.name(), actor, detail);
    }

    private void recordEvent(String jobId, String from, String to, String actor, String detail) {
        jobEventRepository.save(new JobEvent(jobId, from, to, actor, detail));
    }

    private Map<String, Object> toResponse(ProcessingJob job, boolean duplicate) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("jobId", job.getJobId());
        map.put("idempotencyKey", job.getIdempotencyKey());
        map.put("duplicate", duplicate);
        map.put("roundId", job.getRoundId());
        map.put("submissionIds", parseSubmissionIds(job.getSubmissionIdsJson()));
        map.put("status", job.getStatus().name());
        map.put("attemptCount", job.getAttemptCount());
        map.put("maxRetries", job.getMaxRetries());
        map.put("flJobId", job.getFlJobId());
        map.put("modelVersionId", job.getModelVersionId());
        map.put("artifactId", job.getArtifactId());
        map.put("durationMs", job.getDurationMs());
        map.put("errorCode", job.getErrorCode());
        map.put("errorMessage", job.getErrorMessage());
        map.put("retryable", job.isRetryable());
        map.put("createdAt", job.getCreatedAt() != null ? job.getCreatedAt().toString() : null);
        map.put("startedAt", job.getStartedAt() != null ? job.getStartedAt().toString() : null);
        map.put("completedAt", job.getCompletedAt() != null ? job.getCompletedAt().toString() : null);
        map.put("updatedAt", job.getUpdatedAt() != null ? job.getUpdatedAt().toString() : null);
        return map;
    }

    private String toJson(Object obj) {
        try {
            return objectMapper.writeValueAsString(obj);
        } catch (Exception ex) {
            return "[]";
        }
    }

    @SuppressWarnings("unchecked")
    private List<String> parseSubmissionIds(String json) {
        try {
            return objectMapper.readValue(json, List.class);
        } catch (Exception ex) {
            return List.of();
        }
    }
}
