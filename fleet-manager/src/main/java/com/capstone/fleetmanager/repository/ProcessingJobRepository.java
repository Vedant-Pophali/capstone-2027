package com.capstone.fleetmanager.repository;

import com.capstone.fleetmanager.model.JobStatus;
import com.capstone.fleetmanager.model.ProcessingJob;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.Collection;
import java.util.List;
import java.util.Optional;

public interface ProcessingJobRepository extends JpaRepository<ProcessingJob, String> {
    Optional<ProcessingJob> findByIdempotencyKey(String idempotencyKey);
    List<ProcessingJob> findByStatusOrderByCreatedAtAsc(JobStatus status);
    List<ProcessingJob> findByStatusInOrderByCreatedAtAsc(Collection<JobStatus> statuses);
    List<ProcessingJob> findAllByOrderByCreatedAtDesc();
}
