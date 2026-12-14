# CSV Differ Enhancement Plan

## 1. Goal

Replace the current pandas implementation with a maintainable, scalable CSV comparison utility that:

- Loads two CSV files and identifies exact, partial, and unmatched rows.
- Supports primary keys and configurable comparison fields.
- Supports multiple field-matching strategies.
- Writes one flat CSV report containing left row data, right row data, match status, and percentage.
- Handles millions of rows with bounded memory and parallel processing.
- Preserves the existing command-line interface where practical.

## 2. Current State

The initial repository had a pandas/NumPy implementation, a shell-based smoke test,
and no dependency manifest or formal configuration file. The current implementation
uses PySpark, JSON configuration, `pyproject.toml`/`uv.lock`, and pytest. The legacy
`test/test.bat` and sample data remain available for compatibility checks.

## 3. Recommended Architecture

Use Apache Spark/PySpark as the primary engine because the requirement is to scale to millions of rows and the repository plan already calls for Spark. Use a small CSV utility wrapper rather than storing large intermediate frames in Python.

Design the implementation around these modules in `src/`:

- `csvdiffer.py`: CLI entry point and orchestration.
- `config.py`: configuration loading, defaults, and validation.
- `io.py`: CSV schema inference and report writing.
- `matching.py`: exact and fuzzy matching functions.
- `report.py`: result assembly and output formatting.
- `models.py`: typed configuration and internal result models.

Keep the public behavior straightforward:

```text
csvdiffer.py [options] input1.csv input2.csv
```

For a local Spark installation, this will run in local mode. Spark session configuration must be injected or overridable for larger deployments.

## 4. Configuration

Add a JSON or YAML configuration file. JSON is preferred first because it requires no additional parser dependency.

Example:

```json
{
  "csv": {
    "input_separator": ",",
    "left_separator": ",",
    "right_separator": ";",
    "output_separator": ","
  },
  "primary_keys": {
    "left": ["productno", "productname"],
    "right": ["productno", "productname"]
  },
  "comparison_fields": {
    "left": ["productquantity", "productprice"],
    "right": ["productquantity", "productprice"]
  },
  "matching": {
    "algorithm": "levenshtein",
    "case_sensitive": false,
    "trim": true,
    "null_as_empty": true,
    "first_character_must_match": false,
    "partial_threshold": 0.0,
    "max_candidate_pairs": 1000000
  },
  "output": {
    "percentage_scale": 2,
    "include_unmatched": true
  }
}
```

Rules:

- The input-file separator is configurable with `csv.input_separator` and defaults to comma. `csv.left_separator` and `csv.right_separator` optionally override it per input file; the output report has its own `csv.output_separator`.
- Each separator must be exactly one character.
- The legacy `-s, --sep` option sets the shared input separator; side-specific CLI options override it, and CLI values override configuration values.
- Output separator configuration affects only the report and defaults to comma.
- Primary keys may be column names or zero-based positions.
- Left and right primary-key lists may differ only when mapped by position.
- Comparison fields default to all non-primary-key columns found in both files.
- Primary-key fields are included automatically in the comparison set.
- When no primary key is supplied, exact matching compares every selected comparison field and partial matching uses a controlled cross join.
- Configuration may be overridden by CLI arguments.
- Unknown columns, duplicate primary-key mappings, duplicate output names, and mismatched field counts must fail with an actionable error.
- Missing configuration fields use documented defaults.

Retain the following CLI options:

- `-s, --sep`
- `--file1-sep`
- `--file2-sep`
- `--output-sep`
- `-o, --outfile`
- `-k, --file1-keycols`
- `-c, --file2-keycols`
- `--config`
- `--matching-algorithm`
- `--partial-threshold`
- `--max-candidate-pairs`

The existing positional arguments remain: left CSV and right CSV.

## 5. Row and Schema Handling

Before matching:

1. Read both CSV files with inferred or explicitly supplied schemas, using each input's configured separator.
2. Add a left-only origin row number starting at 1.
3. Add a right-only origin row number starting at 1.
4. Preserve original strings and compare after configurable normalization.
5. Use unique internal IDs instead of overwriting source rows.
6. Protect Spark output from nested or ambiguous column names.
7. Treat null and empty consistently according to configuration.
8. Do not coalesce every input row into a Python object.

Use a canonical schema with stable internal names for left and right columns. Public output names remain compatible with the sample report:

```text
file1_col_num,
file1_<column1>, ..., file1_<columnN>,
matching_percentage,
file2_<column1>, ..., file2_<columnN>,
file2_col_num
```

An optional `match_status` column is not required to preserve backward compatibility, but is desirable for machine-readable output and should be included only if requested by configuration.

## 6. Matching Semantics

### 6.1 Exact matching

