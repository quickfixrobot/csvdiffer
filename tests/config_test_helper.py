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


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data"

JAVA_AVAILABLE = shutil.which("java") is not None
PYSPARK_AVAILABLE = importlib.util.find_spec("pyspark") is not None
try:
    _require_supported_java()
except RuntimeError:
    JAVA_SUPPORTED = False
else:
    JAVA_SUPPORTED = True

spark_available = pytest.mark.skipif(
    not JAVA_AVAILABLE or not PYSPARK_AVAILABLE or not JAVA_SUPPORTED,
    reason="Java 17 or 21 and PySpark are required for config integration tests",
)


def run_csvdiffer(
    tmp_path,
    config,
    left_text,
    right_text,
    extra_args=None,
    left_name="left.csv",
    right_name="right.csv",
    output_separator=None,
    expected_returncode=0,
):
    left = tmp_path / left_name
    right = tmp_path / right_name
    config_path = tmp_path / "config.json"
    output = tmp_path / "output.csv"

    left.write_text(left_text, encoding="utf-8")
    right.write_text(right_text, encoding="utf-8")
    config_path.write_text(json.dumps(config), encoding="utf-8")

    environment = os.environ.copy()
    environment.pop("SPARK_LOCAL_IP", None)
    environment.pop("PYSPARK_PYTHON", None)
    environment.pop("PYSPARK_DRIVER_PYTHON", None)
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, [str(ROOT / "src"), environment.get("PYTHONPATH", "")])
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "csvdiffer",
            "--config",
            str(config_path),
            "--outfile",
            str(output),
            *(extra_args or []),
            str(left),
            str(right),
        ],
        capture_output=True,
        check=False,
        env=environment,
        text=True,
        timeout=120,
    )
    assert result.returncode == expected_returncode, result.stderr
    if not output.exists():
        return [], result.stderr

    with output.open("r", encoding="utf-8", newline="") as report_file:
        configured_separator = output_separator or config.get("csv", {}).get("output_separator", ",")
        return list(csv.DictReader(report_file, delimiter=configured_separator))


def read_fixture_rows(name):
    with (DATA / name).open("r", encoding="utf-8", newline="") as input_file:
        return list(csv.DictReader(input_file))
