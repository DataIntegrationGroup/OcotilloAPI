"""Pure helpers of scripts/benchmark_ogc_http.py (BDMS-1612)."""

from scripts import benchmark_ogc_http as bench

LOAD = {
    "requests": 10,
    "concurrency": 2,
    "wall_s": 1.0,
    "throughput_rps": 10.0,
    "errors": 0,
    "p50_ms": 5.0,
    "p95_ms": 9.0,
    "p99_ms": 9.0,
    "max_ms": 9.0,
}


def _run(label, ms, matched, ids, errors=0):
    row = {
        "collection": "water_well_summary",
        "bbox": "county",
        "errors": errors,
        "median_ms": ms,
        "p95_ms": ms,
        "number_matched": matched,
        "ids": ids,
    }
    return {"label": label, "runs": 3, "latency": [row], "load": LOAD}


def test_items_url_asks_for_one_capped_page():
    url = bench.items_url("http://h/", "springs", "1,2,3,4")
    assert url.startswith("http://h/ogcapi/collections/springs/items?")
    assert "limit=1000" in url and "bbox=1%2C2%2C3%2C4" in url


def test_matching_runs_pass_and_report_speedup():
    table, failures = bench.render_comparison(
        _run("without", 40.0, 2, ["1", "2"]), _run("with", 10.0, 2, ["1", "2"])
    )
    assert not failures
    assert "4.0x" in table and "| yes |" in table


def test_different_ids_or_counts_fail_parity():
    _, failures = bench.render_comparison(
        _run("a", 1.0, 2, ["1", "2"]), _run("b", 1.0, 2, ["1", "3"])
    )
    assert failures
    _, failures = bench.render_comparison(
        _run("a", 1.0, 2, None), _run("b", 1.0, 3, None)
    )
    assert failures


def test_full_pages_compare_counts_only():
    # A page of exactly LIMIT rows carries ids=None: which rows come back is
    # the plan's choice without sortby, so only numberMatched is compared.
    _, failures = bench.render_comparison(
        _run("a", 1.0, 5000, None), _run("b", 1.0, 5000, None)
    )
    assert not failures


def test_errors_fail_the_comparison():
    table, failures = bench.render_comparison(
        _run("a", 1.0, 2, ["1"]), _run("b", 1.0, 2, ["1"], errors=2)
    )
    assert failures and "(2 errors)" in table


def test_a_case_missing_from_either_run_fails():
    a = _run("a", 1.0, 2, ["1"])
    b = _run("b", 1.0, 2, ["1"])
    b["latency"][0] = {**b["latency"][0], "collection": "springs"}
    _, failures = bench.render_comparison(a, b)
    assert "water_well_summary / county (only in a)" in failures
    assert "springs / county (only in b)" in failures


def test_load_errors_fail_the_comparison():
    a = _run("a", 1.0, 2, ["1"])
    b = _run("b", 1.0, 2, ["1"])
    b["load"] = {**LOAD, "errors": 3}
    _, failures = bench.render_comparison(a, b)
    assert failures == ["load / b (3 errors)"]
