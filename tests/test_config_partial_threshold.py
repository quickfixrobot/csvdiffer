from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_partial_threshold_accepts_candidate_above_threshold(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "partial_threshold": 0.5, "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Aple\n")
    assert len(rows) == 1


@spark_available
def test_partial_threshold_rejects_candidate_below_threshold(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "partial_threshold": 0.95, "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Bananas\n")
    assert rows == []
