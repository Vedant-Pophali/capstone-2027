package com.capstone.fleetmanager.controller;

import com.capstone.fleetmanager.model.ArtifactRecord;
import com.capstone.fleetmanager.service.ArtifactStorageService;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

import java.util.List;
import java.util.Map;

/**
 * REST API for artifact metadata, integrity checks, retrieval, and orphan cleanup.
 */
@RestController
@RequestMapping("/api/artifacts")
public class ArtifactController {

    private final ArtifactStorageService artifactService;

    public ArtifactController(ArtifactStorageService artifactService) {
        this.artifactService = artifactService;
    }

    @GetMapping
    public ResponseEntity<List<ArtifactRecord>> list(@RequestParam(required = false) String jobId) {
        return ResponseEntity.ok(artifactService.listArtifacts(jobId));
    }

    @GetMapping("/{artifactId}")
    public ResponseEntity<ArtifactRecord> getMetadata(@PathVariable String artifactId) {
        return ResponseEntity.ok(artifactService.getMetadata(artifactId));
    }

    @GetMapping("/{artifactId}/verify")
    public ResponseEntity<Map<String, Object>> verify(@PathVariable String artifactId) {
        boolean valid = artifactService.verifyAvailability(artifactId);
        return ResponseEntity.ok(Map.of("artifactId", artifactId, "availableAndValid", valid));
    }

    @GetMapping("/{artifactId}/download")
    public ResponseEntity<byte[]> download(@PathVariable String artifactId) {
        ArtifactRecord meta = artifactService.getMetadata(artifactId);
        byte[] bytes = artifactService.retrieveBytes(artifactId);
        return ResponseEntity.ok()
                .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"" + meta.getFilename() + "\"")
                .header("X-Artifact-SHA256", meta.getSha256())
                .contentType(MediaType.parseMediaType(meta.getContentType()))
                .body(bytes);
    }

    @PostMapping("/cleanup-temp")
    public ResponseEntity<Map<String, Object>> cleanupTemp(
            @RequestParam(defaultValue = "300") long maxAgeSeconds) {
        int cleaned = artifactService.cleanupOrphanedTempFiles(maxAgeSeconds);
        return ResponseEntity.ok(Map.of("deletedTempFiles", cleaned));
    }
}
