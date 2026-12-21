"""pygeoapi's HTML templates, patched at startup (core/pygeoapi.py).

_write_html_templates copies the pygeoapi templates named in
HTML_TEMPLATE_PATCHES into each mount's runtime directory with exact
one-line edits, and the configs point server.templates.path there:

- collections/collection.html: upstream read ``parameter['unit']['symbol']
  ['value']`` for every EDR parameter. StationEDRProvider omits ``unit`` for a
  unitless parameter and publishes ``symbol`` as a string, so the HTML landing
  page of every EDR collection was a 500 in production.
- collections/{edr/query,items/index,coverage/index}.html: upstream loads
  leaflet.markercluster unversioned from unpkg, which resolves to 2.0.0, a
  release without the script they load. Every map drew no features.
"""

import re
from importlib.util import find_spec
from pathlib import Path

import pytest
import yaml

import core.pygeoapi as ocotillo_pygeoapi
from core.pygeoapi import (
    HTML_TEMPLATE_PATCHES,
    _internal_template_path,
    _upstream_templates_dir,
    _write_config,
    _write_html_templates,
)

pytestmark = pytest.mark.skipif(
    find_spec("pygeoapi") is None,
    reason="pygeoapi is not installed in this environment",
)

PATCHED_TEMPLATES = sorted({name for name, _, _ in HTML_TEMPLATE_PATCHES})


@pytest.fixture
def html_templates_dir(tmp_path) -> Path:
    return _write_html_templates(tmp_path)


@pytest.fixture(params=["public", "internal"])
def runtime_config(request, tmp_path, html_templates_dir, monkeypatch) -> dict:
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
    _write_config(
        path,
        server_url="http://test/ogcapi",
        html_templates_dir=html_templates_dir,
        include_edr=True,
        **kwargs,
    )
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_both_mounts_search_the_patched_templates(runtime_config, html_templates_dir):
    assert runtime_config["server"]["templates"] == {"path": str(html_templates_dir)}


@pytest.mark.parametrize(
    "template, upstream",
    [(name, upstream) for name, upstream, _ in HTML_TEMPLATE_PATCHES],
)
def test_each_patched_upstream_text_occurs_exactly_once(template, upstream):
    """A pygeoapi upgrade that changes or fixes a patched line fails here,
    instead of the patch silently no longer applying. When upstream fixes
    it, drop the entry from HTML_TEMPLATE_PATCHES."""
    text = (_upstream_templates_dir() / template).read_text(encoding="utf-8")

    assert text.count(upstream) == 1


@pytest.mark.parametrize("template", PATCHED_TEMPLATES)
def test_patched_templates_change_only_the_patched_lines(template, html_templates_dir):
    upstream = (_upstream_templates_dir() / template).read_text(encoding="utf-8")
    patched = (html_templates_dir / template).read_text(encoding="utf-8")
    patches = [p for p in HTML_TEMPLATE_PATCHES if p[0] == template]

    upstream_lines = upstream.splitlines()
    patched_lines = patched.splitlines()
    assert len(patched_lines) == len(upstream_lines)
    changed = [
        (before, after)
        for before, after in zip(upstream_lines, patched_lines)
        if before != after
    ]
    assert len(changed) == len(patches)
    for (_, old, new), (before, after) in zip(patches, changed):
        assert old in before
        assert after == before.replace(old, new)


def test_a_dropped_patch_leaves_no_stale_template(tmp_path, monkeypatch):
    """The runtime directory outlives the process, so a template patched by
    an earlier version must not keep shadowing pygeoapi's after its patch is
    dropped."""
    templates_dir = _write_html_templates(tmp_path)
    assert (templates_dir / "collections/items/index.html").is_file()

    monkeypatch.setattr(
        ocotillo_pygeoapi,
        "HTML_TEMPLATE_PATCHES",
        tuple(
            p for p in HTML_TEMPLATE_PATCHES if p[0] != "collections/items/index.html"
        ),
    )
    _write_html_templates(tmp_path)

    assert not (templates_dir / "collections/items/index.html").exists()
    assert (templates_dir / "collections/collection.html").is_file()


def test_startup_fails_when_a_patch_no_longer_matches(tmp_path, monkeypatch):
    monkeypatch.setattr(
        ocotillo_pygeoapi,
        "HTML_TEMPLATE_PATCHES",
        (("collections/collection.html", "<td>not in the template</td>", ""),),
    )

    with pytest.raises(RuntimeError, match="not once"):
        _write_html_templates(tmp_path)


# Unversioned or @latest CDN libraries that the served templates load and that
# still work. Each is a page that can break the day its package publishes an
# incompatible release, as leaflet.markercluster did. Pin one with an entry in
# HTML_TEMPLATE_PATCHES; do not add to this list without checking the page
# works.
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


def _served_templates(html_templates_dir: Path) -> dict[str, Path]:
    """Each template pygeoapi renders, resolved the way its loader does: the
    patched copy where there is one, pygeoapi's otherwise."""
    served = {}
    for root in (_upstream_templates_dir(), html_templates_dir):
        for path in root.rglob("*.html"):
            served[str(path.relative_to(root))] = path  # patched replace upstream
    return served


def test_served_templates_pin_every_cdn_library(html_templates_dir):
    unpinned = {}
    for name, path in _served_templates(html_templates_dir).items():
        for package, version in _CDN_PACKAGE.findall(path.read_text()):
            spec = package + version
            if version in ("", "@latest") and spec not in KNOWN_UNPINNED:
                unpinned.setdefault(spec, set()).add(name)

    assert unpinned == {}


def test_served_templates_load_markercluster_1x(html_templates_dir):
    loaders = {
        name: re.findall(r"leaflet\.markercluster(@[^/]+)?/", path.read_text())
        for name, path in _served_templates(html_templates_dir).items()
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
