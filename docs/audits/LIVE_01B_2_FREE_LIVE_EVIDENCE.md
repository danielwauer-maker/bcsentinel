# LIVE-01B.2 — Free report evidence contract

Integration base `db6268920a2dfcda5b01d678790eb1532723e108` was verified against `origin/staging`. It matches the audited base. The audit is PR #227 at `456673987b6789875bde13dcd4eb9c8fcada7c5a`. The current renderer reference is sentinel-assessment-atlas PR #3 at `128d59eb0879caa361e6b1dbe7eab590277be626`. Resolve the implementation SHA from the draft PR head or the Git commit that carries this document and pass that full SHA to the acceptance script.

## Endpoint and access

Use `GET /account/reports/free/{scan_id}/evidence/v2?company_id={company_guid}` with the existing Free-scoped bearer from the one-time exchange. The separate path isolates `free-live-evidence-v2` from the strict V1 response schema. The V1 endpoint and Full, Validation and Monitoring routes continue to use their existing contracts. The report payload comprises a typed aggregate allowlist.

The authorization sequence checks the V2 access flag, bearer type, expiry, variant, scan and company. It then verifies active tenant, registered and stored company, and original Free eligibility through the existing services. A different tenant, different company or ineligible scan is denied before evidence is disclosed. Failed, cancelled, expired and non-finalized scans are ineligible under the original Free rule. A valid grant with absent historical evidence receives HTTP 200 and `evidence.status=unavailable`. Detected corruption or incompatibility in stored evidence returns HTTP 409 with `FREE_REPORT_EVIDENCE_INVALID`. The error reveals neither the underlying evidence nor its check codes. Successful responses use private no-store caching. The GET path only issues reads and never creates a scope snapshot, archive, grant, scan or evidence record.

`load_bound_scan_evidence` uses the existing ingest schemas, pinned catalog and catalog fingerprint. It verifies the canonical stored JSON bytes, SHA-256, schema, version and row/payload binding. It validates expected checks and selected modules, observation identities and outcomes, lifecycle and timestamp bounds, and per-code finding counts for successful sync. The result timestamp and observed row timestamp are kept separate. An observed row can be inserted after the completion time in the same commit, and a server-side run start can be recorded at final sync after BC's observations. The lower bound is the frozen acceptance time or the run's creation time where no expectation exists. Hash checking detects inconsistent bytes. It provides no independent BC attestation and cannot independently reconstruct `sync_sha256` without the original upload.

## Contract matrix

All fields in the typed response are required except fixed tags with declared defaults. Serialized responses include those tags and explicitly serialize nulls. Metrics carry `value`, `quality`, `source` and `calculation_version`. `authoritative` refers to the stored fact labeled in `source`. `derived` describes a documented calculation. `unavailable` means the needed evidence is absent or insufficient. `ambiguous` means the stored inputs do not support the stated interpretation. `legacy_default` means an observed value or classification might be a software default. A null value never counts as zero. A missing required field invalidates the response. An empty list requires a completed, evaluated collection with no items.

| Fields | Source and interpretation |
| --- | --- |
| `identity` | Scan/tenant/registered-company binding after scoped authorization. |
| `scan_status`, `scan_time_utc`, company and environment labels | Persisted run status and labels and stored source scan timestamp. Missing labels return null. The timestamp is the producer's scan time, and the response makes no claim about the customer's local time. |
| `evidence` | Integrity `verified` refers to the supplied stored components. `not_checked` means neither blob existed. `complete` means an exact expectation exists, every selected check has a reconciled successful terminal observation, and the run completed without warnings. `partial` includes single-source, incomplete or warning-bearing evidence. Proof of selected coverage does not extend to disabled or not-applicable checks. |
| `scope` and `scope.modules` | Reads the highest stored **auto** scope and verifies its binding, module set, decisions, counts and score consistency. `enabled_for_scan` comes only from the sealed expectation. Profile-based usage is separate, with `active`, `not_detected` and `unknown` as observed detection states. Legacy compatibility inference yields null usage and inclusion metrics. A finalized confirmed scope is outside this Free projection. |
| `metrics.data_health_score` | Stored bounded BC score for a finalized run. The score is required on original sync. Its source methodology is included only with a verified expectation. Both 0 and 100 are preserved. |
| `metrics.auto_scope_score` | Stored preliminary snapshot score for usage detection with included modules. It is the snapshot's derived equal-weight score. The quality does not reattest the original per-module values. Legacy and no-inclusion fallback yield null. |
| `finding_count`, `severity`, `affected_occurrences` | Counts of stored finding rows, persisted severity bins and summed affected counts when selected coverage is complete. Unknown severity or invalid counts make the affected metric ambiguous. Occurrences may overlap. |
| `records_profiled` | Positive stored total that reconciles to the 13 profile columns. This is the aggregate table population. It does not measure individually traversed records. Zero may be a historical default. |
| `risk_areas` | Up to five aggregate areas from recognized stored category aliases, ordered by severity, finding count and area. No unsupported category guesses, check codes, titles, identities or per-finding information. Unknown category, severity or counts make the area summary ambiguous. |
| `impact_band` | Current V1 thresholds applied to the sum of persisted finding impact amounts from a complete result. A zero stored for a finding can be a default and makes the band unavailable as `legacy_default`. A verified empty finding set yields the low band. The existing `source` value `scan_issues.estimated_impact_eur` identifies the modeled aggregate's provenance and contains no individual value. It is retained as the documented V2 source identifier. No amounts, parameters, conversions or savings are disclosed. |
| `test_data` | This producer has no authoritative marker for general Free scans. Reports explicitly classify it as unknown. |

