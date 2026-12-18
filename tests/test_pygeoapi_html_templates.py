"""Ocotillo's overrides of pygeoapi's HTML templates (core/pygeoapi_templates).

- collections/collection.html: pygeoapi's read ``parameter['unit']['symbol']
  ['value']`` for every EDR parameter. StationEDRProvider omits ``unit`` for a
  unitless parameter and publishes ``symbol`` as a string, so the HTML landing
  page of every EDR collection was a 500 in production.
- collections/{edr/query,items/index,coverage/index}.html: pygeoapi's load
  leaflet.markercluster unversioned from unpkg, which resolves to 2.0.0, a
  release without the script they load. Every map drew no features.
"""

import re
from importlib.util import find_spec
from pathlib import Path

import pytest
import yaml

from core.pygeoapi import _html_templates_dir, _internal_template_path, _write_config

pytestmark = pytest.mark.skipif(
    find_spec("pygeoapi") is None,
    reason="pygeoapi is not installed in this environment",
)


@pytest.fixture(params=["public", "internal"])
def runtime_config(request, tmp_path, monkeypatch) -> dict:
    monkeypatch.setenv("PYGEOAPI_POSTGRES_USER", "u")
    monkeypatch.setenv("PYGEOAPI_POSTGRES_PASSWORD", "p")
    path = tmp_path / "pygeoapi-config.yml"
    kwargs = {}
    if request.param == "internal":
        kwargs = {
            "table_prefix": "ogc_internal_",
            "template_path": _internal_template_path(),
            "include_internal_only": True,
        }
    _write_config(path, server_url="http://test/ogcapi", include_edr=True, **kwargs)
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_both_mounts_search_the_override_directory(runtime_config):
    assert runtime_config["server"]["templates"] == {"path": str(_html_templates_dir())}


def test_every_override_exists_upstream():
    """An override pygeoapi no longer has would be silently dead code."""
    import pygeoapi

    upstream = Path(pygeoapi.__file__).parent / "templates"
    overrides = list(_html_templates_dir().rglob("*.html"))
    assert overrides
    for override in overrides:
        relative = override.relative_to(_html_templates_dir())
        assert (upstream / relative).is_file(), relative


# Unversioned or @latest CDN libraries that the served templates load and that
# still work. Each is a page that can break the day its package publishes an
# incompatible release, as leaflet.markercluster did. Pin one by overriding
# its template; do not add to this list without checking the page works.
KNOWN_UNPINNED = {
    "@asyncapi/react-component@latest",  # asyncapi.html
    "leaflet.vectorgrid@latest",  # collections/tiles/index.html
    "redoc@latest",  # openapi/redoc.html
    "swagger-ui-dist",  # openapi/swagger.html
}

# npm package (optionally scoped) and its version, from a CDN URL.
_CDN_PACKAGE = re.compile(
    r"https://(?:unpkg\.com|cdn\.jsdelivr\.net/npm)/"
    r"((?:@[^/@\"'\s]+/)?[^/@\"'\s]+)(@[^/\"'\s]+)?"
)


def _served_templates() -> dict[str, Path]:
    """Each template pygeoapi renders, resolved the way its loader does:
    ours where we override it, pygeoapi's otherwise."""
    import pygeoapi

    served = {}
    for root in (Path(pygeoapi.__file__).parent / "templates", _html_templates_dir()):
        for path in root.rglob("*.html"):
            served[str(path.relative_to(root))] = path  # ours replace upstream
    return served


def test_served_templates_pin_every_cdn_library():
    unpinned = {}
    for name, path in _served_templates().items():
        for package, version in _CDN_PACKAGE.findall(path.read_text()):
            spec = package + version
            if version in ("", "@latest") and spec not in KNOWN_UNPINNED:
                unpinned.setdefault(spec, set()).add(name)

    assert unpinned == {}


def test_served_templates_load_markercluster_1x():
    loaders = {
        name: re.findall(r"leaflet\.markercluster(@[^/]+)?/", path.read_text())
        for name, path in _served_templates().items()
    }
    loaders = {name: versions for name, versions in loaders.items() if versions}

    assert set(loaders) == {
        "collections/edr/query.html",
        "collections/items/index.html",
        "collections/coverage/index.html",
    }
    for versions in loaders.values():
        assert versions == ["@1.5.3"] * 3


def _units_cells(runtime_config: dict, parameters: list[dict]) -> dict[str, str]:
    from babel import Locale
    from pygeoapi.util import render_j2_template

    data = {
        "id": "water_chemistry",
        "title": "Water Chemistry",
        "description": "",
        "keywords": [],
        "links": [],
        "extent": {"spatial": {"bbox": [[-109.0, 31.0, -103.0, 37.0]]}},
        "parameter_names": {p["id"]: p for p in parameters},
    }
    html = render_j2_template(
        runtime_config,
        runtime_config["server"]["templates"],
        "collections/collection.html",
        data,
        Locale("en"),
    )
    # Parameters rows only: id cell, name cell, units cell (the last before </tr>).
    rows = re.findall(r"<tr>\s*<td>([^<]*)</td>.*?<td>([^<]*)</td>\s*</tr>", html, re.S)
    return {parameter_id: unit for parameter_id, unit in rows}


def test_collection_page_renders_unitless_and_string_symbol_parameters(
    runtime_config,
):
    parameters = [
        {  # the shape StationEDRProvider.get_parameters publishes
            "id": "Ca",
            "type": "Parameter",
            "name": "Calcium",
            "observedProperty": {"id": "Ca", "label": {"en": "Calcium"}},
            "unit": {"symbol": "mg/L", "label": {"en": "milligrams per liter"}},
        },
        {  # a qualifier: no unit at all
            "id": "Ca qualifier",
            "type": "Parameter",
            "name": "Ca qualifier",
            "observedProperty": {
                "id": "Ca qualifier",
                "label": {"en": "Ca qualifier"},
                "description": {"en": "Laboratory qualifier"},
            },
        },
        {  # pygeoapi's own shape, which upstream's template expects
            "id": "Mg",
            "type": "Parameter",
            "name": "Magnesium",
            "observedProperty": {"id": "Mg", "label": {"en": "Magnesium"}},
            "unit": {"symbol": {"value": "mg/L", "type": "x"}},
        },
    ]

    cells = _units_cells(runtime_config, parameters)

    assert cells == {"Ca": "mg/L", "Ca qualifier": "", "Mg": "mg/L"}
