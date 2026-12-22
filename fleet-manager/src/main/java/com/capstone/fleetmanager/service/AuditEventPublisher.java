package com.capstone.fleetmanager.service;

/** Outbound boundary for durable security-event recording. */
public interface AuditEventPublisher {
    void publishPufResult(String vehicleId, String eventType, String challenge, String outcome);

    void publishPufComparison(String vehicleId, String challenge, String expectedResponse,
            String actualResponse, boolean responseMatched);
}
