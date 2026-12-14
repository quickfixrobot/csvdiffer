from config_test_helper import run_csvdiffer, spark_available


@spark_available
def test_numeric_field_similarity_prefers_60_70_over_60_95(tmp_path):
    from pyspark.sql import SparkSession, functions

    spark = SparkSession.builder.appName("numeric-similarity-test").master("local[2]").getOrCreate()
    try:
        frame = spark.createDataFrame(
            [("60.75", "60.95"), ("60.75", "60.70")],
            ["left_value", "right_value"],
        )
        from csvdiffer.cli import _field_similarity

        score_column = _field_similarity(
            frame["left_value"],
            frame["right_value"],
            {"algorithm": "levenshtein", "null_as_empty": True, "first_character_must_match": False},
            functions,
        )
        scores = [row.score for row in frame.select(score_column.alias("score")).collect()]

        assert scores[1] > scores[0]
    finally:
        spark.stop()


@spark_available
def test_numeric_partial_match_selects_nearest_duplicate_price(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {
            "primary_keys": {"left": ["productno"], "right": ["productno"]},
            "comparison_fields": {
                "left": ["productname", "productquantity", "productprice"],
                "right": ["productname", "productquantity", "productprice"],
            },
            "matching": {
                "algorithm": "levenshtein",
                "partial_threshold": 0.0,
                "minimum_threshold_match_percentage": 75.0,
            },
            "output": {"include_unmatched": True},
        },
        "productno,productname,productquantity,productprice\n002,Orange,160,60.75\n",
        "productno,productname,productquantity,productprice\n002,Orange,160,60.95\n002,Orange,160,60.70\n",
    )

    matched_rows = [
        row for row in rows
        if row["file1_row_num"] and row["file2_row_num"]
    ]
    unmatched_right_rows = [
        row for row in rows
        if not row["file1_row_num"] and row["file2_row_num"]
    ]

    assert len(matched_rows) == 1
    assert matched_rows[0]["file2_productprice"] == "60.70"
    assert any(row["file2_productprice"] == "60.95" for row in unmatched_right_rows)


@spark_available
def test_exact_numeric_fields_match_equivalent_decimal_text(tmp_path):
    rows = run_csvdiffer(
        tmp_path,
        {
            "primary_keys": {"left": ["productno"], "right": ["productno"]},
            "comparison_fields": {
                "left": ["productprice"],
                "right": ["productprice"],
            },
            "matching": {
                "algorithm": "exact",
                "minimum_threshold_match_percentage": 75.0,
            },
            "output": {"include_unmatched": False},
        },
        "productno,productprice\n002,60.75\n",
        "productno,productprice\n002,60.750\n",
    )

    assert len(rows) == 1
