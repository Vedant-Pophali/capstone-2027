package com.capstone.fleetmanager.service;

import com.capstone.fleetmanager.model.SubmissionEvent;
import com.capstone.fleetmanager.model.SubmissionRecord;
import com.capstone.fleetmanager.model.SubmissionStatus;
import com.capstone.fleetmanager.repository.SubmissionEventRepository;
import com.capstone.fleetmanager.repository.SubmissionRepository;
import com.capstone.fleetmanager.smpc.*;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;

/**
 * Authoritative cloud-side owner of the vehicle submission lifecycle.
 *
 * Guarantees:
 *   - Durable persistence in SQLite (`model_submissions` + `submission_events`).
 *   - Idempotent intake keyed by `submissionId` (duplicate deliveries never create extra rows).
 *   - Explicit SMPC handoff boundary (`SmpcClient`) — never marks COMPLETED without confirmation.
 *   - Startup and manual reconciliation of incomplete submissions.
 */
@Service
public class SubmissionService {

    private static final Logger log = LoggerFactory.getLogger(SubmissionService.class);

    private static final List<SubmissionStatus> INCOMPLETE_STATUSES = List.of(
            SubmissionStatus.RECEIVED,
            SubmissionStatus.ACKNOWLEDGED,
            SubmissionStatus.PENDING_PROCESSING,
            SubmissionStatus.PROCESSING_REQUESTED,
            SubmissionStatus.PROCESSING,
            SubmissionStatus.DEPENDENCY_UNAVAILABLE
    );

    private final SubmissionRepository submissionRepository;
    private final SubmissionEventRepository eventRepository;
    private final SmpcClient smpcClient;
    private final boolean autoHandoff;
    private final boolean reconcileOnStartup;

    public SubmissionService(
            SubmissionRepository submissionRepository,
            SubmissionEventRepository eventRepository,
            SmpcClient smpcClient,
            @Value("${submission.auto-handoff:true}") boolean autoHandoff,
            @Value("${submission.reconcile-on-startup:true}") boolean reconcileOnStartup) {
        this.submissionRepository = submissionRepository;
        this.eventRepository = eventRepository;
        this.smpcClient = smpcClient;
        this.autoHandoff = autoHandoff;
        this.reconcileOnStartup = reconcileOnStartup;
    }

    @EventListener(ApplicationReadyEvent.class)
    public void onStartupReconcile() {
        if (!reconcileOnStartup) {
            return;
        }
        try {
            Map<String, Object> summary = reconcileIncompleteSubmissions();
            log.info("[Submission] Startup reconciliation complete: {}", summary);
        } catch (Exception ex) {
            log.warn("[Submission] Startup reconciliation encountered an error: {}", ex.getMessage());
        }
    }

