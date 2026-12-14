from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_minimum_threshold_accepts_score_at_threshold(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "partial_threshold": 0.5, "minimum_threshold_match_percentage": 80.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Aple\n")
    assert len(rows) == 1
    assert float(rows[0]["matching_percentage"].rstrip("%")) >= 80.0


@spark_available
def test_minimum_threshold_rejects_score_below_threshold(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "partial_threshold": 0.0, "minimum_threshold_match_percentage": 95.0}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Aple\n")
    assert rows == []
