# December 9 three-slot stored-evidence review

Extends PR447's bounded read-only reader; no collector, supplier request, deployment or policy change. Input is an independently supplied, permitted ATP/Challenger source CSV and its existing licensed_fixture_census manifest. The separate exact-byte SHA256-bound slot manifest uses version DEC09_THREE_SLOT_STORED_REVIEW_V1, source_csv_sha256, source_manifest_sha256, books (exact feed keys bet365, 1xbet, pinnacle+30), slots (exactly three consecutive UTC hour starts). Each slot has scheduled_at, state, cutoff, deployed_sha, execution_reference. COMPLETED/FAILED require actual cutoff, full SHA and execution reference; MISSED/UNKNOWN use null execution fields. No fabricated cutoff. Keep private artifacts outside GitHub.

Run with restricted read-only TENNIS_DATABASE_URL:
```sh
python -m sports_edge_tennis.validation.acquisition_three_slot_review --csv /secure/roster.csv --source-manifest /secure/source.json --slots /secure/slots.json --slots-sha256 <independent-exact-bytes-digest>
```

One row per source main-draw fixture/feed/slot even if unmapped, ambiguous, failed or missed. Exact source mappings use cutoff-visible created_at; duplicate canonical mappings across independent source IDs are ambiguous. Within each executed slot, mapping and stored evidence reads share a read-only repeatable-read transaction. Stored raw window starts one hour before slot; old observations are not attributed to a new request. This does not independently verify ordered identity, edition, supplier response scope, original forecast/decision clocks, provider generation, commit visibility, custody, or complete official coverage. The actual independent roster, external references and full rev3 eight-group evidence remain required; do not certify on this output alone.