- First, normalize selected fields for exact comparison.
- Join exact rows on primary keys where both primary-key mappings exist.
- With no primary key, join on the full selected comparison key.
- A 100% match is exact across every configured comparison field.
- Duplicate keys require one-to-one matching only:
  - Order both sides by origin row number.
  - Match the earliest unmatched left row to the earliest unmatched right row.
  - Leave unmatched duplicates for the partial-matching phase.
- Remove exact-matched internal IDs from both remaining sets.
- Store the result at 100.00%.

### 6.2 Partial matching

- Join remaining rows using primary-key equality when primary keys are configured.
- If no primary key exists, use a partitioned cross join.
- Cap candidate pairs through partitioning or a configurable similarity prefilter.
- Calculate a weighted or unweighted field score.
- Use each configured comparison field once, including mapped primary-key fields.
- Select the highest-scoring unmatched right row for each left row.
- If one right row wins for multiple left rows, apply origin row order as the tie-breaker and use one-to-one assignment.
- Remaining left rows are unmatched at 0.00%.
- Remaining right rows are unmatched at 0.00%.
- The one-to-one policy must be documented and tested for duplicate and tie cases.

### 6.3 Fuzzy matching algorithms

The initial implementation supports `exact` and built-in Spark `levenshtein` modes.
Keep the algorithm boundary small so additional strategies can be added later:

1. Exact normalized string match.
2. Levenshtein distance/ratio.
3. Optional token/cosine similarity.
4. Optional RapidFuzz-backed similarity.
5. Optional Soundex-compatible matching.

Do not assume the first character rule in every algorithm. It will be an optional prefilter (`first_character_must_match`) because names can legitimately differ in the first character.

The overall score should be:

```text
sum(field_weight * field_score) / sum(field_weights)
```

Fields default to equal weight. Null handling, normalization, and thresholds must be consistent and covered by tests.

## 7. Data Processing Plan

1. Validate arguments and load configuration.
2. Read both CSV files and derive schemas.
3. Resolve and validate column mappings.
4. Add origin row numbers and internal match IDs.
5. Normalize configured fields for matching.
6. Partition rows by primary-key hash when keys exist.
7. Find exact matches one-to-one.
8. Remove exact matches from both candidate frames.
9. Partition remaining rows and run partial matching.
10. Assign each left row to at most one right row.
11. Assemble exact, partial, unmatched-left, and unmatched-right records.
12. Sort output deterministically by left row number, then right row number.
13. Write a single CSV report atomically.

Avoid collecting full Spark frames in the driver. Collect only configuration, schema, or small counters. For output sorting, use the origin row numbers rather than a floating data partition.

## 8. Performance Plan

- Prefer hash joins for exact matching.
- Broadcast small lookup frames only when Spark's estimated size is small.
- Partition by primary-key hash to constrain partial matching.
- Repartition before large joins and repartition output as needed.
- Cache only the two remaining candidate frames if they are reused.
- Persist with a storage level appropriate for local mode.
- Unpersist intermediates after each matching phase.
- Use SQL or Spark expressions for exact and normalization logic.
- Keep fuzzy Java/Python UDF usage limited and pluggable.
- Enforce a configurable candidate-pair limit before fuzzy scoring.
- Do not implement an unconstrained full Cartesian join for large inputs.
- Add partition count and shuffle metrics to the command summary.

Recommended safe defaults:

- Driver memory and Spark memory remain externally configurable.
- `spark.sql.shuffle.partitions` defaults to 16 or 32 for local mode.
- No-primary-key mode emits a warning when estimated candidates exceed a threshold.
- Spark oversharding and undersharding are controlled through configuration.
- Intermediate frames remain in Spark and are not written to disk by default.

## 9. Output Format

The report will contain, in order:

1. `file1_col_num`
2. All left CSV columns in source order
3. `matching_percentage`
4. All right CSV columns in source order
5. `file2_col_num`

Match example:

```text
file1_col_num,file1_productno,file1_productname,file1_productquantity,file1_productprice,matching_percentage,file2_productno,file2_productname,file2_productquantity,file2_productprice,file2_col_num
1,001,Apple,100,108.50,100.00,001,Apple,100,108.50,4
```

Rules:

- Percentages use a fixed two-decimal scale and a trailing `%` only if the existing output contract requires it.
- An unmatched left row has empty right fields and `0.00%`.
- An unmatched right row has empty left fields and `0.00%`.
- Output is written to `--outfile`; when omitted, default to `output.csv`.
- CSV quoting follows the standard library/Spark CSV writer and never uses naive string concatenation. The writer uses the configured output separator.
- Output writing should be atomic: write a temporary directory/file and rename on success.

## 10. Error Handling and Logging

