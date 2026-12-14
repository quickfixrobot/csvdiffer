from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_percentage_scale_controls_real_report_precision(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "minimum_threshold_match_percentage": 75.0}, "output": {"percentage_scale": 4, "include_unmatched": False}}, "id,name\n1,Apple\n", "sku,title\n1,Aple\n")
    assert len(rows) == 1
    assert "." in rows[0]["matching_percentage"]
    assert len(rows[0]["matching_percentage"].rstrip("%").split(".")[1]) == 4
