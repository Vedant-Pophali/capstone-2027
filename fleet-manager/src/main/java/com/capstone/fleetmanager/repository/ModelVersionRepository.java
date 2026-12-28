package com.capstone.fleetmanager.repository;

import com.capstone.fleetmanager.model.ModelVersion;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;
import java.util.Optional;

public interface ModelVersionRepository extends JpaRepository<ModelVersion, String> {
    Optional<ModelVersion> findByJobId(String jobId);
    List<ModelVersion> findByParentVersionId(String parentVersionId);
    List<ModelVersion> findAllByOrderByCreatedAtDesc();
}
