package com.capstone.fleetmanager.repository;

import com.capstone.fleetmanager.model.ArtifactRecord;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface ArtifactRepository extends JpaRepository<ArtifactRecord, String> {
    List<ArtifactRecord> findByJobId(String jobId);
    List<ArtifactRecord> findByStatusOrderByCreatedAtDesc(String status);
    List<ArtifactRecord> findAllByOrderByCreatedAtDesc();
}