    /**
     * Receive and durably record a vehicle submission (idempotent on submissionId).
     * Returns a structured acknowledgement map indicating whether it was a duplicate.
     */
    @Transactional
    public Map<String, Object> receiveSubmission(Map<String, Object> request) {
        String submissionId = firstNonBlank(request, "submissionId", "submission_id", "payload_id", "payloadId");
        String vehicleId = firstNonBlank(request, "vehicleId", "vehicle_id");
        String payloadId = firstNonBlank(request, "payloadId", "payload_id", "submissionId", "submission_id");

        if (submissionId == null || vehicleId == null || payloadId == null) {
            throw new IllegalArgumentException("submissionId, vehicleId, and payloadId are required");
        }

        // Idempotency check: never create duplicate rows for the same submissionId
        Optional<SubmissionRecord> existingOpt = submissionRepository.findById(submissionId);
        if (existingOpt.isPresent()) {
            SubmissionRecord existing = existingOpt.get();
            existing.setDuplicateCount(existing.getDuplicateCount() + 1);
            submissionRepository.save(existing);
            recordEvent(submissionId, existing.getStatus().name(), existing.getStatus().name(),
                    "fleet-manager", "Duplicate submission received (duplicateCount=" + existing.getDuplicateCount() + ")");
            log.info("[Submission] Duplicate received for {} (count={}); returning authoritative record.",
                    submissionId, existing.getDuplicateCount());
            return toResponse(existing, true);
        }

        String correlationId = firstNonBlank(request, "correlationId", "correlation_id");
        if (correlationId == null) {
            correlationId = "corr-" + submissionId;
        }
        String payloadType = Optional.ofNullable(firstNonBlank(request, "payloadType", "payload_type"))
                .orElse("MODEL_UPDATE");
        String recipientId = Optional.ofNullable(firstNonBlank(request, "recipientId", "recipient_id"))
                .orElse("cloud_gateway");
        int roundId = parseInt(request.getOrDefault("roundId", request.get("round_id")), 0);
        String modelSchemaHash = firstNonBlank(request, "modelSchemaHash", "model_schema_hash");
        String payloadDigest = firstNonBlank(request, "payloadDigest", "payload_digest", "ciphertext_hash");
        if (payloadDigest == null) {
            payloadDigest = sha256(submissionId + ":" + vehicleId + ":" + payloadId);
        }
        long payloadSizeBytes = parseLong(request.getOrDefault("payloadSizeBytes", request.get("payload_size_bytes")), 0L);

        SubmissionRecord record = new SubmissionRecord();
        record.setSubmissionId(submissionId);
        record.setCorrelationId(correlationId);
        record.setVehicleId(vehicleId);
        record.setPayloadId(payloadId);
        record.setPayloadType(payloadType);
        record.setRecipientId(recipientId);
        record.setRoundId(roundId);
        record.setModelSchemaHash(modelSchemaHash);
        record.setPayloadDigest(payloadDigest);
        record.setPayloadSizeBytes(payloadSizeBytes);
        record.setStatus(SubmissionStatus.RECEIVED);
        record.setCreatedAt(Instant.now());
        submissionRepository.save(record);
        recordEvent(submissionId, null, SubmissionStatus.RECEIVED.name(), "vehicle:" + vehicleId,
                "Submission accepted for cloud tracking (correlationId=" + correlationId + ")");

        // Transition to ACKNOWLEDGED immediately upon durable persistence
        record.setStatus(SubmissionStatus.ACKNOWLEDGED);
        record.setAcknowledgedAt(Instant.now());
        submissionRepository.save(record);
        recordEvent(submissionId, SubmissionStatus.RECEIVED.name(), SubmissionStatus.ACKNOWLEDGED.name(),
                "fleet-manager", "Durable receipt persisted and acknowledged");

        if (autoHandoff) {
            performHandoff(record);
        } else {
            transition(record, SubmissionStatus.PENDING_PROCESSING, "fleet-manager",
                    "Auto-handoff disabled; awaiting manual SMPC handoff");
        }

        return toResponse(record, false);
    }

    @Transactional
    public Map<String, Object> handoffToSmpc(String submissionId) {
        SubmissionRecord record = submissionRepository.findById(submissionId)
                .orElseThrow(() -> new IllegalArgumentException("Submission not found: " + submissionId));
        if (record.getStatus() == SubmissionStatus.COMPLETED) {
            return toResponse(record, false);
        }
        performHandoff(record);
        return toResponse(record, false);
    }

    @Transactional
    public Map<String, Object> refreshStatus(String submissionId) {
        SubmissionRecord record = submissionRepository.findById(submissionId)
                .orElseThrow(() -> new IllegalArgumentException("Submission not found: " + submissionId));
        if (record.getStatus() == SubmissionStatus.COMPLETED || record.getSmpcJobId() == null) {
            return toResponse(record, false);
        }

        try {
            SmpcStatusResponse statusResp = smpcClient.getProcessingStatus(record.getSmpcJobId(), submissionId);
            applySmpcOutcome(record, statusResp.status(), statusResp.resultRef(),
                    statusResp.errorCode(), statusResp.errorMessage(), statusResp.retryable(), "smpc-poll");
        } catch (SmpcUnavailableException ex) {
            record.setLastErrorCode(ex.getErrorCode());
            record.setLastErrorMessage(ex.getMessage());
            record.setRetryable(true);
            submissionRepository.save(record);
            recordEvent(submissionId, record.getStatus().name(), record.getStatus().name(),
                    "smpc-boundary", "Status poll unavailable (retaining current state): " + ex.getMessage());
        }
        return toResponse(record, false);
    }

