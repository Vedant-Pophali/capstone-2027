package com.capstone.fleetmanager.service;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.web.client.RestClient;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.HexFormat;
import java.util.Map;
import java.util.List;
import java.util.HashMap;

/** HTTP adapter for the independent Java audit-logger service. */
@Component
@SuppressWarnings("null")
public class HttpAuditEventPublisher implements AuditEventPublisher, AuditEventReader {
    private final RestClient client;

    public HttpAuditEventPublisher(RestClient.Builder builder,
            @Value("${audit.service-url:http://audit-logger:8080}") String auditServiceUrl) {
        this.client = builder.baseUrl(auditServiceUrl).build();
    }

    @Override
    public void publishPufResult(String vehicleId, String eventType, String challenge, String outcome) {
        Map<String, String> event = Map.of(
                "vehicleId", vehicleId,
                "eventType", eventType,
                "timestamp", Instant.now().toString(),
                "signature", "",
                "details", "challengeHash=" + sha256(challenge) + "; outcome=" + outcome);
        client.post().uri("/api/audit/event").body(event).retrieve().toBodilessEntity();
    }

    @Override
    public void publishPufComparison(String vehicleId, String challenge, String expectedResponse,
            String actualResponse, boolean responseMatched) {
        Map<String, Object> evidence = new HashMap<>();
        evidence.put("vehicleId", vehicleId);
        evidence.put("challenge", challenge);
        evidence.put("expectedResponse", expectedResponse);
        evidence.put("actualResponse", actualResponse);
        evidence.put("matched", responseMatched);
        evidence.put("timestamp", Instant.now().toString());
        client.post().uri("/api/audit/puf-evidence").body(evidence).retrieve().toBodilessEntity();
    }

    @Override
    public List<Map<String, Object>> findRecentEvents(String vehicleId, int limit) {
        List<Map<String, Object>> events = client.get().uri(uriBuilder -> {
            uriBuilder.path("/api/audit/events").queryParam("limit", limit);
            if (vehicleId != null && !vehicleId.isBlank()) uriBuilder.queryParam("vehicleId", vehicleId);
            return uriBuilder.build();
        }).retrieve().body(new ParameterizedTypeReference<>() {});
        return events == null ? List.of() : events;
    }

    private static String sha256(String value) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }
}
