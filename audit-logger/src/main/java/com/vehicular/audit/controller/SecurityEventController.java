package com.vehicular.audit.controller;

import com.vehicular.audit.dto.SecurityEventDto;
import com.vehicular.audit.service.SecurityEventService;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import com.vehicular.audit.entity.SecurityEvent;
import com.vehicular.audit.entity.PufResponseEvidence;
import com.vehicular.audit.dto.PufResponseEvidenceDto;

import java.util.List;

@RestController
@RequestMapping("/api/audit")
public class SecurityEventController {

    private final SecurityEventService service;

    public SecurityEventController(SecurityEventService service) {
        this.service = service;
    }

    @PostMapping("/event")
    public ResponseEntity<SecurityEventDto> createEvent(@RequestBody SecurityEventDto dto) {
        SecurityEventDto savedDto = service.saveEvent(dto);
        return new ResponseEntity<>(savedDto, HttpStatus.CREATED);
    }

    @GetMapping("/events")
    public ResponseEntity<List<SecurityEvent>> getRecentEvents(
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(required = false) String vehicleId) {
        return ResponseEntity.ok(service.getRecentEvents(vehicleId, limit));
    }

    /** Demo-only detailed CRP evidence; intentionally separate from the dashboard audit event feed. */
    @PostMapping("/puf-evidence")
    public ResponseEntity<PufResponseEvidence> savePufEvidence(@RequestBody PufResponseEvidenceDto dto) {
        return new ResponseEntity<>(service.savePufEvidence(dto), HttpStatus.CREATED);
    }

    @GetMapping("/puf-evidence")
    public ResponseEntity<List<PufResponseEvidence>> getPufEvidence(
            @RequestParam(defaultValue = "50") int limit,
            @RequestParam(required = false) String vehicleId) {
        return ResponseEntity.ok(service.getRecentPufEvidence(vehicleId, limit));
    }
}
