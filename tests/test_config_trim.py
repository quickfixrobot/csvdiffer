from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_trim_true_matches_surrounding_spaces(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "trim": True}, "output": {"include_unmatched": False}}, "id,name\n1,Apple  \n", "sku,title\n1,Apple\n")
    assert len(rows) == 1


@spark_available
def test_trim_false_rejects_surrounding_spaces(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "trim": False}, "output": {"include_unmatched": False}}, "id,name\n1,Apple  \n", "sku,title\n1,Apple\n")
    assert rows == []
