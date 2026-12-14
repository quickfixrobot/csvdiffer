from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_output_separator_is_used_by_real_report(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {"csv": {"output_separator": "~"}, "primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}},
        "id,name\n1,Apple\n",
        "sku,title\n1,Apple\n",
        output_separator="~",
    )
    assert len(rows) == 1
    assert rows[0]["matching_percentage"] == "100.00%"
