"""Compare two CSV files with Spark and write a row-level comparison report."""

import argparse
import csv
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


LOGGER = logging.getLogger("csvdiffer")
DEFAULT_MAX_CANDIDATE_PAIRS = 1_000_000
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "config" / "config.json"


def _read_config(path: Optional[str]) -> Dict[str, Any]:
    config: Dict[str, Any] = {}
    config_path = Path(path).expanduser() if path else DEFAULT_CONFIG_PATH
    try:
        with config_path.open("r", encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError("Could not read configuration file: {}".format(error)) from error

    if not isinstance(config, dict):
        raise ValueError("Configuration must be a JSON object.")

    allowed_sections = {"csv", "primary_keys", "comparison_fields", "matching", "output"}
    unknown_sections = set(config) - allowed_sections
    if unknown_sections:
        raise ValueError("Unknown configuration section(s): {}".format(", ".join(sorted(unknown_sections))))

    defaults: Dict[str, Any] = {
        "csv": {
            "input_separator": ",",
            "left_separator": None,
            "right_separator": None,
            "output_separator": ",",
        },
        "primary_keys": {"left": None, "right": None},
        "comparison_fields": {"left": None, "right": None},
        "matching": {
            "algorithm": "levenshtein",
            "case_sensitive": False,
            "trim": True,
            "null_as_empty": True,
            "first_character_must_match": False,
            "partial_threshold": 0.0,
            "max_candidate_pairs": DEFAULT_MAX_CANDIDATE_PAIRS,
            "minimum_threshold_match_percentage": 75.0,
        },
        "output": {"percentage_scale": 2, "include_unmatched": True},
    }

    for section, values in config.items():
        if not isinstance(values, dict):
            raise ValueError("Configuration section '{}' must be an object.".format(section))
        unknown = set(values) - set(defaults[section])
        if unknown:
            raise ValueError(
                "Unknown option(s) in '{}': {}".format(section, ", ".join(sorted(unknown)))
            )
        defaults[section].update(values)

    for section in ("primary_keys", "comparison_fields"):
        invalid_sides = set(defaults[section]) - {"left", "right"}
        if invalid_sides:
            raise ValueError(
                "Unknown input side(s) in '{}': {}".format(
                    section, ", ".join(sorted(invalid_sides))
                )
            )

    for key in ("input_separator", "left_separator", "right_separator", "output_separator"):
        separator = defaults["csv"][key]
        if separator is not None and (not isinstance(separator, str) or len(separator) != 1):
            raise ValueError("CSV separator '{}' must be exactly one character.".format(key))

    matching = defaults["matching"]
    if matching["algorithm"] not in ("exact", "levenshtein"):
        raise ValueError("Matching algorithm must be 'exact' or 'levenshtein'.")
    threshold = matching["partial_threshold"]
    if isinstance(threshold, bool) or not isinstance(threshold, (float, int)) or not 0 <= threshold <= 1:
        raise ValueError("partial_threshold must be a number from 0 to 1.")
    max_pairs = matching["max_candidate_pairs"]
    if isinstance(max_pairs, bool) or not isinstance(max_pairs, int) or max_pairs < 1:
        raise ValueError("max_candidate_pairs must be a positive integer.")
    minimum_threshold_match = matching["minimum_threshold_match_percentage"]
    if (
        isinstance(minimum_threshold_match, bool)
        or not isinstance(minimum_threshold_match, (float, int))
        or not 0 <= minimum_threshold_match <= 100
    ):
        raise ValueError("minimum_threshold_match_percentage must be a number from 0 to 100.")
    scale = defaults["output"]["percentage_scale"]
    if isinstance(scale, bool) or not isinstance(scale, int) or not 0 <= scale <= 6:
        raise ValueError("percentage_scale must be an integer from 0 to 6.")
    for key in ("case_sensitive", "trim", "null_as_empty", "first_character_must_match"):
        if not isinstance(matching[key], bool):
            raise ValueError("matching.{} must be true or false.".format(key))
    if not isinstance(defaults["output"]["include_unmatched"], bool):
        raise ValueError("output.include_unmatched must be true or false.")

    return defaults


def _resolve_separators(args: argparse.Namespace, config: Mapping[str, Any]) -> Tuple[str, str, str]:
    settings = config["csv"]
    shared = args.sep if args.sep is not None else settings["input_separator"]
    left = settings["left_separator"] or shared
    right = settings["right_separator"] or shared
    if args.sep is not None:
        left = right = args.sep
    if args.file1_sep is not None:
        left = args.file1_sep
    if args.file2_sep is not None:
        right = args.file2_sep
    output = args.output_sep if args.output_sep is not None else settings["output_separator"]

    for name, value in (("left input", left), ("right input", right), ("output", output)):
        if not isinstance(value, str) or len(value) != 1:
            raise ValueError("The {} separator must be exactly one character.".format(name))
    return left, right, output


def _read_header(path: str, separator: str) -> List[str]:
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as csv_file:
            header = next(csv.reader(csv_file, delimiter=separator, strict=True), None)
    except (OSError, csv.Error) as error:
        raise ValueError("Could not read CSV header from '{}': {}".format(path, error)) from error
    if not header:
        raise ValueError("CSV file '{}' is empty or has no header.".format(path))
    if any(not name for name in header):
        raise ValueError("CSV file '{}' contains an empty column name.".format(path))
    if len(set(header)) != len(header):
        raise ValueError("CSV file '{}' contains duplicate column names.".format(path))
    return header


def _parse_cli_columns(value: Optional[str]) -> Optional[List[Any]]:
    if value is None:
        return None
    columns: List[Any] = []
    for item in value.split(","):
        item = item.strip()
        if not item:
            raise ValueError("Column lists cannot contain empty entries.")
        columns.append(int(item) if item.isdigit() else item)
    return columns


def _resolve_columns(
    specs: Optional[Sequence[Any]], header: Sequence[str], label: str
) -> Optional[List[int]]:
    if specs is None:
        return None
    if not isinstance(specs, (list, tuple)) or not specs:
        raise ValueError("{} must be a non-empty list of column names or positions.".format(label))
    resolved: List[int] = []
    for spec in specs:
        if isinstance(spec, bool):
            raise ValueError("{} contains an invalid column selector.".format(label))
        if isinstance(spec, int):
            index = spec
        elif isinstance(spec, str):
            try:
                index = header.index(spec)
            except ValueError as error:
                raise ValueError("{} refers to unknown column '{}'.".format(label, spec)) from error
        else:
            raise ValueError("{} contains an invalid column selector.".format(label))
        if index < 0 or index >= len(header):
            raise ValueError("{} column position {} is out of range.".format(label, index))
        if index in resolved:
            raise ValueError("{} contains a duplicate column.".format(label))
        resolved.append(index)
    return resolved


def _resolve_field_mappings(
    config: Mapping[str, Any],
    left_header: Sequence[str],
    right_header: Sequence[str],
    cli_left_keys: Optional[List[Any]],
    cli_right_keys: Optional[List[Any]],
) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    key_config = config["primary_keys"]
    configured_left_keys = _resolve_columns(
        cli_left_keys if cli_left_keys is not None else key_config["left"],
        left_header,
        "Left primary keys",
    )
    configured_right_keys = _resolve_columns(
        cli_right_keys if cli_right_keys is not None else key_config["right"],
        right_header,
        "Right primary keys",
    )
    if (configured_left_keys is None) != (configured_right_keys is None):
        raise ValueError("Primary keys must be supplied for both input files.")
    if configured_left_keys is not None and len(configured_left_keys) != len(configured_right_keys or []):
        raise ValueError("Left and right primary-key lists must have equal lengths.")
    key_pairs = list(zip(configured_left_keys or [], configured_right_keys or []))

    field_config = config["comparison_fields"]
    left_specs = field_config["left"]
    right_specs = field_config["right"]
    if (left_specs is None) != (right_specs is None):
        raise ValueError("Comparison fields must be supplied for both input files.")
    if left_specs is None:
        right_by_name = {name: index for index, name in enumerate(right_header)}
        key_set = set(key_pairs)
        field_pairs = [
            (left_index, right_by_name[name])
            for left_index, name in enumerate(left_header)
            if name in right_by_name and (left_index, right_by_name[name]) not in key_set
        ]
    else:
        left_fields = _resolve_columns(left_specs, left_header, "Left comparison fields")
        right_fields = _resolve_columns(right_specs, right_header, "Right comparison fields")
        if len(left_fields or []) != len(right_fields or []):
            raise ValueError("Left and right comparison-field lists must have equal lengths.")
        field_pairs = list(zip(left_fields or [], right_fields or []))

    for pair in key_pairs:
        if pair not in field_pairs:
            field_pairs.append(pair)
    if not field_pairs:
        raise ValueError("No comparison fields were found. Configure comparison_fields explicitly.")
    return key_pairs, field_pairs


def _spark_file_uri(path: str) -> str:
    return Path(path).expanduser().resolve().as_uri()


def _normalise_column(column: Any, matching: Mapping[str, Any], functions: Any) -> Any:
    result = column
    if matching["trim"]:
        result = functions.trim(result)
    if not matching["case_sensitive"]:
        result = functions.lower(result)
    if matching["null_as_empty"]:
        result = functions.coalesce(result, functions.lit(""))
    return result


def _index_frame(frame: Any, spark: Any, side: str, source_column_count: int) -> Any:
    from pyspark.sql.types import LongType, StructField, StructType

    schema = StructType(
        list(frame.schema.fields) + [StructField("__row", LongType(), nullable=False)]
    )
    indexed_rows = frame.rdd.zipWithIndex().map(
        lambda item: tuple(item[0]) + (item[1] + 1,)
    )
    indexed = spark.createDataFrame(indexed_rows, schema=schema)
    return indexed.select(
        "__row",
        *[
            indexed["__raw_{}".format(index)].alias("__{}_source_{}".format(side, index))
            for index in range(source_column_count)
        ],
    )


def _project_matching_fields(
    frame: Any,
    side: str,
    field_indices: Sequence[int],
    key_indices: Sequence[int],
    matching: Mapping[str, Any],
    functions: Any,
) -> Any:
    expressions = [functions.col("__row")]
    expressions.extend(
        functions.col("__{}_source_{}".format(side, index)).alias("__{}_source_{}".format(side, index))
        for index in range(len(frame.columns) - 1)
    )
    expressions.extend(
        _normalise_column(
            functions.col("__{}_source_{}".format(side, left_or_right_index)),
            matching,
            functions,
        ).alias("__m_{}".format(index))
        for index, left_or_right_index in enumerate(field_indices)
    )
    expressions.extend(
        _normalise_column(
            functions.col("__{}_source_{}".format(side, index)),
            matching,
            functions,
        ).alias("__k_{}".format(position))
        for position, index in enumerate(key_indices)
    )
    return frame.select(*expressions)


def _normalised_frame(
    source: Any,
    spark: Any,
    side: str,
    source_column_count: int,
    field_indices: Sequence[int],
    key_indices: Sequence[int],
    matching: Mapping[str, Any],
    functions: Any,
) -> Any:
    indexed = _index_frame(source, spark, side, source_column_count)
    return _project_matching_fields(
        indexed, side, field_indices, key_indices, matching, functions
    )


def _pair_values(joined: Any, left_count: int, right_count: int, score: Any, functions: Any) -> Any:
    expressions = [
        functions.col("l.__row").alias("__lrow"),
        functions.col("r.__row").alias("__rrow"),
    ]
    expressions.extend(
        functions.col("l.__left_source_{}".format(index)).alias("__lval_{}".format(index))
        for index in range(left_count)
    )
    expressions.extend(
        functions.col("r.__right_source_{}".format(index)).alias("__rval_{}".format(index))
        for index in range(right_count)
    )
    expressions.append(score.alias("__score"))
    return joined.select(*expressions)


def _exact_pairs(
    left: Any,
    right: Any,
    field_count: int,
    left_count: int,
    right_count: int,
    functions: Any,
    window: Any,
) -> Any:
    fields = ["__m_{}".format(index) for index in range(field_count)]
    left_ranked = left.withColumn(
        "__occurrence",
        functions.row_number().over(window.partitionBy(*fields).orderBy("__row")),
    )
    right_ranked = right.withColumn(
        "__occurrence",
        functions.row_number().over(window.partitionBy(*fields).orderBy("__row")),
    )
    condition = functions.col("l.__occurrence") == functions.col("r.__occurrence")
    for field in fields:
        condition = condition & functions.col("l.{}".format(field)).eqNullSafe(
            functions.col("r.{}".format(field))
        )
    joined = left_ranked.alias("l").join(right_ranked.alias("r"), condition, "inner")
    return _pair_values(joined, left_count, right_count, functions.lit(1.0), functions)


def _field_similarity(left: Any, right: Any, matching: Mapping[str, Any], functions: Any) -> Any:
    left_value = left
    right_value = right
    same = left_value.eqNullSafe(right_value)
    safe_left = functions.coalesce(left_value, functions.lit(""))
    safe_right = functions.coalesce(right_value, functions.lit(""))

    numeric_pattern = r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$"
    both_numeric = safe_left.rlike(numeric_pattern) & safe_right.rlike(numeric_pattern)
    numeric_left = safe_left.cast("double")
    numeric_right = safe_right.cast("double")
    numeric_difference = functions.abs(numeric_left - numeric_right)
    numeric_scale = functions.greatest(
        functions.abs(numeric_left),
        functions.abs(numeric_right),
        functions.lit(1.0),
    )
    numeric_score = functions.when(same, 1.0).otherwise(
        1.0 - numeric_difference / numeric_scale
    )

    if matching["algorithm"] == "exact":
        score = functions.when(both_numeric, numeric_left.eqNullSafe(numeric_right).cast("double")).when(
            same, 1.0
        ).otherwise(0.0)
    else:
        denominator = functions.greatest(
            functions.length(safe_left), functions.length(safe_right)
        )
        levenshtein_score = functions.when(same, 1.0).when(
            denominator == 0, 1.0
        ).otherwise(
            1.0
            - functions.levenshtein(safe_left, safe_right)
            / denominator.cast("double")
        )
        score = functions.when(both_numeric, numeric_score).otherwise(levenshtein_score)
        if not matching["null_as_empty"]:
            score = functions.when(left_value.isNull() != right_value.isNull(), 0.0).otherwise(score)

    if matching["first_character_must_match"]:
        different_first_character = functions.substring(safe_left, 1, 1) != functions.substring(
            safe_right, 1, 1
        )
        both_nonempty = (functions.length(safe_left) > 0) & (functions.length(safe_right) > 0)
        score = functions.when(
            different_first_character & both_nonempty, 0.0
        ).otherwise(score)
    return score


def _partial_candidates(
    left: Any,
    right: Any,
    key_count: int,
    field_count: int,
    left_count: int,
    right_count: int,
    matching: Mapping[str, Any],
    functions: Any,
) -> Any:
    left_alias = left.alias("l")
    right_alias = right.alias("r")
    if key_count:
        condition = functions.lit(True)
        for index in range(key_count):
            condition = condition & functions.col("l.__k_{}".format(index)).eqNullSafe(
                functions.col("r.__k_{}".format(index))
            )
        joined = left_alias.join(right_alias, condition, "inner")
    else:
        joined = left_alias.crossJoin(right_alias)

    scores = [
        _field_similarity(
            functions.col("l.__m_{}".format(index)),
            functions.col("r.__m_{}".format(index)),
            matching,
            functions,
        )
        for index in range(field_count)
    ]
    overall_score = sum(scores[1:], scores[0]) / float(len(scores))
    candidates = _pair_values(joined, left_count, right_count, overall_score, functions)
    return candidates.filter(
        functions.col("__score") >= float(matching["partial_threshold"])
    )


def _count_candidate_pairs(left: Any, right: Any, key_count: int, functions: Any) -> int:
    if not key_count:
        return left.count() * right.count()

    left_alias = left.select(
        "__row", *["__k_{}".format(index) for index in range(key_count)]
    ).alias("l")
    right_alias = right.select(
        "__row", *["__k_{}".format(index) for index in range(key_count)]
    ).alias("r")
    condition = functions.lit(True)
    for index in range(key_count):
        condition = condition & functions.col("l.__k_{}".format(index)).eqNullSafe(
            functions.col("r.__k_{}".format(index))
        )
    return left_alias.join(right_alias, condition, "inner").count()


def _select_partial_matches(candidates: Any, functions: Any, window: Any) -> Any:
    best_for_left = (
        candidates.withColumn(
            "__left_rank",
            functions.row_number().over(
                window.partitionBy("__lrow").orderBy(
                    functions.col("__score").desc(), functions.col("__rrow").asc()
                )
            ),
        )
        .filter(functions.col("__left_rank") == 1)
        .drop("__left_rank")
    )
    return (
        best_for_left.withColumn(
            "__right_rank",
            functions.row_number().over(
                window.partitionBy("__rrow").orderBy(
                    functions.col("__score").desc(), functions.col("__lrow").asc()
                )
            ),
        )
        .filter(functions.col("__right_rank") == 1)
        .drop("__right_rank")
    )


def _remove_matched(frame: Any, matched_ids: Any, row_name: str, functions: Any) -> Any:
    blocked = matched_ids.select(functions.col(row_name).alias("__blocked_row")).distinct()
    return frame.join(
        blocked,
        frame["__row"] == blocked["__blocked_row"],
        "left_anti",
    )


def _unmatched_left(frame: Any, left_count: int, right_count: int, functions: Any) -> Any:
    expressions = [
        functions.col("__row").alias("__lrow"),
        functions.lit(None).cast("long").alias("__rrow"),
    ]
    expressions.extend(
        functions.col("__left_source_{}".format(index)).alias("__lval_{}".format(index))
        for index in range(left_count)
    )
    expressions.extend(
        functions.lit(None).cast("string").alias("__rval_{}".format(index))
        for index in range(right_count)
    )
    expressions.append(functions.lit(0.0).alias("__score"))
    return frame.select(*expressions)


def _unmatched_right(frame: Any, left_count: int, right_count: int, functions: Any) -> Any:
    expressions = [
        functions.lit(None).cast("long").alias("__lrow"),
        functions.col("__row").alias("__rrow"),
    ]
    expressions.extend(
        functions.lit(None).cast("string").alias("__lval_{}".format(index))
        for index in range(left_count)
    )
    expressions.extend(
        functions.col("__right_source_{}".format(index)).alias("__rval_{}".format(index))
        for index in range(right_count)
    )
    expressions.append(functions.lit(0.0).alias("__score"))
    return frame.select(*expressions)


def _build_report(
    pairs: Any,
    left_header: Sequence[str],
    right_header: Sequence[str],
    output_separator: str,
    percentage_scale: int,
    output_path: str,
    functions: Any,
) -> None:
    output_columns = (
        ["file1_row_num"]
        + ["file1_" + name for name in left_header]
        + ["matching_percentage"]
        + ["file2_" + name for name in right_header]
        + ["file2_row_num"]
    )
    if len(set(output_columns)) != len(output_columns):
        raise ValueError("Input headers produce duplicate output column names.")

    max_row = 9223372036854775807
    ordered = pairs.orderBy(
        functions.col("__score").desc(),
        functions.when(functions.col("__lrow").isNull(), max_row).otherwise(
            functions.col("__lrow")
        ),
        functions.when(functions.col("__rrow").isNull(), max_row).otherwise(
            functions.col("__rrow")
        ),
    )
    expressions = [functions.col("__lrow").alias("file1_row_num")]
    expressions.extend(
        functions.col("__lval_{}".format(index)).alias("file1_" + name)
        for index, name in enumerate(left_header)
    )
    expressions.append(
        functions.format_string(
            "%.{0}f%%".format(percentage_scale),
            functions.col("__score") * 100.0,
        ).alias("matching_percentage")
    )
    expressions.extend(
        functions.col("__rval_{}".format(index)).alias("file2_" + name)
        for index, name in enumerate(right_header)
    )
    expressions.append(functions.col("__rrow").alias("file2_row_num"))
    report = ordered.select(*expressions)

    target = Path(output_path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            prefix=".csvdiffer-",
            suffix=".tmp",
            dir=str(target.parent),
            delete=False,
        ) as output_file:
            temporary_path = output_file.name
            writer = csv.writer(
                output_file,
                delimiter=output_separator,
                quotechar='"',
                lineterminator="\n",
            )
            writer.writerow(output_columns)
            for row in report.toLocalIterator():
                writer.writerow(row)
        os.replace(temporary_path, str(target))
    finally:
        if temporary_path is not None and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two CSV files and report row matches.")
    parser.add_argument("-s", "--sep", type=str, help="Separator shared by both input CSV files")
    parser.add_argument("--file1-sep", type=str, help="Separator for the first input CSV")
    parser.add_argument("--file2-sep", type=str, help="Separator for the second input CSV")
    parser.add_argument("--output-sep", type=str, help="Separator for the output report")
    parser.add_argument("-o", "--outfile", default="output.csv", help="Output report file")
    parser.add_argument(
        "-k", "--file1-keycols", "--file1_keycols", dest="file1_keycols",
        help="Primary-key columns in the first input (names or zero-based positions)",
    )
    parser.add_argument(
        "-c", "--file2-keycols", "--file2_keycols", dest="file2_keycols",
        help="Primary-key columns in the second input (names or zero-based positions)",
    )
    parser.add_argument(
        "--config",
        help="JSON configuration file (default: bundled package config)",
    )
    parser.add_argument(
        "--matching-algorithm",
        choices=("exact", "levenshtein"),
        help="Field matching algorithm",
    )
    parser.add_argument("--partial-threshold", type=float, help="Minimum partial score from 0 to 1")
    parser.add_argument(
        "--max-candidate-pairs",
        type=int,
        help="Maximum number of candidate pairs evaluated in the partial-matching phase",
    )
    parser.add_argument("csvfile1", help="First input CSV file")
    parser.add_argument("csvfile2", help="Second input CSV file")
    return parser


def _require_supported_java() -> None:
    java = shutil.which("java")
    if java is None:
        raise RuntimeError("Java 17 or 21 is required and must be available on PATH.")

    try:
        result = subprocess.run(
            [java, "-version"], capture_output=True, check=False, text=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError("Could not determine the Java version; install Java 17 or 21.") from error

    version_output = result.stderr + result.stdout
    match = re.search(r'version\s+"(\d+)(?:\.(\d+))?', version_output)
    if match is None or result.returncode != 0:
        raise RuntimeError("Could not determine the Java version; install Java 17 or 21.")

    major_version = int(match.group(1))
    if major_version == 1:
        major_version = int(match.group(2) or 0)
    if major_version not in (17, 21):
        raise RuntimeError(
            "Java {} is not supported by this Spark version; use Java 17 or 21.".format(
                major_version
            )
        )


def _run(args: argparse.Namespace) -> None:
    _require_supported_java()
    master = os.environ.get("SPARK_MASTER", "local[*]")
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    if master.startswith("local"):
        os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")

    from pyspark.sql import SparkSession, Window, functions
    from pyspark.sql.types import StringType, StructField, StructType

    config = _read_config(args.config)
    left_separator, right_separator, output_separator = _resolve_separators(args, config)
    left_header = _read_header(args.csvfile1, left_separator)
    right_header = _read_header(args.csvfile2, right_separator)
    left_keys_cli = _parse_cli_columns(args.file1_keycols)
    right_keys_cli = _parse_cli_columns(args.file2_keycols)
    key_pairs, field_pairs = _resolve_field_mappings(
        config, left_header, right_header, left_keys_cli, right_keys_cli
    )

    matching = dict(config["matching"])
    if args.matching_algorithm is not None:
        matching["algorithm"] = args.matching_algorithm
    if args.partial_threshold is not None:
        matching["partial_threshold"] = args.partial_threshold
    if args.max_candidate_pairs is not None:
        matching["max_candidate_pairs"] = args.max_candidate_pairs
    if matching["algorithm"] not in ("exact", "levenshtein"):
        raise ValueError("Matching algorithm must be 'exact' or 'levenshtein'.")
    if not 0 <= matching["partial_threshold"] <= 1:
        raise ValueError("--partial-threshold must be a number from 0 to 1.")
    if matching["max_candidate_pairs"] < 1:
        raise ValueError("--max-candidate-pairs must be a positive integer.")

    left_path = Path(args.csvfile1).expanduser().resolve()
    right_path = Path(args.csvfile2).expanduser().resolve()
    output_path = Path(args.outfile).expanduser().resolve()
    if output_path in (left_path, right_path):
        raise ValueError("The output report must not overwrite either input file.")

    spark = (
        SparkSession.builder.appName("csvdiffer")
        .master(master)
        .config("spark.pyspark.python", sys.executable)
        .config("spark.sql.shuffle.partitions", os.environ.get("SPARK_SHUFFLE_PARTITIONS", "32"))
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    try:
        def read_frame(path: str, separator: str, header: Sequence[str]) -> Any:
            schema = StructType(
                [
                    StructField("__raw_{}".format(index), StringType(), True)
                    for index in range(len(header))
                ]
            )
            return (
                spark.read.schema(schema)
                .option("header", "true")
                .option("enforceSchema", "true")
                .option("inferSchema", "false")
                .option("sep", separator)
                .option("encoding", "UTF-8")
                .option("mode", "FAILFAST")
                .option("multiLine", "true")
                .option("quote", '"')
                .option("escape", '"')
                .csv(_spark_file_uri(path))
            )

        LOGGER.info("Reading input CSV files.")
        left_source = read_frame(str(left_path), left_separator, left_header)
        right_source = read_frame(str(right_path), right_separator, right_header)
        left_key_indices = [left for left, _ in key_pairs]
        right_key_indices = [right for _, right in key_pairs]
        left_field_indices = [left for left, _ in field_pairs]
        right_field_indices = [right for _, right in field_pairs]

        left = _normalised_frame(
            left_source, spark, "left", len(left_header), left_field_indices,
            left_key_indices, matching, functions,
        )
        right = _normalised_frame(
            right_source, spark, "right", len(right_header), right_field_indices,
            right_key_indices, matching, functions,
        )
        LOGGER.info("Finding exact one-to-one matches.")
        exact = _exact_pairs(
            left, right, len(field_pairs), len(left_header), len(right_header),
            functions, Window,
        )
        exact_left_ids = exact.select(functions.col("__lrow").alias("__row"))
        exact_right_ids = exact.select(functions.col("__rrow").alias("__row"))
        left_remaining = _remove_matched(left, exact_left_ids, "__row", functions)
        right_remaining = _remove_matched(right, exact_right_ids, "__row", functions)

        LOGGER.info("Finding partial matches.")
        candidate_count = _count_candidate_pairs(
            left_remaining, right_remaining, len(key_pairs), functions
        )
        if candidate_count > matching["max_candidate_pairs"]:
            raise ValueError(
                "Partial matching would evaluate {:,} candidate pairs, exceeding the configured "
                "limit of {:,}. Provide primary keys, narrow comparison fields, or raise "
                "--max-candidate-pairs.".format(
                    candidate_count, matching["max_candidate_pairs"]
                )
            )
        candidates = _partial_candidates(
            left_remaining,
            right_remaining,
            len(key_pairs),
            len(field_pairs),
            len(left_header),
            len(right_header),
            matching,
            functions,
        )
        partial = _select_partial_matches(candidates, functions, Window)
        partial = partial.filter(
            functions.col("__score") * 100.0
            >= matching["minimum_threshold_match_percentage"]
        )
        left_after_partial = _remove_matched(
            left_remaining,
            partial.select(functions.col("__lrow").alias("__row")),
            "__row",
            functions,
        )
        right_after_partial = _remove_matched(
            right_remaining,
            partial.select(functions.col("__rrow").alias("__row")),
            "__row",
            functions,
        )
        result_frames = [exact, partial]
        if config["output"]["include_unmatched"]:
            result_frames.extend(
                [
                    _unmatched_left(left_after_partial, len(left_header), len(right_header), functions),
                    _unmatched_right(right_after_partial, len(left_header), len(right_header), functions),
                ]
            )
        report_rows = result_frames[0]
        for result_frame in result_frames[1:]:
            report_rows = report_rows.unionByName(result_frame)

        LOGGER.info("Writing report to %s.", output_path)
        _build_report(
            report_rows,
            left_header,
            right_header,
            output_separator,
            config["output"]["percentage_scale"],
            str(output_path),
            functions,
        )
    finally:
        spark.stop()


def csvdiff(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        _run(args)
    except (OSError, ValueError, RuntimeError) as error:
        LOGGER.error("%s", error)
        return 2
    except Exception:
        LOGGER.exception("CSV comparison failed.")
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    return csvdiff(argv)


if __name__ == "__main__":
    raise SystemExit(csvdiff())
