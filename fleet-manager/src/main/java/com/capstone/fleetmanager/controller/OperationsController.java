package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.fl.FlHealthStatus;
import com.capstone.fleetmanager.model.ArtifactRecord;
import com.capstone.fleetmanager.model.JobStatus;
import com.capstone.fleetmanager.model.ProcessingJob;
import com.capstone.fleetmanager.model.SubmissionStatus;
import com.capstone.fleetmanager.repository.ArtifactRepository;
import com.capstone.fleetmanager.repository.ModelVersionRepository;
import com.capstone.fleetmanager.repository.ProcessingJobRepository;
import com.capstone.fleetmanager.repository.SubmissionRepository;
import com.capstone.fleetmanager.service.ArtifactStorageService;
import com.capstone.fleetmanager.service.JobOrchestrationService;
import com.capstone.fleetmanager.service.SubmissionService;
import com.capstone.fleetmanager.smpc.SmpcHealthStatus;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import javax.sql.DataSource;
import java.sql.Connection;
import java.util.*;

/**
 * Operational observability endpoints: health, readiness, and summary metrics.
 * Kept strictly separate from the immutable security audit ledger (`audit-logger`).
 */
@RestController
@RequestMapping("/api/ops")
public class OperationsController {

    private final DataSource dataSource;
    private final SubmissionRepository submissionRepository;
    private final ProcessingJobRepository jobRepository;
    private final ModelVersionRepository modelRepository;
    private final ArtifactRepository artifactRepository;
    private final ArtifactStorageService artifactStorageService;
    private final SubmissionService submissionService;
    private final JobOrchestrationService jobService;

    public OperationsController(
            DataSource dataSource,
            SubmissionRepository submissionRepository,
            ProcessingJobRepository jobRepository,
            ModelVersionRepository modelRepository,
            ArtifactRepository artifactRepository,
            ArtifactStorageService artifactStorageService,
            SubmissionService submissionService,
            JobOrchestrationService jobService) {
        this.dataSource = dataSource;
        this.submissionRepository = submissionRepository;
        this.jobRepository = jobRepository;
        this.modelRepository = modelRepository;
        this.artifactRepository = artifactRepository;
        this.artifactStorageService = artifactStorageService;
        this.submissionService = submissionService;
        this.jobService = jobService;
    }

    @GetMapping("/health")
    public ResponseEntity<Map<String, Object>> health() {
        return ResponseEntity.ok(Map.of("status", "UP", "service", "fleet-manager"));
    }

    @GetMapping("/readiness")
    public ResponseEntity<Map<String, Object>> readiness() {
        boolean dbOk = checkDatabase();
        boolean storageOk = artifactStorageService.isStorageWritable();
        FlHealthStatus flHealth = jobService.checkFlHealth();
        SmpcHealthStatus smpcHealth = submissionService.checkSmpcHealth();

        boolean coreReady = dbOk && storageOk;
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("ready", coreReady);
        body.put("database", dbOk ? "UP" : "DOWN");
        body.put("artifactStorage", storageOk ? "UP" : "DOWN");
        body.put("flService", flHealth);
        body.put("smpcBoundary", smpcHealth);
        return ResponseEntity.status(coreReady ? HttpStatus.OK : HttpStatus.SERVICE_UNAVAILABLE).body(body);
    }

    @GetMapping("/metrics")
    public ResponseEntity<Map<String, Object>> metrics() {
        Map<String, Long> submissionsByStatus = new LinkedHashMap<>();
        for (SubmissionStatus s : SubmissionStatus.values()) {
            submissionsByStatus.put(s.name(), (long) submissionRepository.findByStatusOrderByCreatedAtAsc(s).size());
        }
        Map<String, Long> jobsByStatus = new LinkedHashMap<>();
        for (JobStatus s : JobStatus.values()) {
            jobsByStatus.put(s.name(), (long) jobRepository.findByStatusOrderByCreatedAtAsc(s).size());
        }
        List<ProcessingJob> completedJobs = jobRepository.findByStatusOrderByCreatedAtAsc(JobStatus.COMPLETED);
        double avgDurationMs = completedJobs.stream().mapToLong(ProcessingJob::getDurationMs).average().orElse(0.0);

        List<ArtifactRecord> artifacts = artifactRepository.findAll();
        long totalArtifactBytes = artifacts.stream().mapToLong(ArtifactRecord::getSizeBytes).sum();

        Map<String, Object> body = new LinkedHashMap<>();
        body.put("submissionsByStatus", submissionsByStatus);
        body.put("jobsByStatus", jobsByStatus);
        body.put("avgCompletedJobDurationMs", avgDurationMs);
        body.put("modelVersionsCount", modelRepository.count());
        body.put("artifactsCount", artifacts.size());
        body.put("totalArtifactBytes", totalArtifactBytes);
        return ResponseEntity.ok(body);
    }

    private boolean checkDatabase() {
        try (Connection conn = dataSource.getConnection()) {
            return conn.isValid(2);
        } catch (Exception ex) {
            return false;
        }
    }
}
