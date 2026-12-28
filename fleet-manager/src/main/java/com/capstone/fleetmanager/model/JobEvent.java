package com.capstone.fleetmanager.model;

import jakarta.persistence.*;
import java.time.Instant;

/**
 * Append-only operational history entry for processing job state transitions.
 */
@Entity
@Table(name = "job_events", indexes = {
    @Index(name = "idx_job_events_job_id", columnList = "jobId")
})
public class JobEvent {

    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    @Column(nullable = false, length = 128)
    private String jobId;

    @Column(length = 40)
    private String fromStatus;

    @Column(nullable = false, length = 40)
    private String toStatus;

    @Column(nullable = false, length = 64)
    private String actor;

    @Column(length = 512)
    private String detail;

    @Column(nullable = false)
    private Instant timestamp;

    public JobEvent() {}

    public JobEvent(String jobId, String fromStatus, String toStatus, String actor, String detail) {
        this.jobId = jobId;
        this.fromStatus = fromStatus;
        this.toStatus = toStatus;
        this.actor = actor;
        this.detail = detail;
        this.timestamp = Instant.now();
    }

    public Long getId() { return id; }
    public String getJobId() { return jobId; }
    public String getFromStatus() { return fromStatus; }
    public String getToStatus() { return toStatus; }
    public String getActor() { return actor; }
    public String getDetail() { return detail; }
    public Instant getTimestamp() { return timestamp; }
}
