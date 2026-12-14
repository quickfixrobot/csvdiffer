import importlib.util
import os
import shutil
import sys
import time

import pytest

from csvdiffer.cli import (
    _count_candidate_pairs,
    _exact_pairs,
    _normalised_frame,
    _partial_candidates,
    _remove_matched,
    _require_supported_java,
    _select_partial_matches,
    _unmatched_left,
    _unmatched_right,
)


JAVA_AVAILABLE = shutil.which("java") is not None
PYSPARK_AVAILABLE = importlib.util.find_spec("pyspark") is not None
try:
    _require_supported_java()
except RuntimeError:
    JAVA_SUPPORTED = False
else:
    JAVA_SUPPORTED = True

pytestmark = pytest.mark.skipif(
    not JAVA_AVAILABLE or not PYSPARK_AVAILABLE or not JAVA_SUPPORTED,
    reason="Java 17 or 21 and PySpark are required for Spark performance tests",
)

ROW_COUNT = 10_000
COLUMN_COUNT = 15
EXACT_ROW_COUNT = ROW_COUNT // 2
PARTIAL_ROW_COUNT = ROW_COUNT // 4
UNMATCHED_ROW_COUNT = ROW_COUNT // 4
SOURCE_PARTITION_COUNT = min(128, max(16, (ROW_COUNT + 99_999) // 100_000))
SHUFFLE_PARTITION_COUNT = min(200, max(20, (ROW_COUNT + 49_999) // 50_000))


def test_matching_pipeline_rows_per_dataframe(monkeypatch):
    from decimal import Decimal

    from pyspark import StorageLevel
    from pyspark.sql import SparkSession, Window, functions
    from pyspark.sql.types import DecimalType, IntegerType, StringType, StructField, StructType

    monkeypatch.setenv("PYSPARK_PYTHON", sys.executable)
    monkeypatch.setenv("SPARK_LOCAL_IP", "127.0.0.1")
    spark = (
        SparkSession.builder.appName("csvdiffer-performance-test")
        .master("local[2]")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", str(SHUFFLE_PARTITION_COUNT))
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    persisted_sources = []
    started_at = time.perf_counter()

    try:
        column_count = COLUMN_COUNT
        exact_row_count = EXACT_ROW_COUNT
        partial_row_count = PARTIAL_ROW_COUNT

        def make_row(key):
            string_values = ["S{}{:08d}".format(index, key) for index in range(5)]
            decimal_values = [
                (Decimal(key * (index + 1)) / Decimal(100)).quantize(Decimal("0.01"))
                for index in range(5)
            ]
            integer_values = [key] + [key * (index + 1) for index in range(1, 5)]
            return string_values + decimal_values + integer_values

        def make_right_row(key):
            row = make_row(key)
            if exact_row_count <= key < exact_row_count + partial_row_count:
                row[4] = "X" + row[4][1:]
            return row

        columns = ["__raw_{}".format(index) for index in range(COLUMN_COUNT)]
        schema = StructType(
            [StructField(name, StringType(), nullable=False) for name in columns[:5]]
            + [
                StructField(name, DecimalType(18, 2), nullable=False)
                for name in columns[5:10]
            ]
            + [StructField(name, IntegerType(), nullable=False) for name in columns[10:]]
        )
        left_rdd = spark.sparkContext.parallelize(
            range(ROW_COUNT), SOURCE_PARTITION_COUNT
        ).map(make_row)
        right_keys = spark.sparkContext.parallelize(
            range(EXACT_ROW_COUNT + PARTIAL_ROW_COUNT), SOURCE_PARTITION_COUNT
        ).union(
            spark.sparkContext.parallelize(
                range(ROW_COUNT, ROW_COUNT + UNMATCHED_ROW_COUNT), SOURCE_PARTITION_COUNT
            )
        )
        right_rdd = right_keys.map(make_right_row)
        left_source = spark.createDataFrame(left_rdd, schema=schema).persist(
            StorageLevel.DISK_ONLY
        )
        right_source = spark.createDataFrame(right_rdd, schema=schema).persist(
            StorageLevel.DISK_ONLY
        )
        persisted_sources.extend([left_source, right_source])
        matching = {
            "algorithm": "levenshtein",
            "case_sensitive": False,
            "trim": True,
            "null_as_empty": True,
            "first_character_must_match": False,
            "partial_threshold": 0.0,
        }

        left = _normalised_frame(
            left_source,
            spark,
            "left",
            column_count,
            list(range(COLUMN_COUNT)),
            [10],
            matching,
            functions,
        )
        right = _normalised_frame(
            right_source,
            spark,
            "right",
            column_count,
            list(range(COLUMN_COUNT)),
            [10],
            matching,
            functions,
        )

        exact = _exact_pairs(
            left, right, COLUMN_COUNT, COLUMN_COUNT, COLUMN_COUNT, functions, Window
        ).persist(StorageLevel.DISK_ONLY)
        persisted_sources.append(exact)
        left_remaining = _remove_matched(
            left, exact.select(functions.col("__lrow").alias("__row")), "__row", functions
        )
        right_remaining = _remove_matched(
            right, exact.select(functions.col("__rrow").alias("__row")), "__row", functions
        )

        candidate_count = _count_candidate_pairs(
            left_remaining, right_remaining, 1, functions
        )
        candidates = _partial_candidates(
            left_remaining,
            right_remaining,
            1,
            COLUMN_COUNT,
            COLUMN_COUNT,
            COLUMN_COUNT,
            matching,
            functions,
        )
        partial = _select_partial_matches(candidates, functions, Window).filter(
            functions.col("__score") * 100.0 >= 75.0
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

        report_rows = (
            exact.unionByName(partial)
            .unionByName(
                _unmatched_left(left_after_partial, COLUMN_COUNT, COLUMN_COUNT, functions)
            )
            .unionByName(
                _unmatched_right(right_after_partial, COLUMN_COUNT, COLUMN_COUNT, functions)
            )
        )
        summary = report_rows.agg(
            functions.count("*").alias("total"),
            functions.sum(functions.when(functions.col("__score") == 1.0, 1).otherwise(0)).alias(
                "exact"
            ),
            functions.sum(
                functions.when(
                    (functions.col("__score") > 0) & (functions.col("__score") < 1), 1
                ).otherwise(0)
            ).alias("partial"),
            functions.sum(functions.when(functions.col("__lrow").isNull(), 1).otherwise(0)).alias(
                "right_only"
            ),
            functions.sum(functions.when(functions.col("__rrow").isNull(), 1).otherwise(0)).alias(
                "left_only"
            ),
        ).first()
        assert left_source.count() == ROW_COUNT
        assert right_source.count() == ROW_COUNT
        assert len(left_source.columns) == column_count
        assert len(right_source.columns) == column_count
        assert sum(isinstance(field.dataType, StringType) for field in schema.fields) == 5
        assert sum(isinstance(field.dataType, DecimalType) for field in schema.fields) == 5
        assert sum(isinstance(field.dataType, IntegerType) for field in schema.fields) == 5
        assert all(len(value) == 10 for value in make_row(42)[:5])
        elapsed = time.perf_counter() - started_at
        print(
            "Spark dataframe performance: {:,} rows x {} columns per input; "
            "processed in {:.2f} seconds".format(ROW_COUNT, COLUMN_COUNT, elapsed),
            flush=True,
        )

        assert candidate_count == PARTIAL_ROW_COUNT
        assert summary.total == EXACT_ROW_COUNT + PARTIAL_ROW_COUNT + 2 * UNMATCHED_ROW_COUNT
        assert summary.exact == EXACT_ROW_COUNT
        assert summary.partial == PARTIAL_ROW_COUNT
        assert summary.left_only == UNMATCHED_ROW_COUNT
        assert summary.right_only == UNMATCHED_ROW_COUNT
    finally:
        for frame in persisted_sources:
            frame.unpersist()
        spark.stop()