    @Transactional
    public Map<String, Object> reconcileIncompleteSubmissions() {
        List<SubmissionRecord> incomplete = submissionRepository.findByStatusInOrderByCreatedAtAsc(INCOMPLETE_STATUSES);
        int handoffs = 0;
        int polls = 0;
        int completed = 0;
        int unavailable = 0;

        for (SubmissionRecord record : incomplete) {
            if (record.getSmpcJobId() != null &&
                    (record.getStatus() == SubmissionStatus.PROCESSING_REQUESTED
                            || record.getStatus() == SubmissionStatus.PROCESSING)) {
                polls++;
                try {
                    SmpcStatusResponse resp = smpcClient.getProcessingStatus(record.getSmpcJobId(), record.getSubmissionId());
                    applySmpcOutcome(record, resp.status(), resp.resultRef(),
                            resp.errorCode(), resp.errorMessage(), resp.retryable(), "reconciler-poll");
                    if (record.getStatus() == SubmissionStatus.COMPLETED) completed++;
                } catch (SmpcUnavailableException ex) {
                    unavailable++;
                    record.setLastErrorCode(ex.getErrorCode());
                    record.setLastErrorMessage(ex.getMessage());
                    record.setRetryable(true);
                    submissionRepository.save(record);
                }
            } else {
                handoffs++;
                performHandoff(record);
                if (record.getStatus() == SubmissionStatus.COMPLETED) completed++;
                if (record.getStatus() == SubmissionStatus.DEPENDENCY_UNAVAILABLE) unavailable++;
            }
        }

        Map<String, Object> summary = new LinkedHashMap<>();
        summary.put("inspected", incomplete.size());
        summary.put("handoffsAttempted", handoffs);
        summary.put("statusPolls", polls);
        summary.put("completed", completed);
        summary.put("unavailable", unavailable);
        return summary;
    }

    public Map<String, Object> getSubmission(String submissionId) {
        SubmissionRecord record = submissionRepository.findById(submissionId)
                .orElseThrow(() -> new IllegalArgumentException("Submission not found: " + submissionId));
        return toResponse(record, false);
    }

    public List<Map<String, Object>> listSubmissions(String vehicleId, String statusStr) {
        List<SubmissionRecord> records;
        if (vehicleId != null && !vehicleId.isBlank()) {
            records = submissionRepository.findByVehicleIdOrderByCreatedAtDesc(vehicleId);
        } else if (statusStr != null && !statusStr.isBlank()) {
            records = submissionRepository.findByStatusOrderByCreatedAtAsc(SubmissionStatus.valueOf(statusStr.toUpperCase()));
        } else {
            records = submissionRepository.findAllByOrderByCreatedAtDesc();
        }
        return records.stream().map(r -> toResponse(r, false)).toList();
    }

    public List<SubmissionEvent> getSubmissionHistory(String submissionId) {
        return eventRepository.findBySubmissionIdOrderByIdAsc(submissionId);
    }

    public SmpcHealthStatus checkSmpcHealth() {
        return smpcClient.checkHealth();
    }

    // --- Internal helpers ---

    private void performHandoff(SubmissionRecord record) {
        record.setAttemptCount(record.getAttemptCount() + 1);
        record.setHandoffAt(Instant.now());
        transition(record, SubmissionStatus.PROCESSING_REQUESTED, "fleet-manager",
                "Submitting handoff request to SMPC boundary (attempt " + record.getAttemptCount() + ")");

        SmpcHandoffRequest req = new SmpcHandoffRequest(
                record.getSubmissionId(),
                record.getCorrelationId(),
                record.getVehicleId(),
                record.getPayloadId(),
                record.getPayloadType(),
                record.getRecipientId(),
                record.getRoundId(),
                record.getModelSchemaHash(),
                record.getPayloadDigest(),
                record.getPayloadSizeBytes()
        );

        try {
            SmpcHandoffResponse resp = smpcClient.submitForProcessing(req);
            record.setSmpcJobId(resp.smpcJobId());
            applySmpcOutcome(record, resp.status(), resp.resultRef(),
                    resp.errorCode(), resp.errorMessage(), resp.retryable(), "smpc-handoff");
        } catch (SmpcUnavailableException ex) {
            record.setLastErrorCode(ex.getErrorCode());
            record.setLastErrorMessage(ex.getMessage());
            record.setRetryable(true);
            transition(record, SubmissionStatus.DEPENDENCY_UNAVAILABLE, "smpc-boundary", ex.getMessage());
            log.warn("[Submission] SMPC unavailable for {}: {}", record.getSubmissionId(), ex.getMessage());
        }
    }

