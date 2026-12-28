package com.capstone.fleetmanager.repository;

import com.capstone.fleetmanager.model.SubmissionEvent;
import org.springframework.data.jpa.repository.JpaRepository;

import java.util.List;

public interface SubmissionEventRepository extends JpaRepository<SubmissionEvent, Long> {
    List<SubmissionEvent> findBySubmissionIdOrderByIdAsc(String submissionId);
}
