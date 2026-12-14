# csvdiffer

Compare two CSV files and write a row-level report of exact, partial, and unmatched rows.
The comparison engine uses PySpark; Java 17 or 21 must be installed and available on `PATH`.
Other Java releases may not be compatible with the bundled Spark and Hadoop runtime.

## Install

Install [uv](https://docs.astral.sh/uv/) and Java, then sync the locked dependencies:

```powershell
uv sync
```

Alternatively, install the project with pip:

```powershell
python -m pip install .
```

## Usage

```powershell
uv run csvdiffer [options] input1.csv input2.csv
```

The command is also available as a Python function:

```python
from csvdiffer import csvdiff

exit_code = csvdiff(["input1.csv", "input2.csv", "--outfile", "report.csv"])
```

Example with separate input separators, column-name keys, and an output path:

```powershell
uv run csvdiffer --file1-sep "|" --file2-sep ";" -o comparison.csv `
  -k productno -c sku input1.csv input2.csv
```

The legacy `-s, --sep` option sets both input separators. `--file1-sep` and
`--file2-sep` override it independently. The report separator is set with
`--output-sep`. All separators default to comma and must be one character.

Other options:

- `--config`: read JSON configuration.
- `--matching-algorithm`: `levenshtein` (default) or `exact`.
- `--partial-threshold`: minimum similarity from `0` to `1`.
- `--max-candidate-pairs`: maximum candidate pairs considered for partial matching
  (default `1000000`).
- `-k, --file1-keycols` and `-c, --file2-keycols`: comma-separated column names or
  zero-based positions.

## Configuration

The default settings are bundled in [src/csvdiffer/config/config.json](src/csvdiffer/config/config.json)
and loaded automatically. Pass `--config path/to/file.json` to use a different configuration file.

```json
{
  "csv": {
    "input_separator": ",",
    "left_separator": ",",
    "right_separator": ";",
    "output_separator": ","
  },
  "primary_keys": {
    "left": ["productno"],
    "right": ["sku"]
  },
  "comparison_fields": {
    "left": ["productname", "productprice"],
    "right": ["name", "price"]
  },
  "matching": {
    "algorithm": "levenshtein",
    "case_sensitive": false,
    "trim": true,
    "null_as_empty": true,
    "first_character_must_match": false,
    "partial_threshold": 0.6,
    "max_candidate_pairs": 1000000,
    "minimum_threshold_match_percentage": 75.00
  },
  "output": {
    "percentage_scale": 2,
    "include_unmatched": true
  }
}
```

`input_separator` applies to both inputs unless the optional `left_separator` or
`right_separator` overrides it. CLI separator options override configuration.
Primary-key and comparison-field lists on both sides must be paired by position.
Primary-key fields are automatically included in the comparison score. Without
primary keys, exact matching uses all configured comparison fields and partial
matching uses a cross join; the candidate-pair limit protects against accidental
large Cartesian comparisons.

Exact duplicate rows are paired one-to-one in source order. Partial matches choose
each left row's highest-scoring right row, then resolve right-side conflicts by
score and source row order. Rows left without a match are emitted with `0.00%`
when `include_unmatched` is enabled. Scores below
`minimum_threshold_match_percentage` are reported as `0.00%`. The report has a
trailing percent sign in its `matching_percentage` field and includes both
original row numbers as `file1_row_num` and `file2_row_num`. Report rows are sorted
by matching percentage descending, with source row numbers used to break ties.

## Performance Benchmark

The Spark DataFrame benchmark is in `tests/test_spark_performance.py`. It uses
15 typed columns per input: 5 strings, 5 decimals, and 5 integers. The workload
is split into 50% exact matches, 25% partial matches, and 25% unmatched rows.

```powershell
uv run pytest -s tests/test_spark_performance.py
```

The benchmark scales source partitions at roughly one per 100,000 rows and
shuffle partitions at roughly one per 50,000 rows, with minimums of 16 and 20
and maximums of 128 and 200, respectively. For example, a 10,000-row run uses
16 source and 20 shuffle partitions; a 10-million-row run uses 100 and 200.
The previously recorded terminal runs used Windows, Java 17, Python 3.12, and
Spark in `local[2]` mode:

| Records per input | 15-column mix | Recorded result |
|---:|---|---|
| 10,000 | 5,000 exact / 2,500 partial / 2,500 unmatched | Passed in 6 minutes 58.53 seconds (418.53 seconds) |
| 100,000 | 50,000 exact / 25,000 partial / 25,000 unmatched | Passed in 7 minutes 8.94 seconds (428.94 seconds) |
| 1,000,000 | 500,000 exact / 250,000 partial / 250,000 unmatched | Passed in 60 minutes 35.37 seconds (3635.37 seconds) |
| 10,000,000 | 5,000,000 exact / 2,500,000 partial / 2,500,000 unmatched | Passed in 76 minutes 10.98 seconds (4570.98 seconds) |

The 10M run completed successfully on the recorded Windows/Java 17/Python 3.12/Spark local[2] environment. Times can vary significantly with available memory, CPU cores, disk speed, and Spark partition configuration.

## Development

```powershell
uv sync --group dev
uv run pytest
```

## Publishing

The GitHub Actions workflow runs the full test suite on pushes and pull requests.
To publish, configure `csvdiffer` with PyPI Trusted Publishing for the
`.github/workflows/ci-publish.yml` workflow and the `pypi` environment. Then
push a version tag matching `pyproject.toml`, such as `v0.1.0`. The workflow
checks the tag, runs pytest, builds the distributions, and publishes them to
PyPI.
