package com.capstone.fleetmanager.fl;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

import java.time.Duration;

/**
 * HTTP REST adapter communicating with the Python Flower FL runner service.
 */
@Component
public class HttpFlClient implements FlClient {

    private static final Logger log = LoggerFactory.getLogger(HttpFlClient.class);
    private final RestClient client;
    private final String serviceUrl;

    public HttpFlClient(
            RestClient.Builder builder,
            @Value("${fl.service-url:http://fl-service:8085}") String serviceUrl,
            @Value("${fl.timeout-seconds:10}") int timeoutSeconds) {
        this.serviceUrl = serviceUrl;
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout((int) Duration.ofSeconds(timeoutSeconds).toMillis());
        factory.setReadTimeout((int) Duration.ofSeconds(timeoutSeconds).toMillis());
        this.client = builder.baseUrl(serviceUrl).requestFactory(factory).build();
        log.info("[FL] HttpFlClient configured targeting {} (timeout={}s)", serviceUrl, timeoutSeconds);
    }

    @Override
    public FlJobResponse startJob(FlJobRequest request) {
        try {
            FlJobResponse resp = client.post()
                    .uri("/api/fl/jobs")
                    .body(request)
                    .retrieve()
                    .body(FlJobResponse.class);
            if (resp == null) {
                throw new FlUnavailableException("FL service returned empty response for job " + request.jobId());
            }
            return resp;
        } catch (ResourceAccessException ex) {
            throw new FlUnavailableException("FL_TIMEOUT_OR_UNREACHABLE",
                    "Cannot reach FL service at " + serviceUrl + ": " + ex.getMessage(), ex);
        } catch (Exception ex) {
            throw new FlUnavailableException("FL_HTTP_ERROR",
                    "FL job start failed: " + ex.getMessage(), ex);
        }
    }

    @Override
    public FlStatusResponse getJobStatus(String flJobId) {
        try {
            FlStatusResponse resp = client.get()
                    .uri("/api/fl/jobs/{flJobId}", flJobId)
                    .retrieve()
                    .body(FlStatusResponse.class);
            if (resp == null) {
                throw new FlUnavailableException("FL service returned empty status for " + flJobId);
            }
            return resp;
        } catch (ResourceAccessException ex) {
            throw new FlUnavailableException("FL_TIMEOUT_OR_UNREACHABLE",
                    "Cannot poll FL status at " + serviceUrl + ": " + ex.getMessage(), ex);
        } catch (Exception ex) {
            throw new FlUnavailableException("FL_HTTP_ERROR",
                    "FL status poll failed: " + ex.getMessage(), ex);
        }
    }

    @Override
    public byte[] downloadArtifact(String flJobId) {
        try {
            byte[] data = client.get()
                    .uri("/api/fl/jobs/{flJobId}/artifact", flJobId)
                    .retrieve()
                    .body(byte[].class);
            if (data == null || data.length == 0) {
                throw new FlUnavailableException("FL_ARTIFACT_EMPTY", "FL service returned empty artifact for " + flJobId, null);
            }
            return data;
        } catch (FlUnavailableException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new FlUnavailableException("FL_ARTIFACT_DOWNLOAD_FAILED",
                    "Failed to download artifact for FL job " + flJobId + ": " + ex.getMessage(), ex);
        }
    }

    @Override
    public FlHealthStatus checkHealth() {
        try {
            FlHealthStatus status = client.get()
                    .uri("/api/fl/health")
                    .retrieve()
                    .body(FlHealthStatus.class);
            return status != null ? status : new FlHealthStatus(false, "unknown", false, false, "Empty health response");
        } catch (Exception ex) {
            return new FlHealthStatus(false, "unavailable", false, false, "FL service unreachable: " + ex.getMessage());
        }
    }
}
