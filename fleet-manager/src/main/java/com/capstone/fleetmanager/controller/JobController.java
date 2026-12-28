package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.fl.FlHealthStatus;
import com.capstone.fleetmanager.model.JobEvent;
import com.capstone.fleetmanager.service.JobOrchestrationService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * REST API for asynchronous FL processing job management and recovery.
 */
@RestController
@RequestMapping("/api/jobs")
public class JobController {

    private final JobOrchestrationService jobService;

    public JobController(JobOrchestrationService jobService) {
        this.jobService = jobService;
    }

    @PostMapping
    @SuppressWarnings("unchecked")
    public ResponseEntity<Map<String, Object>> create(@RequestBody Map<String, Object> body) {
        List<String> submissionIds = (List<String>) body.get("submissionIds");
        int roundId = body.get("roundId") != null ? Integer.parseInt(body.get("roundId").toString()) : 0;
        String idempotencyKey = body.get("idempotencyKey") != null ? body.get("idempotencyKey").toString() : null;
        String parentVersionId = body.get("parentVersionId") != null ? body.get("parentVersionId").toString() : null;
        Integer numRounds = body.get("numRounds") != null ? Integer.parseInt(body.get("numRounds").toString()) : null;
        Integer minClients = body.get("minClients") != null ? Integer.parseInt(body.get("minClients").toString()) : null;
        boolean async = body.get("async") == null || Boolean.parseBoolean(body.get("async").toString());

        Map<String, Object> resp = jobService.createJob(
                submissionIds, roundId, idempotencyKey, parentVersionId, numRounds, minClients, async);
        boolean dup = Boolean.TRUE.equals(resp.get("duplicate"));
        return ResponseEntity.status(dup ? HttpStatus.OK : HttpStatus.ACCEPTED).body(resp);
    }

    @GetMapping
    public ResponseEntity<List<Map<String, Object>>> list(@RequestParam(required = false) String status) {
        return ResponseEntity.ok(jobService.listJobs(status));
    }

    @GetMapping("/{jobId}")
    public ResponseEntity<Map<String, Object>> get(@PathVariable String jobId) {
        return ResponseEntity.ok(jobService.getJob(jobId));
    }

    @GetMapping("/{jobId}/history")
    public ResponseEntity<List<JobEvent>> history(@PathVariable String jobId) {
        return ResponseEntity.ok(jobService.getJobHistory(jobId));
    }

    @PostMapping("/{jobId}/refresh")
    public ResponseEntity<Map<String, Object>> refresh(
            @PathVariable String jobId,
            @RequestParam(required = false) String parentVersionId) {
        return ResponseEntity.ok(jobService.refreshJob(jobId, parentVersionId));
    }

    @PostMapping("/recover")
    public ResponseEntity<Map<String, Object>> recover() {
        return ResponseEntity.ok(jobService.recoverIncompleteJobs());
    }

    @GetMapping("/fl/health")
    public ResponseEntity<FlHealthStatus> flHealth() {
        return ResponseEntity.ok(jobService.checkFlHealth());
    }
}
