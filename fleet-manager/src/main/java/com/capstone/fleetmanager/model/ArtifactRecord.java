package com.capstone.fleetmanager.model;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * Metadata record for large model/processing artifacts stored on the filesystem
 * outside the relational database.
 */
@Entity
@Table(name = "artifact_records", indexes = {
    @Index(name = "idx_artifacts_job", columnList = "jobId"),
    @Index(name = "idx_artifacts_status", columnList = "status")
})
public class ArtifactRecord {

    @Id
    @Column(nullable = false, length = 128)
    private String artifactId;

    @Column(length = 128)
    private String jobId;

    @Column(length = 128)
    private String modelVersionId;

    @Column(nullable = false, length = 255)
    private String filename;

    @Column(nullable = false, length = 512)
    private String storagePath;

    @Column(nullable = false, length = 128)
    private String contentType = "application/octet-stream";

    @Column(nullable = false)
    private long sizeBytes = 0L;

    @Column(nullable = false, length = 64)
    private String sha256;

    /** AVAILABLE | INCOMPLETE | DELETED */
    @Column(nullable = false, length = 32)
    private String status = "AVAILABLE";

    @Column(nullable = false)
    private Instant createdAt;

    public ArtifactRecord() {}

    @PrePersist
    public void onCreate() {
        if (this.createdAt == null) this.createdAt = Instant.now();
    }

    public String getArtifactId() { return artifactId; }
    public void setArtifactId(String artifactId) { this.artifactId = artifactId; }

    public String getJobId() { return jobId; }
    public void setJobId(String jobId) { this.jobId = jobId; }

    public String getModelVersionId() { return modelVersionId; }
    public void setModelVersionId(String modelVersionId) { this.modelVersionId = modelVersionId; }

    public String getFilename() { return filename; }
    public void setFilename(String filename) { this.filename = filename; }

    public String getStoragePath() { return storagePath; }
    public void setStoragePath(String storagePath) { this.storagePath = storagePath; }

    public String getContentType() { return contentType; }
    public void setContentType(String contentType) { this.contentType = contentType; }

    public long getSizeBytes() { return sizeBytes; }
    public void setSizeBytes(long sizeBytes) { this.sizeBytes = sizeBytes; }

    public String getSha256() { return sha256; }
    public void setSha256(String sha256) { this.sha256 = sha256; }

    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }
}
