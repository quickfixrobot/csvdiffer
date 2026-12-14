import argparse
import json
import subprocess

import pytest

from csvdiffer.cli import (
    _read_config,
    _require_supported_java,
    _resolve_field_mappings,
    _resolve_separators,
)
from csvdiffer import csvdiff


def test_csvdiff_is_public_package_entry_point():
    assert callable(csvdiff)


def test_separator_config_has_shared_and_per_input_defaults():
    config = _read_config(None)

    assert _resolve_separators(
        argparse.Namespace(sep=None, file1_sep=None, file2_sep=None, output_sep=None),
        config,
    ) == (",", ",", ",")


@pytest.mark.parametrize(
    ("section", "field", "default"),
    [
        ("csv", "input_separator", ","),
        ("csv", "left_separator", None),
        ("csv", "right_separator", None),
        ("csv", "output_separator", ","),
        ("primary_keys", "left", None),
        ("primary_keys", "right", None),
        ("comparison_fields", "left", None),
        ("comparison_fields", "right", None),
        ("matching", "algorithm", "levenshtein"),
        ("matching", "case_sensitive", False),
        ("matching", "trim", True),
        ("matching", "null_as_empty", True),
        ("matching", "first_character_must_match", False),
        ("matching", "partial_threshold", 0.0),
        ("matching", "max_candidate_pairs", 1_000_000),
        ("matching", "minimum_threshold_match_percentage", 75.0),
        ("output", "percentage_scale", 2),
        ("output", "include_unmatched", True),
    ],
)
def test_config_fields_have_expected_defaults(section, field, default):
    assert _read_config(None)[section][field] == default


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("csv", "input_separator", "|"),
        ("csv", "left_separator", ";"),
        ("csv", "right_separator", "\t"),
        ("csv", "output_separator", "^"),
        ("primary_keys", "left", ["id"]),
        ("primary_keys", "right", ["sku"]),
        ("comparison_fields", "left", ["name"]),
        ("comparison_fields", "right", ["title"]),
        ("matching", "algorithm", "exact"),
        ("matching", "case_sensitive", True),
        ("matching", "trim", False),
        ("matching", "null_as_empty", False),
        ("matching", "first_character_must_match", True),
        ("matching", "partial_threshold", 0.5),
        ("matching", "max_candidate_pairs", 100),
        ("matching", "minimum_threshold_match_percentage", 80.5),
        ("output", "percentage_scale", 4),
        ("output", "include_unmatched", False),
    ],
)
def test_config_fields_accept_overrides(tmp_path, section, field, value):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({section: {field: value}}), encoding="utf-8")

    assert _read_config(str(config_path))[section][field] == value


def test_default_config_file_is_loaded(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text('{"matching":{"partial_threshold":0.4}}', encoding="utf-8")
    monkeypatch.setattr("csvdiffer.cli.DEFAULT_CONFIG_PATH", config_path)

    config = _read_config(None)

    assert config["matching"]["partial_threshold"] == 0.4
    assert config["matching"]["minimum_threshold_match_percentage"] == 75.0


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("partial_threshold", -0.01),
        ("partial_threshold", 1.01),
        ("partial_threshold", "0.5"),
        ("partial_threshold", True),
        ("max_candidate_pairs", 0),
        ("max_candidate_pairs", 1.5),
        ("max_candidate_pairs", "100"),
        ("max_candidate_pairs", True),
        ("minimum_threshold_match_percentage", -0.01),
        ("minimum_threshold_match_percentage", 100.01),
        ("minimum_threshold_match_percentage", "75"),
        ("minimum_threshold_match_percentage", True),
    ],
)
def test_invalid_matching_threshold_and_pair_values_are_rejected(tmp_path, field, value):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"matching": {field: value}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        _read_config(str(config_path))


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("matching", "algorithm", "similarity"),
        ("matching", "case_sensitive", "true"),
        ("matching", "trim", 1),
        ("matching", "null_as_empty", None),
        ("matching", "first_character_must_match", "false"),
        ("output", "percentage_scale", 7),
        ("output", "include_unmatched", "true"),
        ("csv", "input_separator", "||"),
        ("csv", "left_separator", ""),
        ("csv", "right_separator", 1),
        ("csv", "output_separator", "||"),
    ],
)
def test_invalid_config_field_values_are_rejected(tmp_path, section, field, value):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({section: {field: value}}), encoding="utf-8")

    with pytest.raises(ValueError):
        _read_config(str(config_path))


def test_separator_cli_precedence_allows_distinct_inputs(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        '{"csv":{"input_separator":",","left_separator":"|",'
        '"right_separator":";","output_separator":"\\t"}}',
        encoding="utf-8",
    )
    config = _read_config(str(config_path))

    assert _resolve_separators(
        argparse.Namespace(sep=":", file1_sep="^", file2_sep=None, output_sep=None),
        config,
    ) == ("^", ":", "\t")


def test_separator_must_be_one_character(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text('{"csv":{"input_separator":"||"}}', encoding="utf-8")

    with pytest.raises(ValueError, match="exactly one character"):
        _read_config(str(config_path))


def test_primary_keys_are_included_in_comparison_fields():
    config = _read_config(None)
    config["primary_keys"] = {"left": ["id"], "right": ["sku"]}
    config["comparison_fields"] = {"left": ["name"], "right": ["title"]}

    keys, fields = _resolve_field_mappings(
        config,
        ["id", "name"],
        ["sku", "title"],
        None,
        None,
    )

    assert keys == [(0, 0)]
    assert fields == [(1, 1), (0, 0)]


def test_comparison_fields_default_to_common_non_key_columns():
    config = _read_config(None)
    config["primary_keys"] = {"left": ["left_id"], "right": ["right_id"]}

    keys, fields = _resolve_field_mappings(
        config,
        ["left_id", "name", "left_only"],
        ["right_id", "name", "right_only"],
        None,
        None,
    )

    assert keys == [(0, 0)]
    assert fields == [(1, 1), (0, 0)]


@pytest.mark.parametrize("version", [17, 21])
def test_java_runtime_accepts_supported_versions(monkeypatch, version):
    monkeypatch.setattr("csvdiffer.cli.shutil.which", lambda _: "java")
    monkeypatch.setattr(
        "csvdiffer.cli.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, "", 'java version "{}.0.1"'.format(version)
        ),
    )

    _require_supported_java()


def test_java_runtime_rejects_unsupported_version(monkeypatch):
    monkeypatch.setattr("csvdiffer.cli.shutil.which", lambda _: "java")
    monkeypatch.setattr(
        "csvdiffer.cli.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0, "", 'java version "27.0.1.1"'
        ),
    )

    with pytest.raises(RuntimeError, match="Java 27 is not supported.*Java 17 or 21"):
        _require_supported_java()
