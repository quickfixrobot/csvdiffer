from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_first_character_option_disabled_allows_partial_first_character(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "first_character_must_match": False, "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Bpple\n")
    assert len(rows) == 1


@spark_available
def test_first_character_option_enabled_rejects_different_first_character(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "first_character_must_match": True, "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Bpple\n")
    assert rows == []
