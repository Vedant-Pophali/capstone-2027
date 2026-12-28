package com.capstone.fleetmanager.model;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * Model version & lineage record produced by a completed FL processing job.
 */
@Entity
@Table(name = "model_versions", indexes = {
    @Index(name = "idx_models_job", columnList = "jobId"),
    @Index(name = "idx_models_parent", columnList = "parentVersionId")
})
public class ModelVersion {

    @Id
    @Column(nullable = false, length = 128)
    private String versionId;

    @Column(nullable = false, length = 128)
    private String jobId;

    @Column(length = 128)
    private String parentVersionId;

    @Column(nullable = false)
    private int roundId = 0;

    @Column(nullable = false, length = 40)
    private String status = "READY";

    @Column(length = 128)
    private String schemaHash;

    @Column(length = 128)
    private String artifactId;

    @Column(columnDefinition = "TEXT")
    private String configJson;

    @Column(columnDefinition = "TEXT")
    private String metricsJson;

    @Column(nullable = false)
    private Instant createdAt;

    public ModelVersion() {}

    @PrePersist
    public void onCreate() {
        if (this.createdAt == null) this.createdAt = Instant.now();
    }

    public String getVersionId() { return versionId; }
    public void setVersionId(String versionId) { this.versionId = versionId; }

    public String getJobId() { return jobId; }
    public void setJobId(String jobId) { this.jobId = jobId; }

    public String getParentVersionId() { return parentVersionId; }
    public void setParentVersionId(String parentVersionId) { this.parentVersionId = parentVersionId; }

    public int getRoundId() { return roundId; }
    public void setRoundId(int roundId) { this.roundId = roundId; }

    public String getStatus() { return status; }
    public void setStatus(String status) { this.status = status; }

    public String getSchemaHash() { return schemaHash; }
    public void setSchemaHash(String schemaHash) { this.schemaHash = schemaHash; }

    public String getArtifactId() { return artifactId; }
    public void setArtifactId(String artifactId) { this.artifactId = artifactId; }

    public String getConfigJson() { return configJson; }
    public void setConfigJson(String configJson) { this.configJson = configJson; }

    public String getMetricsJson() { return metricsJson; }
    public void setMetricsJson(String metricsJson) { this.metricsJson = metricsJson; }

    public Instant getCreatedAt() { return createdAt; }
    public void setCreatedAt(Instant createdAt) { this.createdAt = createdAt; }
}
