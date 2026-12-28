package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.model.ModelVersion;
import com.capstone.fleetmanager.repository.ModelVersionRepository;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * REST API for model version metadata and lineage queries.
 */
@RestController
@RequestMapping("/api/models")
public class ModelController {

    private final ModelVersionRepository modelRepository;

    public ModelController(ModelVersionRepository modelRepository) {
        this.modelRepository = modelRepository;
    }

    @GetMapping
    public ResponseEntity<List<ModelVersion>> list() {
        return ResponseEntity.ok(modelRepository.findAllByOrderByCreatedAtDesc());
    }

    @GetMapping("/{versionId}")
    public ResponseEntity<ModelVersion> get(@PathVariable String versionId) {
        return modelRepository.findById(versionId)
                .map(ResponseEntity::ok)
                .orElseGet(() -> ResponseEntity.notFound().build());
    }

    @GetMapping("/by-job/{jobId}")
    public ResponseEntity<ModelVersion> getByJob(@PathVariable String jobId) {
        return modelRepository.findByJobId(jobId)
                .map(ResponseEntity::ok)
                .orElseGet(() -> ResponseEntity.notFound().build());
    }
}
