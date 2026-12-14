from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_null_as_empty_true_treats_blank_and_empty_as_equal(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "null_as_empty": True}, "output": {"include_unmatched": False}}, "id,name\n1,\n", "sku,title\n1,\n")
    assert len(rows) == 1


@spark_available
def test_null_as_empty_false_does_not_treat_missing_as_empty(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "null_as_empty": False}, "output": {"include_unmatched": False}}, "id,name\n1,\n", "sku,title\n1,Apple\n")
    assert rows == []
