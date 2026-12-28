package com.capstone.fleetmanager.model;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * Persistent authoritative record of a vehicle submission on the cloud side.
 * Stored in SQLite (fleet.db) so records survive application restarts.
 * Deduplicated on unique `submissionId`.
 */
@Entity
@Table(name = "model_submissions", indexes = {
    @Index(name = "idx_submission_vehicle", columnList = "vehicleId"),
    @Index(name = "idx_submission_status", columnList = "status"),
    @Index(name = "idx_submission_correlation", columnList = "correlationId")
})
public class SubmissionRecord {

    @Id
    @Column(nullable = false, length = 128)
    private String submissionId;

    @Column(nullable = false, length = 128)
    private String correlationId;

    @Column(nullable = false, length = 64)
    private String vehicleId;

    @Column(nullable = false, length = 128)
    private String payloadId;

    @Column(nullable = false, length = 64)
    private String payloadType;

    @Column(nullable = false, length = 64)
    private String recipientId = "cloud_gateway";

    @Column(nullable = false)
    private int roundId = 0;

    @Column(length = 128)
    private String modelSchemaHash;

    @Column(length = 128)
    private String payloadDigest;

    @Column(nullable = false)
    private long payloadSizeBytes = 0;

    @Enumerated(EnumType.STRING)
    @Column(nullable = false, length = 40)
    private SubmissionStatus status = SubmissionStatus.RECEIVED;

    @Column(nullable = false)
    private int duplicateCount = 0;

    @Column(nullable = false)
    private int attemptCount = 0;

    @Column(length = 128)
    private String smpcJobId;

    @Column(length = 64)
    private String smpcStatus;

    @Column(length = 256)
    private String resultRef;

    @Column(length = 64)
    private String lastErrorCode;

    @Column(length = 512)
    private String lastErrorMessage;

    @Column(nullable = false)
    private boolean retryable = false;

    @Column(nullable = false)
    private Instant createdAt;

    private Instant acknowledgedAt;
    private Instant handoffAt;
    private Instant completedAt;

    @Column(nullable = false)
    private Instant updatedAt;

    public SubmissionRecord() {}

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

    public String getSubmissionId() { return submissionId; }
    public void setSubmissionId(String submissionId) { this.submissionId = submissionId; }

    public String getCorrelationId() { return correlationId; }
    public void setCorrelationId(String correlationId) { this.correlationId = correlationId; }

    public String getVehicleId() { return vehicleId; }
    public void setVehicleId(String vehicleId) { this.vehicleId = vehicleId; }

    public String getPayloadId() { return payloadId; }
    public void setPayloadId(String payloadId) { this.payloadId = payloadId; }

    public String getPayloadType() { return payloadType; }
    public void setPayloadType(String payloadType) { this.payloadType = payloadType; }

    public String getRecipientId() { return recipientId; }
    public void setRecipientId(String recipientId) { this.recipientId = recipientId; }

    public int getRoundId() { return roundId; }
    public void setRoundId(int roundId) { this.roundId = roundId; }

    public String getModelSchemaHash() { return modelSchemaHash; }
    public void setModelSchemaHash(String modelSchemaHash) { this.modelSchemaHash = modelSchemaHash; }

    public String getPayloadDigest() { return payloadDigest; }
    public void setPayloadDigest(String payloadDigest) { this.payloadDigest = payloadDigest; }

    public long getPayloadSizeBytes() { return payloadSizeBytes; }
    public void setPayloadSizeBytes(long payloadSizeBytes) { this.payloadSizeBytes = payloadSizeBytes; }

    public SubmissionStatus getStatus() { return status; }
    public void setStatus(SubmissionStatus status) { this.status = status; }

    public int getDuplicateCount() { return duplicateCount; }
    public void setDuplicateCount(int duplicateCount) { this.duplicateCount = duplicateCount; }

    public int getAttemptCount() { return attemptCount; }
    public void setAttemptCount(int attemptCount) { this.attemptCount = attemptCount; }

    public String getSmpcJobId() { return smpcJobId; }
    public void setSmpcJobId(String smpcJobId) { this.smpcJobId = smpcJobId; }

    public String getSmpcStatus() { return smpcStatus; }
    public void setSmpcStatus(String smpcStatus) { this.smpcStatus = smpcStatus; }

    public String getResultRef() { return resultRef; }
    public void setResultRef(String resultRef) { this.resultRef = resultRef; }

    public String getLastErrorCode() { return lastErrorCode; }
    public void setLastErrorCode(String lastErrorCode) { this.lastErrorCode = lastErrorCode; }

    public String getLastErrorMessage() { return lastErrorMessage; }
    public void setLastErrorMessage(String lastErrorMessage) { this.lastErrorMessage = lastErrorMessage; }

    public boolean isRetryable() { return retryable; }
    public void setRetryable(boolean retryable) { this.retryable = retryable; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }

    public Instant getAcknowledgedAt() { return acknowledgedAt; }
    public void setAcknowledgedAt(Instant acknowledgedAt) { this.acknowledgedAt = acknowledgedAt; }

    public Instant getHandoffAt() { return handoffAt; }
    public void setHandoffAt(Instant handoffAt) { this.handoffAt = handoffAt; }

    public Instant getCompletedAt() { return completedAt; }
    public void setCompletedAt(Instant completedAt) { this.completedAt = completedAt; }

    public Instant getUpdatedAt() { return updatedAt; }
    public void setUpdatedAt(Instant updatedAt) { this.updatedAt = updatedAt; }
}
