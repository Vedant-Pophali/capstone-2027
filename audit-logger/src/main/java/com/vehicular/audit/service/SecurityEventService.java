package com.vehicular.audit.service;

import com.vehicular.audit.dto.SecurityEventDto;
import com.vehicular.audit.entity.SecurityEvent;
import com.vehicular.audit.repository.SecurityEventRepository;
import com.vehicular.audit.dto.PufResponseEvidenceDto;
import com.vehicular.audit.entity.PufResponseEvidence;
import com.vehicular.audit.repository.PufResponseEvidenceRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.data.domain.PageRequest;

import java.util.List;

@Service
public class SecurityEventService {

    private static final Logger logger = LoggerFactory.getLogger(SecurityEventService.class);
    private final SecurityEventRepository repository;
    private final PufResponseEvidenceRepository evidenceRepository;

    public SecurityEventService(SecurityEventRepository repository, PufResponseEvidenceRepository evidenceRepository) {
        this.repository = repository;
        this.evidenceRepository = evidenceRepository;
    }

    public SecurityEventDto saveEvent(SecurityEventDto dto) {
        logger.info("Received security event for vehicle: {}", dto.getVehicleId());
        
        SecurityEvent event = new SecurityEvent(
            dto.getVehicleId(),
            dto.getEventType(),
            dto.getTimestamp(),
            dto.getSignature(),
            dto.getDetails()
        );
        
        SecurityEvent savedEvent = repository.save(event);
        
        logger.info("Successfully persisted security event '{}' with ID: {}", savedEvent.getEventType(), savedEvent.getId());
        
        return dto;
    }

    public List<SecurityEvent> getRecentEvents(String vehicleId, int limit) {
        PageRequest page = PageRequest.of(0, Math.max(1, Math.min(limit, 200)));
        if (vehicleId == null || vehicleId.isBlank()) {
            return repository.findAllByOrderByIdDesc(page);
        }
        return repository.findByVehicleIdOrderByIdDesc(vehicleId, page);
    }

    public PufResponseEvidence savePufEvidence(PufResponseEvidenceDto dto) {
        if (dto.getVehicleId() == null || dto.getChallenge() == null
                || dto.getExpectedResponse() == null || dto.getActualResponse() == null) {
            throw new IllegalArgumentException("Vehicle, challenge, expected response, and actual response are required");
        }
        if (!dto.getChallenge().matches("(?i)([0-9a-f]{32}|[0-9]{1,10})")
                || !dto.getExpectedResponse().matches("(?i)[0-9a-f]{8}")
                || !dto.getActualResponse().matches("(?i)[0-9a-f]{8}")) {
            throw new IllegalArgumentException("Evidence must contain a Verilog challenge (128-bit hex or numeric seed) and two 32-bit responses in hexadecimal");
        }
        PufResponseEvidence evidence = new PufResponseEvidence(
                dto.getVehicleId(), dto.getChallenge().toLowerCase(),
                dto.getExpectedResponse().toLowerCase(), dto.getActualResponse().toLowerCase(),
                dto.isMatched(), dto.getTimestamp());
        return evidenceRepository.save(evidence);
    }

    public List<PufResponseEvidence> getRecentPufEvidence(String vehicleId, int limit) {
        PageRequest page = PageRequest.of(0, Math.max(1, Math.min(limit, 200)));
        if (vehicleId == null || vehicleId.isBlank()) return evidenceRepository.findAllByOrderByIdDesc(page);
        return evidenceRepository.findByVehicleIdOrderByIdDesc(vehicleId, page);
    }
}
