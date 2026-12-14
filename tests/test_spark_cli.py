import csv
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from csvdiffer.cli import _require_supported_java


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
    reason="Java 17 or 21 and PySpark are required for integration tests",
)


def test_cli_supports_distinct_input_and_output_separators(tmp_path):
    root = Path(__file__).resolve().parents[1]
    left = tmp_path / "left.csv"
    right = tmp_path / "right.csv"
    config = tmp_path / "config.json"
    output = tmp_path / "report.csv"

    left.write_text("id|name\n1|Apple\n2|Orange\n", encoding="utf-8")
    right.write_text("sku;title\n1;Aple\n3;Banana\n", encoding="utf-8")
    config.write_text(
        json.dumps(
            {
                "primary_keys": {"left": ["id"], "right": ["sku"]},
                "comparison_fields": {
                    "left": ["name"],
                    "right": ["title"],
                },
                "matching": {
                    "algorithm": "levenshtein",
                    "partial_threshold": 0.5,
                    "minimum_threshold_match_percentage": 95.00,
                },
            }
        ),
        encoding="utf-8",
    )

    environment = os.environ.copy()
    environment.pop("SPARK_LOCAL_IP", None)
    environment.pop("PYSPARK_PYTHON", None)
    environment.pop("PYSPARK_DRIVER_PYTHON", None)
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(root / "src"), environment.get("PYTHONPATH", "")])
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "csvdiffer",
            "--file1-sep",
            "|",
            "--file2-sep",
            ";",
            "--output-sep",
            "~",
            "--partial-threshold",
            "0.5",
            "--config",
            str(config),
            "--outfile",
            str(output),
            str(left),
            str(right),
        ],
        capture_output=True,
        check=False,
        env=environment,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    with output.open("r", encoding="utf-8", newline="") as report_file:
        rows = list(csv.DictReader(report_file, delimiter="~"))

    assert [row["matching_percentage"] for row in rows] == [
        "0.00%",
        "0.00%",
        "0.00%",
        "0.00%",
    ]
    assert "file1_row_num" in rows[0]
    assert "file2_row_num" in rows[0]
    assert "file1_col_num" not in rows[0]
    assert "file2_col_num" not in rows[0]
    assert rows[0]["file1_name"] == "Apple"
    assert rows[0]["file2_title"] == ""
    assert rows[1]["file1_name"] == "Orange"
    assert rows[1]["file2_row_num"] == ""
    assert rows[2]["file1_row_num"] == ""
    assert rows[2]["file2_title"] == "Aple"
    assert rows[3]["file1_row_num"] == ""
    assert rows[3]["file2_title"] == "Banana"


def test_cli_compares_repository_sample_files(tmp_path):
    root = Path(__file__).resolve().parents[1]
    data = Path(__file__).resolve().parent / "data"
    output = tmp_path / "sample-report.csv"
    environment = os.environ.copy()
    environment.pop("SPARK_LOCAL_IP", None)
    environment.pop("PYSPARK_PYTHON", None)
    environment.pop("PYSPARK_DRIVER_PYTHON", None)
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(root / "src"), environment.get("PYTHONPATH", "")])
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "csvdiffer",
            "--file1-keycols",
            "productno",
            "--file2-keycols",
            "productno",
            "--outfile",
            str(output),
            str(data / "input1.csv"),
            str(data / "input2.csv"),
        ],
        capture_output=True,
        check=False,
        env=environment,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    with output.open("r", encoding="utf-8", newline="") as report_file:
        actual = list(csv.reader(report_file))
    with (data / "output.csv").open("r", encoding="utf-8", newline="") as expected_file:
        expected = list(csv.reader(expected_file))

    assert actual == expected
    scores = [float(row[5].removesuffix("%")) for row in actual[1:]]
    assert scores == sorted(scores, reverse=True)
