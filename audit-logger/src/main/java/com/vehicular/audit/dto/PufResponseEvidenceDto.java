package com.vehicular.audit.dto;

public class PufResponseEvidenceDto {
    private String vehicleId;
    private String challenge;
    private String expectedResponse;
    private String actualResponse;
    private boolean matched;
    private String timestamp;

    public PufResponseEvidenceDto() {}

    public String getVehicleId() { return vehicleId; }
    public void setVehicleId(String vehicleId) { this.vehicleId = vehicleId; }
    public String getChallenge() { return challenge; }
    public void setChallenge(String challenge) { this.challenge = challenge; }
    public String getExpectedResponse() { return expectedResponse; }
    public void setExpectedResponse(String expectedResponse) { this.expectedResponse = expectedResponse; }
    public String getActualResponse() { return actualResponse; }
    public void setActualResponse(String actualResponse) { this.actualResponse = actualResponse; }
    public boolean isMatched() { return matched; }
    public void setMatched(boolean matched) { this.matched = matched; }
    public String getTimestamp() { return timestamp; }
    public void setTimestamp(String timestamp) { this.timestamp = timestamp; }
}
