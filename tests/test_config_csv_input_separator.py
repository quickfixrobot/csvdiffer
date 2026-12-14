from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_input_separator_controls_both_real_csv_files(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {"csv": {"input_separator": "|"}, "primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}},
        "id|name\n1|Apple\n",
        "sku|title\n1|Apple\n",
    )
    assert len(rows) == 1
    assert rows[0]["file1_name"] == "Apple"
    assert rows[0]["file2_title"] == "Apple"
