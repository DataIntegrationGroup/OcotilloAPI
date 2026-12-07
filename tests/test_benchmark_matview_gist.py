"""Pure helpers of scripts/benchmark_matview_gist.py (BDMS-1612)."""

import importlib.util

import pytest

from scripts import benchmark_matview_gist as bench


def _timing(ms, ids, plan="Seq Scan"):
    return bench.Timing(
        plan=plan,
        uses_index="Index" in plan,
        rows=len(ids),
        median_ms=ms,
        p95_ms=ms,
        ids=ids,
    )


def test_views_come_from_the_migration():
    spec = importlib.util.spec_from_file_location("_m", bench.MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert bench.load_views() == module.POINT_MATVIEWS
    assert bench.index_name("ogc_x") == module._index_name("ogc_x")


@pytest.mark.parametrize(
    "pct, expected", [(50, 5.0), (95, 10.0), (100, 10.0), (10, 1.0)]
)
def test_percentile_is_nearest_rank(pct, expected):
    assert bench.percentile([float(v) for v in range(10, 0, -1)], pct) == expected
    assert bench.percentile([], pct) == 0.0


def test_describe_plan_finds_a_nested_index_scan():
    plan = {
        "Node Type": "Bitmap Heap Scan",
        "Plans": [{"Node Type": "Bitmap Index Scan"}],
    }
    assert bench.describe_plan(plan) == ("Bitmap Heap Scan > Bitmap Index Scan", True)
    assert bench.describe_plan({"Node Type": "Seq Scan"}) == ("Seq Scan", False)


def test_parity_and_speedup():
    same = bench.Result(
        "v", "b", 3, "8 kB", _timing(10.0, [1, 2]), _timing(2.0, [1, 2])
    )
    assert same.same_ids and same.speedup == 5.0

    differ = bench.Result("v", "b", 3, "8 kB", _timing(1.0, [1, 2]), _timing(1.0, [1]))
    assert not differ.same_ids


def test_markdown_flags_a_parity_failure():
    results = [
        bench.Result(
            "ogc_v",
            "small",
            1200,
            "8 kB",
            _timing(10.0, [1]),
            _timing(0.0, [2], "Index Scan"),
        )
    ]
    table = bench.render_markdown(results, runs=5)
    assert "over 5 runs" in table
    assert "| `ogc_v` | 1,200 |" in table
    assert "n/a" in table  # zero-ms with-index run: no speedup, no division
    assert "**NO**" in table


def test_markdown_reports_refresh_time_once_per_view():
    results = [
        bench.Result(
            "ogc_v", box, 1, "8 kB", _timing(1.0, [1]), _timing(1.0, [1]), 100.0, 130.0
        )
        for box in ("small", "county")
    ]
    table = bench.render_markdown(results, runs=1)
    assert table.count("| `ogc_v` | 100 ms | 130 ms | +30 ms |") == 1
