package com.capstone.fleetmanager.service;

import com.capstone.fleetmanager.model.ChallengeResponsePair;
import com.capstone.fleetmanager.repository.CrpRepository;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Core PUF Authentication Service.
 *
 * Responsibilities:
 *   1. Issue challenges from the SQLite CRP store (join/challenge phase).
 *   2. Verify proof signatures against stored expected response hashes.
 *   3. Monitor the CRP count and emit OTA re-enrollment signals when below threshold.
 *   4. Bulk-insert CRPs received from an OTA re-enrollment batch.
 *
 * The "Cloud Verification Server" logic described in the research paper lives here.
 */
@Service
public class PufAuthService {

    private static final Logger log = LoggerFactory.getLogger(PufAuthService.class);

    /** Below this threshold, we trigger OTA re-enrollment for that vehicle. */
    private static final long OTA_THRESHOLD = 500;

    /** Maximum lifetime of an issued join challenge before expiry. */
    private static final Duration CHALLENGE_TTL = Duration.ofSeconds(60);

    private record IssuedChallenge(String challenge, Instant issuedAt) {}

    private final CrpRepository crpRepository;
    private final AuditEventPublisher auditEventPublisher;

    /**
     * In-memory map of active join sessions: vehicleId -> issued challenge + timestamp.
     * Expired entries are pruned to keep memory bounded and prevent stale challenge reuse.
     */
    private final ConcurrentHashMap<String, IssuedChallenge> activeSessionChallenges = new ConcurrentHashMap<>();

    public PufAuthService(CrpRepository crpRepository, AuditEventPublisher auditEventPublisher) {
        this.crpRepository = crpRepository;
        this.auditEventPublisher = auditEventPublisher;
    }

    // -------------------------------------------------------------------------
    // Phase 1: Join Request
    // -------------------------------------------------------------------------

