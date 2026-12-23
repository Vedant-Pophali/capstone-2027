# PUF validation reference

This reference describes the local Docker simulation and the detailed CRP evidence endpoint. It is intended for project review; the full expected and actual responses are deliberately kept out of the operator dashboard.

## CRP fields

- **Challenge:** the 128-bit input value used by the existing Verilog PUF.
- **Expected response:** the 32-bit response enrolled for that vehicle and challenge from `data/puf_crp_export.csv`.
- **Actual response:** the 32-bit value returned by the vehicle container for the challenge.
- **Matched:** whether the actual response equals the enrolled response. The backend also checks the PUF-derived proof signature before accepting the vehicle.

For example, the checked-in export includes this row for car 101:

| Challenge | Vehicle | Expected response |
| --- | --- | --- |
| `a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5a5` | `101` | `953a9c59` |

The spoof scenario flips the first response bit. For this row, its actual response is `153a9c59`; it should be rejected and recorded with `matched: false`.

## View saved evidence

After a PUF check or spoof test, query the local-only audit endpoint:

```text
http://localhost:8080/api/audit/puf-evidence?vehicleId=101&limit=20
```

Each JSON result includes the challenge, expected response, actual response, match result, timestamp, and evidence ID. Filter by another enrolled vehicle ID (`102`–`105`) as needed. The API is bound to localhost in Compose and is separate from the dashboard audit feed.

The high-level dashboard audit trail shows only lifecycle events and outcomes. Detailed responses are stored in the audit database for review and are not sent to the dashboard.
