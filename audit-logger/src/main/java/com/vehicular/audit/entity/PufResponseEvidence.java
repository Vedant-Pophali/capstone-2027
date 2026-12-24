package com.vehicular.audit.entity;

import jakarta.persistence.Entity;
import jakarta.persistence.GeneratedValue;
import jakarta.persistence.GenerationType;
import jakarta.persistence.Id;
import jakarta.persistence.Table;

@Entity
@Table(name = "puf_response_evidence")
public class PufResponseEvidence {
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    private String vehicleId;
    private String challenge;
    private String expectedResponse;
    private String actualResponse;
    private boolean matched;
    private String timestamp;

    public PufResponseEvidence() {}

    public PufResponseEvidence(String vehicleId, String challenge, String expectedResponse,
            String actualResponse, boolean matched, String timestamp) {
        this.vehicleId = vehicleId;
        this.challenge = challenge;
        this.expectedResponse = expectedResponse;
        this.actualResponse = actualResponse;
        this.matched = matched;
        this.timestamp = timestamp;
    }

    public Long getId() { return id; }
    public String getVehicleId() { return vehicleId; }
    public String getChallenge() { return challenge; }
    public String getExpectedResponse() { return expectedResponse; }
    public String getActualResponse() { return actualResponse; }
    public boolean isMatched() { return matched; }
    public String getTimestamp() { return timestamp; }
}
