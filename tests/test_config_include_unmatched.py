from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_include_unmatched_true_emits_unmatched_real_rows(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "output": {"include_unmatched": True}}, "id,name\n1,Apple\n2,Banana\n", "sku,title\n1,Apple\n3,Banana2\n")
    assert any(row["file1_row_num"] and not row["file2_row_num"] for row in rows)
    assert any(row["file2_row_num"] and not row["file1_row_num"] for row in rows)


@spark_available
def test_include_unmatched_false_omits_unmatched_real_rows(tmp_path):
    rows = run_csvdiffer(tmp_path, {"primary_keys": {"left": ["id"], "right": ["sku"]}, "comparison_fields": {"left": ["name"], "right": ["title"]}, "output": {"include_unmatched": False}}, "id,name\n1,Apple\n2,Banana\n", "sku,title\n1,Apple\n3,Banana2\n")
    assert all(row["file1_row_num"] and row["file2_row_num"] for row in rows)
