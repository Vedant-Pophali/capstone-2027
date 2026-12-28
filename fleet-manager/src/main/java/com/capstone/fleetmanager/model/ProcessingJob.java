package com.capstone.fleetmanager.model;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * Persistent record of a background processing job coordinating eligible
 * vehicle submissions through Flower FL execution and model artifact storage.
 */
@Entity
@Table(name = "processing_jobs", indexes = {
    @Index(name = "idx_jobs_status", columnList = "status"),
    @Index(name = "idx_jobs_round", columnList = "roundId")
})
public class ProcessingJob {

    @Id
    @Column(nullable = false, length = 128)
    private String jobId;

    @Column(nullable = false, unique = true, length = 160)
    private String idempotencyKey;

    @Column(nullable = false)
    private int roundId = 0;

    @Column(nullable = false, columnDefinition = "TEXT")
    private String submissionIdsJson;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 40)
    private JobStatus status = JobStatus.QUEUED;

    @Column(nullable = false)
    private int attemptCount = 0;

    @Column(nullable = false)
    private int maxRetries = 3;

    @Column(length = 128)
    private String flJobId;

    @Column(length = 128)
    private String modelVersionId;

    @Column(length = 128)
    private String artifactId;

    @Column(nullable = false)
    private long durationMs = 0L;

    @Column(length = 64)
    private String errorCode;

    @Column(length = 512)
    private String errorMessage;

    @Column(nullable = false)
    private boolean retryable = false;

    @Column(nullable = false)
    private Instant createdAt;

    private Instant startedAt;
    private Instant completedAt;

    @Column(nullable = false)
    private Instant updatedAt;

    public ProcessingJob() {}

    @PrePersist
    public void onCreate() {
        Instant now = Instant.now();
        if (this.createdAt == null) this.createdAt = now;
        this.updatedAt = now;
    }

    @PreUpdate
    public void onUpdate() {
        this.updatedAt = Instant.now();
    }

    public String getJobId() { return jobId; }
    public void setJobId(String jobId) { this.jobId = jobId; }

    public String getIdempotencyKey() { return idempotencyKey; }
    public void setIdempotencyKey(String idempotencyKey) { this.idempotencyKey = idempotencyKey; }

    public int getRoundId() { return roundId; }
    public void setRoundId(int roundId) { this.roundId = roundId; }

    public String getSubmissionIdsJson() { return submissionIdsJson; }
    public void setSubmissionIdsJson(String submissionIdsJson) { this.submissionIdsJson = submissionIdsJson; }

    public JobStatus getStatus() { return status; }
    public void setStatus(JobStatus status) { this.status = status; }

    public int getAttemptCount() { return attemptCount; }
    public void setAttemptCount(int attemptCount) { this.attemptCount = attemptCount; }

    public int getMaxRetries() { return maxRetries; }
    public void setMaxRetries(int maxRetries) { this.maxRetries = maxRetries; }

    public String getFlJobId() { return flJobId; }
    public void setFlJobId(String flJobId) { this.flJobId = flJobId; }

    public String getModelVersionId() { return modelVersionId; }
    public void setModelVersionId(String modelVersionId) { this.modelVersionId = modelVersionId; }

    public String getArtifactId() { return artifactId; }
    public void setArtifactId(String artifactId) { this.artifactId = artifactId; }

    public long getDurationMs() { return durationMs; }
    public void setDurationMs(long durationMs) { this.durationMs = durationMs; }

    public String getErrorCode() { return errorCode; }
    public void setErrorCode(String errorCode) { this.errorCode = errorCode; }

    public String getErrorMessage() { return errorMessage; }
    public void setErrorMessage(String errorMessage) { this.errorMessage = errorMessage; }

    public boolean isRetryable() { return retryable; }
    public void setRetryable(boolean retryable) { this.retryable = retryable; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }

    public Instant getStartedAt() { return startedAt; }
    public void setStartedAt(Instant startedAt) { this.startedAt = startedAt; }

    public Instant getCompletedAt() { return completedAt; }
    public void setCompletedAt(Instant completedAt) { this.completedAt = completedAt; }

    public Instant getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(Instant updatedAt) { this.updatedAt = updatedAt; }
}
