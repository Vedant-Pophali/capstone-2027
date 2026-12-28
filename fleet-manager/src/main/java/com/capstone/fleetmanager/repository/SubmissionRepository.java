package com.capstone.fleetmanager.repository;

import com.capstone.fleetmanager.model.SubmissionRecord;
import com.capstone.fleetmanager.model.SubmissionStatus;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Collection;
import java.util.List;

public interface SubmissionRepository extends JpaRepository<SubmissionRecord, String> {
    List<SubmissionRecord> findByVehicleIdOrderByCreatedAtDesc(String vehicleId);
    List<SubmissionRecord> findByStatusOrderByCreatedAtAsc(SubmissionStatus status);
    List<SubmissionRecord> findByStatusInOrderByCreatedAtAsc(Collection<SubmissionStatus> statuses);
    List<SubmissionRecord> findAllByOrderByCreatedAtDesc();
}