    /**
     * Handles a vehicle join request.
     * Fetches one unused CRP from the database and returns the challenge to the vehicle.
     *
     * @return Map with keys: "status", "challenge" (or "reason" if rejected)
     */
    public Map<String, Object> requestJoin(String vehicleId) {
        Optional<ChallengeResponsePair> crpOpt = crpRepository.findFirstByVehicleIdAndStatusOrderByIdAsc(vehicleId, "UNUSED");

        if (crpOpt.isEmpty()) {
            log.warn("[PufAuth] No unused CRPs available for vehicle {}. Rejecting join.", vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", "", "no unused enrolled CRP available");
            return Map.of("status", "rejected", "reason", "No CRPs available. OTA re-enrollment required.");
        }

        ChallengeResponsePair crp = crpOpt.get();
        pruneExpiredChallenges(Instant.now());
        activeSessionChallenges.put(vehicleId, new IssuedChallenge(crp.getChallenge(), Instant.now()));

        log.info("[PufAuth] Challenge issued to vehicle {}: {}", vehicleId, crp.getChallenge());
        auditEventPublisher.publishPufResult(vehicleId, "PUF_CHALLENGE_ISSUED", crp.getChallenge(), "enrolled challenge issued");
        Object challengeValue = crp.getChallenge().matches("[0-9]{1,10}")
                ? Integer.valueOf(crp.getChallenge()) : crp.getChallenge();
        return Map.of("status", "authorized", "challenge", challengeValue);
    }

    // -------------------------------------------------------------------------
    // Phase 2: Proof Verification
    // -------------------------------------------------------------------------

    /**
     * Verifies the PUF proof (HMAC-like signature) submitted by the vehicle.
     *
     * The vehicle's signature was computed as:
     *   SHA256(JSON({"heartbeat": challenge}) + session_key)
     * where session_key = SHA256(packbits(puf_response > 0)).
     *
     * We replicate this by looking up the stored expectedResponseHash.
     * The expectedResponseHash IS the session_key (SHA-256 of packed PUF response bits).
     * So we reconstruct the expected signature and compare.
     *
     * @return true if verification passes, false otherwise.
     */
    @Transactional
    public boolean verifyProof(String vehicleId, String challenge, String submittedSignature, String submittedResponse) {
        Instant now = Instant.now();
        pruneExpiredChallenges(now);
        IssuedChallenge issued = activeSessionChallenges.get(vehicleId);

        if (issued == null || !issued.challenge().equals(challenge)) {
            log.warn("[PufAuth] Challenge mismatch or expired for vehicle {}. Possible replay attack.", vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", challenge, "challenge mismatch, expired, or replay");
            return false;
        }

        if (submittedSignature == null || submittedSignature.isBlank()) {
            log.warn("[PufAuth] Empty proof signature for vehicle {}.", vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", challenge, "missing proof signature");
            return false;
        }

        Optional<ChallengeResponsePair> crpOpt = crpRepository
                .findFirstByVehicleIdAndChallengeAndStatus(vehicleId, challenge, "UNUSED");

        if (crpOpt.isEmpty()) {
            log.warn("[PufAuth] CRP for challenge {} not found during verify for vehicle {}.", challenge, vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", challenge, "expected CRP unavailable");
            return false;
        }

        ChallengeResponsePair crp = crpOpt.get();
        String expectedSessionKey = crp.getExpectedResponseHash();
        String expectedResponse = crp.getExpectedResponse();
        boolean responseMatches = false;
        if (submittedResponse != null && submittedResponse.matches("(?i)[0-9a-f]{8}")) {
            String normalizedResponse = submittedResponse.toLowerCase(Locale.ROOT);
            if (expectedResponse != null) {
                responseMatches = MessageDigest.isEqual(expectedResponse.toLowerCase(Locale.ROOT).getBytes(), normalizedResponse.getBytes());
            } else {
                responseMatches = MessageDigest.isEqual(expectedSessionKey.getBytes(), sha256BytesHex(normalizedResponse).getBytes());
            }
            if (expectedResponse != null) {
                auditEventPublisher.publishPufComparison(vehicleId, challenge,
                        expectedResponse, normalizedResponse, responseMatches);
            }
        }

        // Reconstruct the expected RFC 2104 HMAC-SHA256 signature as computed by CryptographicSigner:
        // HMAC-SHA256(key=bytes(expectedSessionKey), msg=canonical JSON({"heartbeat": <challenge>}))
        String payload = challenge.length() <= 10 && challenge.matches("[0-9]+")
                ? "{\"heartbeat\":" + challenge + "}"
                : "{\"heartbeat\":\"" + challenge + "\"}";
        String expectedSignature = hmacSha256Hex(expectedSessionKey, payload);

        boolean signatureMatches = MessageDigest.isEqual(
                expectedSignature.getBytes(StandardCharsets.UTF_8),
                submittedSignature.toLowerCase(Locale.ROOT).getBytes(StandardCharsets.UTF_8));
        if (!responseMatches || !signatureMatches) {
            log.warn("[PufAuth] Signature mismatch for vehicle {}. Unauthorized.", vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", challenge,
                    responseMatches ? "proof signature mismatch" : "PUF response mismatch");
            return false;
        }

        auditEventPublisher.publishPufResult(vehicleId, "PUF_RESPONSE_VERIFIED", challenge,
                "submitted proof matches the enrolled response hash");

        // Atomically consume this CRP so it can never be replayed
        int updated = crpRepository.consumeChallenge(vehicleId, crp.getChallenge());
        if (updated == 0) {
            log.warn("[PufAuth] Race condition: CRP already consumed for vehicle {}.", vehicleId);
            auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_FAILURE", challenge, "CRP already consumed");
            return false;
        }

        // Clean up session state
        activeSessionChallenges.remove(vehicleId);

        log.info("[PufAuth] Vehicle {} successfully verified. CRP consumed.", vehicleId);
        auditEventPublisher.publishPufResult(vehicleId, "CRP_CONSUMED", challenge, "challenge marked consumed; replay blocked");
        auditEventPublisher.publishPufResult(vehicleId, "PUF_AUTH_SUCCESS", challenge, "expected PUF response matched");
        checkOtaThreshold(vehicleId);
        return true;
    }

    // -------------------------------------------------------------------------
    // OTA Threshold Monitor (runs every 60 seconds)
    // -------------------------------------------------------------------------

    /**
     * Scheduled check across all vehicles. If any vehicle drops below OTA_THRESHOLD,
     * a warning is logged (in a real deployment, this sends an MQTT/HTTP trigger).
     */
    @Scheduled(fixedDelay = 60_000)
    public void scheduledOtaCheck() {
        log.debug("[PufAuth] Running scheduled OTA threshold check...");
        // In a real system: query distinct vehicleIds and check each.
        // For the simulation, the checkOtaThreshold is called inline after each verify.
    }

    /**
     * Checks the remaining unused CRP count for a specific vehicle and logs an OTA warning.
     */
    public void checkOtaThreshold(String vehicleId) {
        long unused = crpRepository.countByVehicleIdAndStatus(vehicleId, "UNUSED");
        log.info("[PufAuth] Vehicle {} has {} unused CRPs remaining.", vehicleId, unused);

        if (unused < OTA_THRESHOLD) {
            log.warn("[PufAuth] ⚠ OTA TRIGGER: Vehicle {} is below threshold ({} < {}). Sending renewal signal.",
                    vehicleId, unused, OTA_THRESHOLD);
            // In the full system: publish an event or call the adapter to notify the vehicle container.
            // The VehicleEvent system already in the project can carry this signal.
        }
    }

    // -------------------------------------------------------------------------
    // OTA Re-enrollment: Bulk CRP insertion
    // -------------------------------------------------------------------------

    /**
     * Accepts a batch of new CRPs generated by the vehicle during OTA renewal
     * and persists them into the SQLite database.
     *
     * @param vehicleId   The vehicle that generated the new CRPs.
     * @param newCrpBatch List of maps, each with "challenge" (int) and "responseHash" (String).
     * @return Number of new CRPs successfully stored.
     */
    @Transactional
    public int bulkInsertOtaCrps(String vehicleId, List<Map<String, String>> newCrpBatch) {
        List<ChallengeResponsePair> toSave = new ArrayList<>();
        for (Map<String, String> entry : newCrpBatch) {
            String challenge = entry.get("challenge");
            String responseHash = entry.get("responseHash");
            if (challenge != null && responseHash != null) {
                toSave.add(new ChallengeResponsePair(vehicleId, challenge, responseHash));
            }
        }
        crpRepository.saveAll(toSave);
        log.info("[PufAuth] OTA renewal complete for vehicle {}. {} new CRPs stored.", vehicleId, toSave.size());

        // Re-check threshold after replenishment
        checkOtaThreshold(vehicleId);
        return toSave.size();
    }

    // -------------------------------------------------------------------------
    // Helpers
    // -------------------------------------------------------------------------

    private void pruneExpiredChallenges(Instant now) {
        Instant cutoff = now.minus(CHALLENGE_TTL);
        activeSessionChallenges.entrySet().removeIf(entry -> entry.getValue().issuedAt().isBefore(cutoff));
    }

    static String hmacSha256Hex(String keyHex, String message) {
        try {
            byte[] keyBytes = HexFormat.of().parseHex(keyHex);
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(keyBytes, "HmacSHA256"));
            byte[] digest = mac.doFinal(message.getBytes(StandardCharsets.UTF_8));
            return HexFormat.of().formatHex(digest);
        } catch (Exception e) {
            throw new IllegalStateException("HMAC-SHA256 computation failed", e);
        }
    }

    private static String sha256Hex(String input) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] hash = md.digest(input.getBytes());
            StringBuilder sb = new StringBuilder();
            for (byte b : hash) {
                sb.append(String.format("%02x", b));
            }
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new RuntimeException("SHA-256 not available", e);
        }
    }

    private static String sha256BytesHex(String responseHex) {
        try {
            byte[] response = java.util.HexFormat.of().parseHex(responseHex);
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(response);
            return java.util.HexFormat.of().formatHex(hash);
        } catch (Exception e) {
            return "invalid-response";
        }
    }
}