- Replace broad success-shaped exception handling with explicit validation and meaningful exit codes.
- Return errors for missing files, unreadable inputs, invalid CSV headers, invalid columns, unsupported algorithms, and invalid thresholds.
- Log the Spark phase, input counts, match counts, output count, elapsed time, and shuffle-related summary.
- Avoid printing entire rows or leaking configuration secrets.
- Add `--quiet` and `--verbose` options later if needed.

## 11. Testing Plan

Add pytest as the test runner and keep unit tests independent from Spark where practical.

Test categories:

### Unit tests

- Configuration loading and default resolution.
- CLI argument validation.
- Column-name and zero-based position mapping.
- Normalization for case, whitespace, and null values.
- Duplicate headers and malformed mappings.
- Field scoring and weighted percentages.
- One-to-one duplicate matching.
- Empty, one-row, and header-only CSV files.
- CSV values containing commas, quotes, and embedded newlines.

### Matching tests

- 100% exact matches.
- Duplicate exact keys with asymmetric row counts.
- Partial matches.
- Missing left and right rows.
- No-primary-key cross matching.
- Ties resolved by origin row number.
- Case-insensitive matching.
- First-character prefilter enabled and disabled.
- Threshold behavior at 0%, exact, and invalid boundaries.
- Different left/right column mappings.

### Integration tests

- Run the sample `input1.csv` and `input2.csv`.
- Verify the sample report shape and counts.
- Run against a temporary CSV containing special characters.
- Run Spark in local mode.
- Run one integration test in which output already exists and verify no partial report remains.

### Performance tests

- Generate 100k, 1M, and optional 10M synthetic rows.
- Assert exact-match completion within environment-specific thresholds.
- Assert memory usage does not grow with input row count through the driver.
- Verify no-primary-key mode warns or fails before an unsafe Cartesian join.
- Benchmark at least one fuzzymatching strategy against the exact-match baseline.

## 12. Implementation Phases

### Phase 1: Foundation

- Add `pyproject.toml` or `requirements.txt`, pytest, and lint configuration.
- Add configuration schema and validation.
- Define typed data models.
- Retain the existing CLI names but fix required/default behavior.
- Add a working sample test.

### Phase 2: Spark I/O and exact matching

- Implement Spark session creation and CSV reader/writer.
- Add origin row numbers and canonical internal IDs.
- Implement exact matching with primary keys.
- Implement duplicate one-to-one matching.
- Write the exact-match portion of the report.

### Phase 3: Partial and unmatched matching

- Implement normalized field scoring.
- Implement Levenshtein and exact algorithm adapters.
- Implement partitioned primary-key candidates.
- Implement one-to-one winner selection.
- Add unmatched-left and unmatched-right records.

### Phase 4: CLI/report completion

- Add `--config`, matching, threshold, and output options.
- Normalize output headers and escaping.
- Add atomic output writing.
- Improve logging and exit codes.
- Update README with examples and configuration reference.

### Phase 5: Performance and hardening

- Add partitioning, caching, and persistence controls.
- Add no-primary-key safeguards.
- Add optional RapidFuzz/Soundex adapters if dependencies justify them.
- Add 1M-row smoke test and benchmark script.
- Run full tests and package/build validation.

## 13. Dependencies

Required:

- Python 3.10+
- PySpark

Optional:

- RapidFuzz for high-speed string comparison
- PyYAML if YAML configuration support is added

Pandas and NumPy should be removed from the runtime path unless a deliberately documented fallback mode is retained.

## 14. Acceptance Criteria

- The sample input produces a deterministic CSV report with exact, partial, and unmatched rows.
- Duplicate exact matches are one-to-one and earliest-row-first.
- Unmatched rows appear once in the report.
- No row is matched to more than one row on the other side.
- Matching percentages are in the range 0.00 to 100.00.
- The implementation exits nonzero with a clear message for invalid configuration or missing input columns.
- Spark is configured from a single session factory and no massive full frame is collected by the driver.
- Tests cover exact, partial, duplicate, empty, special-character, and no-key cases.
- A 1M-row local smoke test completes without a driver memory failure.
- README and CLI help describe all required options.

## 15. Risks and Mitigations

- **Full Cartesian join explosion:** require a primary key or an explicit no-key mode with a configurable candidate limit.
- **Fuzzy matching nondeterminism:** define normalization, weights, tie-breaking, and decimal rounding.
- **Duplicate row semantics:** match in origin-row order and test asymmetrical duplicates.
- **Column-name collisions:** use canonical internal names and validate public output names.
- **Spark startup cost:** support local execution but make the session lazy and configurable.
- **CSV type ambiguity:** read all user values as strings unless an explicit schema is introduced; preserve source values.
- **Memory pressure:** avoid driver collection and set bounded persistence/repartition settings.
- **Scope growth:** implement the exact path first, then one fuzzy algorithm, and leave optional algorithms as adapters.