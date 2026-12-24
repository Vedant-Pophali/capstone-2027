package com.capstone.fleetmanager.service;

import java.util.List;
import java.util.Map;

/** Read boundary for reviewing persisted security events. */
public interface AuditEventReader {
    List<Map<String, Object>> findRecentEvents(String vehicleId, int limit);
}