    private void applySmpcOutcome(
            SubmissionRecord record,
            String smpcStatus,
            String resultRef,
            String errorCode,
            String errorMessage,
            boolean retryable,
            String actor) {
        String normalized = smpcStatus == null ? "UNKNOWN" : smpcStatus.toUpperCase();
        record.setSmpcStatus(normalized);

        switch (normalized) {
            case "COMPLETED" -> {
                record.setResultRef(resultRef);
                record.setLastErrorCode(null);
                record.setLastErrorMessage(null);
                record.setRetryable(false);
                record.setCompletedAt(Instant.now());
                transition(record, SubmissionStatus.COMPLETED, actor,
                        "SMPC confirmed completion (resultRef=" + resultRef + ")");
            }
            case "FAILED" -> {
                record.setLastErrorCode(errorCode != null ? errorCode : "SMPC_FAILED");
                record.setLastErrorMessage(errorMessage);
                record.setRetryable(retryable);
                transition(record, SubmissionStatus.FAILED, actor,
                        "SMPC reported failure: " + errorMessage);
            }
            case "ACCEPTED", "PROCESSING", "PENDING" -> {
                // Explicitly DO NOT mark COMPLETED until SMPC confirms it.
                record.setLastErrorCode(null);
                record.setLastErrorMessage(null);
                record.setRetryable(false);
                transition(record, SubmissionStatus.PROCESSING, actor,
                        "SMPC acknowledged job (status=" + normalized + ", jobId=" + record.getSmpcJobId() + ")");
            }
            default -> {
                // Unknown / delayed response leaves submission incomplete and traceable.
                record.setLastErrorCode("SMPC_UNKNOWN_STATUS");
                record.setLastErrorMessage("Unrecognized SMPC status: " + normalized);
                record.setRetryable(true);
                submissionRepository.save(record);
                recordEvent(record.getSubmissionId(), record.getStatus().name(), record.getStatus().name(),
                        actor, "Leaving submission incomplete due to status=" + normalized);
            }
        }
    }

    private void transition(SubmissionRecord record, SubmissionStatus target, String actor, String detail) {
        String from = record.getStatus() != null ? record.getStatus().name() : null;
        record.setStatus(target);
        submissionRepository.save(record);
        recordEvent(record.getSubmissionId(), from, target.name(), actor, detail);
    }

    private void recordEvent(String submissionId, String fromStatus, String toStatus, String actor, String detail) {
        eventRepository.save(new SubmissionEvent(submissionId, fromStatus, toStatus, actor, detail));
    }

    private Map<String, Object> toResponse(SubmissionRecord record, boolean duplicate) {
        Map<String, Object> map = new LinkedHashMap<>();
        map.put("accepted", true);
        map.put("duplicate", duplicate);
        map.put("submissionId", record.getSubmissionId());
        map.put("correlationId", record.getCorrelationId());
        map.put("vehicleId", record.getVehicleId());
        map.put("payloadId", record.getPayloadId());
        map.put("payloadType", record.getPayloadType());
        map.put("recipientId", record.getRecipientId());
        map.put("roundId", record.getRoundId());
        map.put("status", record.getStatus().name());
        map.put("duplicateCount", record.getDuplicateCount());
        map.put("attemptCount", record.getAttemptCount());
        map.put("smpcJobId", record.getSmpcJobId());
        map.put("smpcStatus", record.getSmpcStatus());
        map.put("resultRef", record.getResultRef());
        map.put("errorCode", record.getLastErrorCode());
        map.put("errorMessage", record.getLastErrorMessage());
        map.put("retryable", record.isRetryable());
        map.put("createdAt", record.getCreatedAt() != null ? record.getCreatedAt().toString() : null);
        map.put("acknowledgedAt", record.getAcknowledgedAt() != null ? record.getAcknowledgedAt().toString() : null);
        map.put("handoffAt", record.getHandoffAt() != null ? record.getHandoffAt().toString() : null);
        map.put("completedAt", record.getCompletedAt() != null ? record.getCompletedAt().toString() : null);
        map.put("updatedAt", record.getUpdatedAt() != null ? record.getUpdatedAt().toString() : null);
        return map;
    }

    private static String firstNonBlank(Map<String, Object> map, String... keys) {
        for (String key : keys) {
            Object val = map.get(key);
            if (val != null) {
                String s = val.toString().trim();
                if (!s.isEmpty()) return s;
            }
        }
        return null;
    }

    private static int parseInt(Object value, int defaultValue) {
        if (value == null) return defaultValue;
        try {
            return Integer.parseInt(value.toString());
        } catch (NumberFormatException ex) {
            return defaultValue;
        }
    }

    private static long parseLong(Object value, long defaultValue) {
        if (value == null) return defaultValue;
        try {
            return Long.parseLong(value.toString());
        } catch (NumberFormatException ex) {
            return defaultValue;
        }
    }

    private static String sha256(String input) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(input.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (Exception ex) {
            return "";
        }
    }
}