| Check field | Meaning |
| --- | --- |
| `catalog_count` | Size of the validated catalog from the sealed expectation. |
| `selected_count` | Number of enabled checks in the sealed expectation. V1 `checks_count` is never used. |
| `started_count` | Null. Terminal observations do not cover the full set of starts. |
| `completed_count` | Observed executed checks with terminal outcomes PASS, FINDINGS or FAILED. It excludes SKIPPED and NOT_EXECUTED. |
| `successful_count` | Observed PASS plus FINDINGS. |
| `skipped_count` | Explicit SKIPPED observations. Zero is proven where a complete expectation contains no disabled checks. Other omissions are unknown. |
| `failed_count` | Observed FAILED. A complete successful selected set supports zero. |
| `not_executed_count` | Explicit NOT_EXECUTED. A complete successful selected set supports zero. |
| `not_applicable_count` | Null. SKIPPED provides no applicability reason. |
| `unknown_count` | Count of selected checks missing an observation when both components exist. Null if either is absent. |

Observed counts in a partial response are lower bounds. A missing positive observation usually leaves its count null. The explicit skipped and not-executed outcomes come from the known source schema. Applicability remains unknown. Module usage labels `not_detected` and `unknown` are distinct from not applicable and not checked.

## Example response fragments

Complete selected coverage, with an explicit observed skip outside the selection.

```json
{
  "contract_version": "free-live-evidence-v2",
  "evidence": {"status":"complete","expectation_schema":"bc-scan-expectation-v2","execution_schema":"bc-check-execution-partial-v1","integrity":"verified","catalog_version":"bc-check-catalog-1.0.2.57","methodology_version":"bc-deep-scan-1.0.2.58"},
  "checks": {"catalog_count":199,"selected_count":2,"started_count":null,"completed_count":2,"successful_count":2,"skipped_count":1,"failed_count":0,"not_executed_count":0,"not_applicable_count":null,"unknown_count":0}
}
```

Partial observations. Counts from the observed subset have explicit coverage semantics.

```json
{
  "contract_version": "free-live-evidence-v2",
  "evidence": {"status":"partial","expectation_schema":"bc-scan-expectation-v2","execution_schema":"bc-check-execution-partial-v1","integrity":"verified","catalog_version":"bc-check-catalog-1.0.2.57","methodology_version":"bc-deep-scan-1.0.2.58"},
  "checks": {"catalog_count":199,"selected_count":2,"started_count":null,"completed_count":1,"successful_count":1,"skipped_count":null,"failed_count":null,"not_executed_count":null,"not_applicable_count":null,"unknown_count":1}
}
```

Historical result with neither stored evidence object.

```json
{
  "contract_version": "free-live-evidence-v2",
  "evidence": {"status":"unavailable","expectation_schema":null,"execution_schema":null,"integrity":"not_checked","catalog_version":null,"methodology_version":null},
  "checks": {"catalog_count":null,"selected_count":null,"started_count":null,"completed_count":null,"successful_count":null,"skipped_count":null,"failed_count":null,"not_executed_count":null,"not_applicable_count":null,"unknown_count":null}
}
```

## Verification and renderer integration

The synthetic tests exercise valid and inconsistent persisted evidence, the one-time exchange and scoped authorization, expiry, unavailable history, score and fallback semantics, Free access boundaries and absence of GET writes. The Windows handoff also runs existing Free, Full, Validation, Monitoring, scope and scan-ingest regressions. The Linux environment lacks the Windows interpreter required by AGENTS.md. Automated Python acceptance is pending. PostgreSQL-specific concurrency cases are explicitly skipped in the isolated SQLite Windows test run. BC/PostgreSQL runtime acceptance is separate.

Local static checks passed for the seven changed Python files, the three JSON examples and the Windows test paths. An exact source comparison confirmed that the shared ingress schemas, scan handlers and V1 render handler retain their previous definitions. `git diff --check` passed. The PowerShell script itself still requires a Windows run.

Run the exact PR head using PowerShell 7. The source checkout needs its AGENTS.md Windows interpreter. The script creates an isolated detached checkout, venv and SQLite test database, logs each command, preserves the source tree, and emits JUnit results and a PASS/FAIL summary. The isolated Python executes from its own `backend\.venv\Scripts\python.exe`.

```powershell
pwsh -NoProfile -File .\scripts\Test-Live01B2FreeEvidence.ps1 -Commit '<full-pr-head-sha>'
```

The renderer should add a strict validator for the versioned schema and compare identity against its existing grant before presentation. Use the existing scope and score labels only for the corresponding evidenced values. Label successful observations explicitly, handle partial coverage and nulls, and keep the existing fail-closed gate where the frozen layout cannot express a value truthfully. Verify browser expiry and DOM removal after rendering. No renderer changes are delivered here.
