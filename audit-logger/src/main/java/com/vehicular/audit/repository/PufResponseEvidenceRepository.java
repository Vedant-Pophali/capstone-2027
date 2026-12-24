package com.vehicular.audit.repository;

import com.vehicular.audit.entity.PufResponseEvidence;
import org.springframework.data.domain.Pageable;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface PufResponseEvidenceRepository extends JpaRepository<PufResponseEvidence, Long> {
    List<PufResponseEvidence> findAllByOrderByIdDesc(Pageable pageable);
    List<PufResponseEvidence> findByVehicleIdOrderByIdDesc(String vehicleId, Pageable pageable);
}
