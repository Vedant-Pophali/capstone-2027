package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.service.AuditEventReader;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;
import java.util.Map;

/** Authenticated dashboard read-through to the audit logger service. */
@RestController
@RequestMapping("/api/audit")
public class AuditTrailController {
    private final AuditEventReader auditEventReader;

    public AuditTrailController(AuditEventReader auditEventReader) {
        this.auditEventReader = auditEventReader;
    }

    @GetMapping("/events")
    public ResponseEntity<List<Map<String, Object>>> getRecentEvents(
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(required = false) String vehicleId) {
        return ResponseEntity.ok(auditEventReader.findRecentEvents(vehicleId, limit));
    }
}
