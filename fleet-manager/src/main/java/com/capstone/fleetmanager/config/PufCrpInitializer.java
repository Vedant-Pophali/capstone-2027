package com.capstone.fleetmanager.config;

import com.capstone.fleetmanager.model.ChallengeResponsePair;
import com.capstone.fleetmanager.repository.CrpRepository;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.CommandLineRunner;
import org.springframework.stereotype.Component;

import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Optional;
import java.math.BigInteger;

/** Imports the existing Verilog-generated fleet CRPs into the backend on first startup. */
@Component
public class PufCrpInitializer implements CommandLineRunner {
    private static final Logger log = LoggerFactory.getLogger(PufCrpInitializer.class);
    private static final String[] VEHICLE_IDS = {"101", "102", "103", "104", "105"};

    private final CrpRepository repository;
    private final Path csvPath;

    public PufCrpInitializer(CrpRepository repository,
            @Value("${puf.crp-file:/app/data/puf_crp_export.csv}") String csvPath) {
        this.repository = repository;
        this.csvPath = Path.of(csvPath);
    }

    @Override
    public void run(String... args) throws Exception {
        if (!Files.isRegularFile(csvPath)) {
            throw new IllegalStateException("Verilog PUF CRP export not found: " + csvPath);
        }

        List<String> rows = Files.readAllLines(csvPath);
        if (rows.size() < 2) throw new IllegalStateException("Verilog PUF CRP export is empty: " + csvPath);

        List<String[]> crpRows = rows.subList(1, rows.size()).stream()
                .map(row -> row.trim().split(","))
                .filter(values -> values.length >= 6)
                .toList();
        List<ChallengeResponsePair> changedPairs = new ArrayList<>();
        List<ChallengeResponsePair> newPairs = new ArrayList<>();

        for (int profile = 0; profile < VEHICLE_IDS.length; profile++) {
            String vehicleId = VEHICLE_IDS[profile];
            for (ChallengeResponsePair existing : repository.findByVehicleId(vehicleId)) {
                if (existing.getExpectedResponse() == null) {
                    String response = responseFor(existing.getChallenge(), profile, crpRows);
                    existing.setExpectedResponse(response);
                    existing.setExpectedResponseHash(sha256Hex(response));
                    changedPairs.add(existing);
                }
            }
        }

        for (String[] values : crpRows) {
            String challenge = values[0].toLowerCase();
            for (int i = 0; i < VEHICLE_IDS.length; i++) {
                String vehicleId = VEHICLE_IDS[i];
                Optional<ChallengeResponsePair> existing = repository.findByVehicleIdAndChallenge(vehicleId, challenge);
                if (existing.isPresent()) {
                    ChallengeResponsePair pair = existing.get();
                    pair.setExpectedResponse(values[i + 1].toLowerCase());
                    pair.setExpectedResponseHash(sha256Hex(values[i + 1]));
                    newPairs.add(pair);
                } else {
                    newPairs.add(new ChallengeResponsePair(vehicleId, challenge, values[i + 1].toLowerCase(), sha256Hex(values[i + 1])));
                }
            }
        }
        repository.saveAll(changedPairs);
        repository.saveAll(newPairs);
        log.info("Loaded {} Verilog-generated CRPs and enriched {} existing CRPs from {}",
                newPairs.size(), changedPairs.size(), csvPath);
    }

    private static String sha256Hex(String responseHex) throws Exception {
        byte[] response = HexFormat.of().parseHex(responseHex.trim());
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(response));
    }

    private static String responseFor(String challenge, int profile, List<String[]> crpRows) throws Exception {
        String normalizedChallenge = challenge.toLowerCase();
        for (String[] row : crpRows) {
            if (row[0].equalsIgnoreCase(normalizedChallenge)) return row[profile + 1].toLowerCase();
        }
        int index;
        if (normalizedChallenge.matches("[0-9]{1,10}")) {
            index = (int) (Long.parseLong(normalizedChallenge) % crpRows.size());
        } else {
            byte[] digest = MessageDigest.getInstance("MD5").digest(challenge.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            index = new BigInteger(1, digest).mod(BigInteger.valueOf(crpRows.size())).intValue();
        }
        return crpRows.get(index)[profile + 1].toLowerCase();
    }
}
