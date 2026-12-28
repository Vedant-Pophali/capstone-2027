package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.model.SubmissionEvent;
import com.capstone.fleetmanager.service.SubmissionService;
import com.capstone.fleetmanager.smpc.SmpcHealthStatus;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * REST API for the authoritative cloud-side submission lifecycle and SMPC handoff boundary.
 */
@RestController
@RequestMapping("/api/submissions")
public class SubmissionController {

    private final SubmissionService submissionService;

    public SubmissionController(SubmissionService submissionService) {
        this.submissionService = submissionService;
    }

    @PostMapping
    public ResponseEntity<Map<String, Object>> submit(@RequestBody Map<String, Object> request) {
        Map<String, Object> response = submissionService.receiveSubmission(request);
        boolean duplicate = Boolean.TRUE.equals(response.get("duplicate"));
        return ResponseEntity.status(duplicate ? HttpStatus.OK : HttpStatus.ACCEPTED).body(response);
    }

    @GetMapping
    public ResponseEntity<List<Map<String, Object>>> list(
            @RequestParam(required = false) String vehicleId,
            @RequestParam(required = false) String status) {
        return ResponseEntity.ok(submissionService.listSubmissions(vehicleId, status));
    }

    @GetMapping("/{submissionId}")
    public ResponseEntity<Map<String, Object>> get(@PathVariable String submissionId) {
        return ResponseEntity.ok(submissionService.getSubmission(submissionId));
    }

    @GetMapping("/{submissionId}/history")
    public ResponseEntity<List<SubmissionEvent>> history(@PathVariable String submissionId) {
        return ResponseEntity.ok(submissionService.getSubmissionHistory(submissionId));
    }

    @PostMapping("/{submissionId}/handoff")
    public ResponseEntity<Map<String, Object>> handoff(@PathVariable String submissionId) {
        return ResponseEntity.ok(submissionService.handoffToSmpc(submissionId));
    }

    @PostMapping("/{submissionId}/refresh")
    public ResponseEntity<Map<String, Object>> refresh(@PathVariable String submissionId) {
        return ResponseEntity.ok(submissionService.refreshStatus(submissionId));
    }

    @PostMapping("/reconcile")
    public ResponseEntity<Map<String, Object>> reconcile() {
        return ResponseEntity.ok(submissionService.reconcileIncompleteSubmissions());
    }

    @GetMapping("/smpc/health")
    public ResponseEntity<SmpcHealthStatus> smpcHealth() {
        return ResponseEntity.ok(submissionService.checkSmpcHealth());
    }
}
