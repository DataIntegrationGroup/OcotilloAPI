"""The release checks in scripts/smoke_test.py, against a fake API.

Each check is run through httpx.MockTransport, so nothing here touches a
deployed service: the point is that a healthy answer passes and each of the
failures a bad release would produce is reported as FAIL.
"""

import httpx
import pytest

from scripts import smoke_test as st


def _smoke(handler) -> st.Smoke:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return st.Smoke(client=client, base_url="http://api", token=None, api_key=None)


def _collections(*ids):
    return {"collections": [{"id": i} for i in ids]}


def _healthy(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path == "/ogcapi/collections":
        return httpx.Response(
            200,
            json=_collections(*st.EXPECTED_PUBLIC_COLLECTIONS, "manual_waterlevels"),
        )
    if path == "/ogcapi/collections/manual_waterlevels/locations":
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})
    if path.endswith("/items") and request.url.params.get("limit") == "1001":
        return httpx.Response(400, json={"code": "InvalidParameterValue"})
    if path == f"/ogcapi/collections/{st.BBOX_COLLECTION}/items":
        return httpx.Response(200, json={"type": "FeatureCollection", "features": []})
    if path.startswith("/ngwmn/lithology/"):
        return httpx.Response(200, text="<Lithologies/>")
    return httpx.Response(404)


def _run(handler, check: str) -> st.Result:
    smoke = _smoke(handler)
    getattr(smoke, check)()
    assert len(smoke.results) == 1
    return smoke.results[0]


def _overriding(path_match, response):
    """The healthy API, except requests whose path contains path_match."""

    def handler(request):
        if path_match in str(request.url):
            return response(request)
        return _healthy(request)

    return handler


@pytest.mark.parametrize(
    "check",
    [
        "check_edr_waterlevels",
        "check_public_page_cap",
        "check_bbox_query",
        "check_ngwmn_lithology",
    ],
)
def test_healthy_api_passes(check):
    assert _run(_healthy, check).status == st.PASS


def test_bbox_probes_send_the_probe_box():
    seen = []

    def handler(request):
        seen.append(request)
        return _healthy(request)

    smoke = _smoke(handler)
    smoke.check_bbox_query()
    smoke.check_edr_waterlevels()
    boxes = {r.url.params.get("bbox") for r in seen if "bbox" in r.url.params}
    assert boxes == {st.PROBE_BBOX}


def test_edr_check_fails_when_collection_missing():
    handler = _overriding(
        "/ogcapi/collections?",
        lambda r: httpx.Response(200, json=_collections("latest_tds_wells")),
    )
    result = _run(handler, "check_edr_waterlevels")
    assert result.status == st.FAIL
    assert "manual_waterlevels not listed" in result.detail


def test_edr_check_fails_on_the_retired_collection():
    handler = _overriding(
        "/ogcapi/collections?",
        lambda r: httpx.Response(
            200, json=_collections("manual_waterlevels", "waterlevels")
        ),
    )
    result = _run(handler, "check_edr_waterlevels")
    assert result.status == st.FAIL
    assert "retired collection" in result.detail


def test_edr_check_fails_when_locations_errors():
    handler = _overriding("/locations", lambda r: httpx.Response(500, text="boom"))
    result = _run(handler, "check_edr_waterlevels")
    assert result.status == st.FAIL
    assert result.detail.startswith("/locations:")


def test_page_cap_fails_when_an_oversized_page_is_served():
    handler = _overriding(
        "limit=1001", lambda r: httpx.Response(200, json={"features": []})
    )
    result = _run(handler, "check_public_page_cap")
    assert result.status == st.FAIL
    assert "not in force" in result.detail


def test_bbox_check_fails_on_a_server_error():
    handler = _overriding(
        f"/{st.BBOX_COLLECTION}/items", lambda r: httpx.Response(500, text="boom")
    )
    assert _run(handler, "check_bbox_query").status == st.FAIL


def test_lithology_check_fails_on_a_server_error():
    handler = _overriding("/ngwmn/lithology/", lambda r: httpx.Response(500))
    assert _run(handler, "check_ngwmn_lithology").status == st.FAIL


def test_lithology_check_fails_on_a_non_lithology_body():
    handler = _overriding(
        "/ngwmn/lithology/", lambda r: httpx.Response(200, text="<html></html>")
    )
    assert _run(handler, "check_ngwmn_lithology").status == st.FAIL


def test_run_all_includes_the_release_checks():
    smoke = _smoke(_healthy)
    st.run_all(smoke, expect_version=None)
    names = [r.name for r in smoke.results]
    assert "EDR manual_waterlevels listed and /locations answers" in names
    assert f"public items?limit={st.PUBLIC_MAX_ITEMS + 1} -> 400" in names
    assert f"{st.BBOX_COLLECTION}/items?bbox= answers" in names
    assert "GET /ngwmn/lithology/{pointid}" in names
