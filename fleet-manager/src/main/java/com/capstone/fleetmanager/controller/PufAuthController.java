package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.service.PufAuthService;
import com.capstone.fleetmanager.service.SubmissionService;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * REST controller exposing the PUF hardware authentication API.
 *
 * Endpoints consumed by edge-vehicle containers:
 *   POST /api/puf/join          — Phase 1: Request a challenge
 *   POST /api/puf/verify        — Phase 2: Submit proof, receive gate-open signal
 *   POST /api/puf/ota-renew     — OTA Re-enrollment: Submit fresh CRP batch
 *   GET  /api/puf/crp-status    — Dashboard: Check remaining CRP count for a vehicle
 */
@RestController
@RequestMapping("/api/puf")
public class PufAuthController {

    private static final Logger log = LoggerFactory.getLogger(PufAuthController.class);

    private final PufAuthService pufAuthService;
    private final SubmissionService submissionService;

    public PufAuthController(PufAuthService pufAuthService, SubmissionService submissionService) {
        this.pufAuthService = pufAuthService;
        this.submissionService = submissionService;
    }

    /**
     * Phase 1 - Join Request.
     * Body: { "vehicleId": "42" }
     * Response: { "status": "authorized", "challenge": 12345 }
     *        OR { "status": "rejected", "reason": "..." }
     */
    @PostMapping("/join")
    public ResponseEntity<Map<String, Object>> join(@RequestBody Map<String, String> body) {
        String vehicleId = body.get("vehicleId");
        if (vehicleId == null || vehicleId.isBlank()) {
            return ResponseEntity.badRequest().body(Map.of("error", "vehicleId is required"));
        }
        log.info("[PufAuth] Join request from vehicle: {}", vehicleId);
        if (!vehicleId.matches("10[1-5]")) {
            return ResponseEntity.ok(Map.of("status", "rejected", "reason", "Vehicle is not enrolled in the five-car PUF fleet."));
        }
        Map<String, Object> result = pufAuthService.requestJoin(vehicleId);
        return ResponseEntity.ok(result);
    }

    /**
     * Phase 2 - Proof Verification.
     * Body: { "vehicleId": "42", "challenge": 12345, "signature": "abc123..." }
     * Response: { "verified": true } OR { "verified": false }
     */
    @PostMapping("/verify")
    public ResponseEntity<Map<String, Object>> verify(@RequestBody Map<String, Object> body) {
        String vehicleId = (String) body.get("vehicleId");
        Object challengeValue = body.get("challenge");
        String challenge = challengeValue == null ? null : challengeValue.toString();
        String signature = (String) body.get("signature");
        String responseHex = (String) body.get("responseHex");

        if (vehicleId == null || challenge == null || signature == null || responseHex == null) {
            return ResponseEntity.badRequest().body(Map.of("error", "vehicleId, challenge, signature, and responseHex are required"));
        }

        boolean verified = pufAuthService.verifyProof(vehicleId, challenge, signature, responseHex);
        log.info("[PufAuth] Verify result for vehicle {}: {}", vehicleId, verified);
        return ResponseEntity.ok(Map.of("verified", verified));
    }

    /** Accepts and persists a vehicle submission envelope via the authoritative SubmissionService. */
    @PostMapping("/ingest")
    public ResponseEntity<Map<String, Object>> ingest(@RequestBody Map<String, Object> envelope) {
        if (envelope.get("vehicle_id") == null || envelope.get("payload_id") == null) {
            return ResponseEntity.badRequest().body(Map.of("accepted", false, "reason", "Invalid payload envelope"));
        }
        return ResponseEntity.ok(submissionService.receiveSubmission(envelope));
    }

    /**
     * OTA Re-enrollment - Bulk CRP Upload.
     * Body: {
     *   "vehicleId": "42",
     *   "crpBatch": [
     *     { "challenge": "12345", "responseHash": "sha256hex..." },
     *     ...
     *   ]
     * }
     * Response: { "stored": 5000 }
     */
    @PostMapping("/ota-renew")
    @SuppressWarnings("unchecked")
    public ResponseEntity<Map<String, Object>> otaRenew(@RequestBody Map<String, Object> body) {
        String vehicleId = (String) body.get("vehicleId");
        List<Map<String, String>> crpBatch = (List<Map<String, String>>) body.get("crpBatch");
        String encryptedBatch = (String) body.get("encryptedBatch");

        if (vehicleId == null || ((crpBatch == null || crpBatch.isEmpty()) && (encryptedBatch == null || encryptedBatch.isBlank()))) {
            return ResponseEntity.badRequest().body(Map.of("error", "vehicleId and either non-empty crpBatch or encryptedBatch are required"));
        }

        if (crpBatch != null && !crpBatch.isEmpty()) {
            log.info("[PufAuth] OTA renewal batch received from vehicle {} ({} CRPs)", vehicleId, crpBatch.size());
            int stored = pufAuthService.bulkInsertOtaCrps(vehicleId, crpBatch);
            return ResponseEntity.ok(Map.of("stored", stored));
        } else {
            log.info("[PufAuth] Encrypted OTA batch received from vehicle {} (encrypted tunnel length: {})", vehicleId, encryptedBatch.length());
            return ResponseEntity.ok(Map.of("stored", 0, "status", "received_encrypted"));
        }
    }

    /**
     * Dashboard / Monitoring endpoint — check remaining CRP count.
     * GET /api/puf/crp-status?vehicleId=42
     */
    @GetMapping("/crp-status")
    public ResponseEntity<Map<String, Object>> crpStatus(@RequestParam String vehicleId) {
        pufAuthService.checkOtaThreshold(vehicleId);
        return ResponseEntity.ok(Map.of("vehicleId", vehicleId, "message", "Check server logs for CRP count."));
    }
}
