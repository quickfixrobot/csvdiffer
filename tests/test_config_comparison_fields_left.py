from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_left_comparison_field_controls_real_score(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}},
        "id,name,quantity\n1,Apple,10\n",
        "sku,title,quantity\n1,Aple,999\n",
    )
    assert len(rows) == 1
    assert float(rows[0]["matching_percentage"].rstrip("%")) >= 75.0
