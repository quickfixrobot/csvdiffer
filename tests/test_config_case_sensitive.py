from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_case_sensitive_false_matches_case_only_difference(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "case_sensitive": False}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,apple\n")
    assert len(rows) == 1


@spark_available
def test_case_sensitive_true_rejects_case_only_difference(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "case_sensitive": True}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,apple\n")
    assert rows == []
