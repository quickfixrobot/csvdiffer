from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_exact_algorithm_excludes_levenshtein_partial_rows(tmp_path):
    config = {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "exact", "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}
    rows = run_csvdiffer(tmp_path, config, "id,name\n1,Apple\n2,Aple\n", "sku,title\n1,Apple\n2,Apple\n")
    assert len(rows) == 1
    assert rows[0]["file1_name"] == "Apple"


@spark_available
def test_levenshtein_algorithm_accepts_partial_rows(tmp_path):
    config = {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"algorithm": "levenshtein", "minimum_threshold_match_percentage": 75.0}, "output": {"include_unmatched": False}}
    rows = run_csvdiffer(tmp_path, config, "id,name\n1,Apple\n2,Aple\n", "sku,title\n1,Apple\n2,Apple\n")
    assert len(rows) == 2
