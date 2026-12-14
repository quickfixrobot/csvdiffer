from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_max_candidate_pairs_rejects_large_cross_join(tmp_path):
    rows, stderr = run_csvdiffer(
        tmp_path,
        {"primary_keys": {"left": None, "right": None}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "matching": {"max_candidate_pairs": 1, "partial_threshold": 0.0}},
        "id,name\n1,Apple\n2,Banana\n",
        "sku,title\n1,Aple\n2,Bananas\n",
        expected_returncode=2,
    )
    assert rows == []
    assert "exceeding the configured limit" in stderr
