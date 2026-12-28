package com.capstone.fleetmanager.service;

import com.capstone.fleetmanager.model.ArtifactRecord;
import com.capstone.fleetmanager.repository.ArtifactRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.io.IOException;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;

/**
 * Manages large processing outputs & model artifacts outside the SQLite/PostgreSQL database.
 * Uses atomic write (temp file -> SHA-256 verify -> atomic move) to prevent partial artifacts.
 */
@Service
public class ArtifactStorageService {

    private static final Logger log = LoggerFactory.getLogger(ArtifactStorageService.class);

    private final ArtifactRepository artifactRepository;
    private final Path storageRoot;

    public ArtifactStorageService(
            ArtifactRepository artifactRepository,
            @Value("${artifact.storage-dir:/app/data/artifacts}") String storageDir) {
        this.artifactRepository = artifactRepository;
        this.storageRoot = Path.of(storageDir).toAbsolutePath().normalize();
        try {
            Files.createDirectories(this.storageRoot);
            Files.createDirectories(this.storageRoot.resolve(".tmp"));
        } catch (IOException ex) {
            throw new IllegalStateException("Could not initialize artifact storage dir: " + this.storageRoot, ex);
        }
    }

    public boolean isStorageWritable() {
        return Files.isDirectory(storageRoot) && Files.isWritable(storageRoot);
    }

    @Transactional
    public ArtifactRecord storeArtifact(
            String jobId,
            String modelVersionId,
            String filename,
            String contentType,
            byte[] content,
            String expectedSha256) {
        if (content == null || content.length == 0) {
            throw new IllegalArgumentException("Artifact content must not be empty.");
        }
        String safeName = sanitizeFilename(filename);
        String actualSha256 = sha256Hex(content);
        if (expectedSha256 != null && !expectedSha256.isBlank()
                && !actualSha256.equalsIgnoreCase(expectedSha256.trim())) {
            throw new IllegalArgumentException("Artifact SHA-256 mismatch (expected "
                    + expectedSha256 + ", got " + actualSha256 + ")");
        }

        String artifactId = "art-" + UUID.randomUUID();
        Path jobDir = storageRoot.resolve(sanitizeSegment(jobId != null ? jobId : "unassigned")).normalize();
        ensureInsideRoot(jobDir);
        Path targetPath = jobDir.resolve(artifactId + "_" + safeName).normalize();
        ensureInsideRoot(targetPath);

        Path tempPath = storageRoot.resolve(".tmp").resolve(artifactId + ".part").normalize();
        try {
            Files.createDirectories(jobDir);
            Files.write(tempPath, content, StandardOpenOption.CREATE_NEW, StandardOpenOption.WRITE);
            try {
                Files.move(tempPath, targetPath, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tempPath, targetPath, StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException ex) {
            try { Files.deleteIfExists(tempPath); } catch (IOException ignored) {}
            throw new IllegalStateException("Failed to persist artifact atomically: " + ex.getMessage(), ex);
        }

        ArtifactRecord record = new ArtifactRecord();
        record.setArtifactId(artifactId);
        record.setJobId(jobId);
        record.setModelVersionId(modelVersionId);
        record.setFilename(safeName);
        record.setStoragePath(storageRoot.relativize(targetPath).toString().replace('\\', '/'));
        record.setContentType(contentType != null && !contentType.isBlank() ? contentType : "application/octet-stream");
        record.setSizeBytes(content.length);
        record.setSha256(actualSha256);
        record.setStatus("AVAILABLE");
        record.setCreatedAt(Instant.now());
        ArtifactRecord saved = artifactRepository.save(record);

        log.info("[Artifact] Stored artifactId={} jobId={} size={}B sha256={}",
                artifactId, jobId, content.length, actualSha256.substring(0, 12));
        return saved;
    }

    public ArtifactRecord getMetadata(String artifactId) {
        return artifactRepository.findById(artifactId)
                .orElseThrow(() -> new IllegalArgumentException("Artifact not found: " + artifactId));
    }

    public List<ArtifactRecord> listArtifacts(String jobId) {
        if (jobId != null && !jobId.isBlank()) {
            return artifactRepository.findByJobId(jobId);
        }
        return artifactRepository.findAllByOrderByCreatedAtDesc();
    }

    public byte[] retrieveBytes(String artifactId) {
        ArtifactRecord rec = getMetadata(artifactId);
        if (!"AVAILABLE".equals(rec.getStatus())) {
            throw new IllegalStateException("Artifact is not available (status=" + rec.getStatus() + "): " + artifactId);
        }
        Path path = resolveSafe(rec.getStoragePath());
        if (!Files.isRegularFile(path)) {
            throw new IllegalStateException("Artifact file missing on disk for " + artifactId);
        }
        try {
            return Files.readAllBytes(path);
        } catch (IOException ex) {
            throw new IllegalStateException("Failed to read artifact " + artifactId, ex);
        }
    }

    public boolean verifyAvailability(String artifactId) {
        ArtifactRecord rec = getMetadata(artifactId);
        Path path = resolveSafe(rec.getStoragePath());
        if (!Files.isRegularFile(path)) return false;
        try {
            byte[] bytes = Files.readAllBytes(path);
            return bytes.length == rec.getSizeBytes() && sha256Hex(bytes).equalsIgnoreCase(rec.getSha256());
        } catch (IOException ex) {
            return false;
        }
    }

    /**
     * Deletes abandoned `.part` temp files older than `maxAgeSeconds`.
     */
    public int cleanupOrphanedTempFiles(long maxAgeSeconds) {
        Path tmpDir = storageRoot.resolve(".tmp");
        if (!Files.isDirectory(tmpDir)) return 0;
        Instant cutoff = Instant.now().minusSeconds(Math.max(0, maxAgeSeconds));
        int deleted = 0;
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(tmpDir, "*.part")) {
            for (Path file : stream) {
                Instant mtime = Files.getLastModifiedTime(file).toInstant();
                if (mtime.isBefore(cutoff)) {
                    Files.deleteIfExists(file);
                    deleted++;
                }
            }
        } catch (IOException ex) {
            log.warn("[Artifact] Temp cleanup error: {}", ex.getMessage());
        }
        if (deleted > 0) {
            log.info("[Artifact] Cleaned up {} abandoned temp file(s)", deleted);
        }
        return deleted;
    }

    private Path resolveSafe(String relativePath) {
        Path resolved = storageRoot.resolve(relativePath).normalize();
        ensureInsideRoot(resolved);
        return resolved;
    }

    private void ensureInsideRoot(Path candidate) {
        if (!candidate.startsWith(storageRoot)) {
            throw new SecurityException("Artifact path traversal blocked: " + candidate);
        }
    }

    private static String sanitizeFilename(String name) {
        if (name == null || name.isBlank()) return "model.pth";
        String base = Path.of(name).getFileName().toString();
        if (base.contains("..") || !base.equals(name.replace('\\', '/').substring(name.replace('\\', '/').lastIndexOf('/') + 1))) {
            throw new IllegalArgumentException("Unsafe artifact filename: " + name);
        }
        return base;
    }

    private static String sanitizeSegment(String segment) {
        return segment.replaceAll("[^a-zA-Z0-9._-]", "_");
    }

    private static String sha256Hex(byte[] bytes) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
        } catch (Exception ex) {
            throw new IllegalStateException("SHA-256 unavailable", ex);
        }
    }
}
