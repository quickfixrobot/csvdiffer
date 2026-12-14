from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_right_primary_key_column_controls_real_match(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}},
        "id,name\n1,Apple\n2,Banana\n",
        "sku,title\n1,Apple\n2,Banana\n",
    )
    assert [row["matching_percentage"] for row in rows] == ["100.00%", "100.00%"]
