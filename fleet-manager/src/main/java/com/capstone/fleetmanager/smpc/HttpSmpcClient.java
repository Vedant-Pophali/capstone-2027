package com.capstone.fleetmanager.smpc;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

import java.time.Duration;

/**
 * HTTP REST adapter for the independently owned SMPC processing component.
 * Enabled with `smpc.mode=http` and `smpc.service-url=<url>`.
 */
@Component
@ConditionalOnProperty(name = "smpc.mode", havingValue = "http")
public class HttpSmpcClient implements SmpcClient {

    private static final Logger log = LoggerFactory.getLogger(HttpSmpcClient.class);
    private final RestClient client;
    private final String serviceUrl;

    public HttpSmpcClient(
            RestClient.Builder builder,
            @Value("${smpc.service-url:http://smpc-service:8090}") String serviceUrl,
            @Value("${smpc.timeout-seconds:5}") int timeoutSeconds) {
        this.serviceUrl = serviceUrl;
        SimpleClientHttpRequestFactory factory = new SimpleClientHttpRequestFactory();
        factory.setConnectTimeout((int) Duration.ofSeconds(timeoutSeconds).toMillis());
        factory.setReadTimeout((int) Duration.ofSeconds(timeoutSeconds).toMillis());
        this.client = builder.baseUrl(serviceUrl).requestFactory(factory).build();
        log.info("[SMPC] HttpSmpcClient configured targeting {} (timeout={}s)", serviceUrl, timeoutSeconds);
    }

    @Override
    public SmpcHandoffResponse submitForProcessing(SmpcHandoffRequest request) {
        try {
            SmpcHandoffResponse response = client.post()
                    .uri("/api/smpc/jobs")
                    .body(request)
                    .retrieve()
                    .body(SmpcHandoffResponse.class);
            if (response == null) {
                throw new SmpcUnavailableException("SMPC component returned an empty handoff response.");
            }
            return response;
        } catch (ResourceAccessException ex) {
            throw new SmpcUnavailableException("SMPC_TIMEOUT_OR_UNREACHABLE",
                    "Failed to reach SMPC component at " + serviceUrl + ": " + ex.getMessage(), ex);
        } catch (Exception ex) {
            throw new SmpcUnavailableException("SMPC_HTTP_ERROR",
                    "SMPC handoff call failed: " + ex.getMessage(), ex);
        }
    }

    @Override
    public SmpcStatusResponse getProcessingStatus(String smpcJobId, String submissionId) {
        try {
            SmpcStatusResponse response = client.get()
                    .uri(uriBuilder -> uriBuilder.path("/api/smpc/jobs/{jobId}")
                            .queryParam("submissionId", submissionId)
                            .build(smpcJobId))
                    .retrieve()
                    .body(SmpcStatusResponse.class);
            if (response == null) {
                throw new SmpcUnavailableException("SMPC component returned an empty status response.");
            }
            return response;
        } catch (ResourceAccessException ex) {
            throw new SmpcUnavailableException("SMPC_TIMEOUT_OR_UNREACHABLE",
                    "Failed to poll SMPC status at " + serviceUrl + ": " + ex.getMessage(), ex);
        } catch (Exception ex) {
            throw new SmpcUnavailableException("SMPC_HTTP_ERROR",
                    "SMPC status query failed: " + ex.getMessage(), ex);
        }
    }

    @Override
    public SmpcHealthStatus checkHealth() {
        try {
            SmpcHealthStatus status = client.get()
                    .uri("/api/smpc/health")
                    .retrieve()
                    .body(SmpcHealthStatus.class);
            return status != null ? status : new SmpcHealthStatus(false, "http", "Empty health response");
        } catch (Exception ex) {
            return new SmpcHealthStatus(false, "http", "SMPC unreachable: " + ex.getMessage());
        }
    }
}
