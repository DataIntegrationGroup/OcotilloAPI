# ===============================================================================
# Copyright 2025 ross
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ===============================================================================
"""
A PostgreSQL-backed OGC API - EDR provider for pygeoapi (see ADR3).

pygeoapi's bundled EDR providers target gridded/xarray data. Ocotillo's
observational data is relational point/time-series, so this provider serves
CoverageJSON directly from the publication-filtered ``ogc_manual_waterlevels`` and
``ogc_water_chemistry`` views.

Each backing view is a flat table with one row per reading. Every view has the
station columns::

    id, thing_id, thing_type, name, longitude, latitude, release_status

plus the independent-axis column the collection names in ``independent_axis``
(``{"axis": "t", "column": "datetime"}`` for a time series), and optionally:

    <instance_field>  e.g. a deployment id, exposed as EDR instances

Parameters are not fixed columns. Each entry in the collection's
``parameter_columns`` names a group of columns that carries one parameter value
per row::

    name_column         the parameter's name, read from the data (SELECT DISTINCT)
    value_column        its value, of the entry's data_type (float/integer/string)
    unit_symbol_column  its unit symbol (e.g. 'mg/L'), or None for a parameter
                        without one
    unit_label_column   its unit's spelled-out label (e.g. 'milligrams per
                        liter'), or None for a parameter without one
    lexicon_category    for a categorical parameter, the lexicon category whose
                        terms are its allowed values (published as CoverageJSON
                        categories); None otherwise

A categorical entry (one with a lexicon_category) qualifies the measured
entry (one without) on the same row: the two parameters named on a row are a
pair. Where a qualifier's categories include ``NOT_REPORTED``, the provider
fills that qualifier at each axis value where its pair has no reading at all,
leaving the paired value null (see ``_fill_not_reported``). Collections whose
categories lack the term, such as manual_waterlevels, are never filled.

so a view can carry several parameters on one row (wide), many parameters down
one name column (long), or both. ``ogc_manual_waterlevels``, for example::

    observation_parameter_name  'groundwater level below ground surface'
    observation_value           value - COALESCE(measuring_point_height, 0)
    observation_unit_symbol     'ft'
    observation_unit_label      'feet'
    qualifier_parameter_name    'groundwater level reason'
    qualifier_value             groundwater_level_reason
    (no unit columns)

Rules the views must follow:

- emit the name on every row that carries the parameter, even when the value
  is null, or discovery can miss the parameter entirely; a null name means
  the row carries nothing for that entry;
- a name appears in only one ``parameter_columns`` entry, with one unit;
- a unit symbol always has the same label.

A unit is published with its symbol and label, and is left out entirely when
the symbol is null: CoverageJSON lets ``unit`` be omitted but does not allow
``"symbol": null``.

The provider groups rows by station (``thing_id``) into one CoverageJSON
coverage each, with one range per parameter along the independent axis.
Parameters on the same row share an axis index. Only a time axis
(``PointSeries``) is supported today.
"""

import copy
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, date

import psycopg2
from psycopg2.extras import RealDictCursor

from pygeoapi.provider.base import (
    ProviderConnectionError,
    ProviderNoDataError,
)
from pygeoapi.provider.base_edr import BaseEDRProvider

from core.ogc_field_metadata import describe_fields, table_entries

LOGGER = logging.getLogger(__name__)

GEOGRAPHIC_CRS = {
    "coordinates": ["x", "y"],
    "system": {
        "type": "GeographicCRS",
        "id": "http://www.opengis.net/def/crs/OGC/1.3/CRS84",
    },
}

TEMPORAL_RS = {
    "coordinates": ["t"],
    "system": {"type": "TemporalRS", "calendar": "Gregorian"},
}

_ENV_RE = re.compile(r"\$\{([^}]+)\}")

# pygeoapi builds a new provider for every request, and discovery
# (get_fields) scans the whole backing view, so what it finds is cached here
# for every provider of the same relation. Keyed by connection, relation and
# parameter_columns spec; see _field_cache_key. A new parameter or unit in the
# data shows up once its entry expires.
FIELD_CACHE_TTL_SECONDS = 300
# key -> (monotonic expiry, {attribute name: discovered value})
_field_cache = {}
_field_cache_lock = threading.Lock()
# what get_fields discovers, all of it cached together
_DISCOVERED_ATTRIBUTES = (
    "_fields",
    "_lexicon_categories",
    "_kept_units",
    "_published_units",
    "_unit_labels",
)


def clear_field_cache():
    """Drop every cached discovery, so the next provider discovers afresh."""
    with _field_cache_lock:
        _field_cache.clear()


# The qualifier published where a parameter has no reading at an axis value,
# e.g. an analyte no sample was analyzed for on a date. A lexicon term (in
# edr_water_chemistry_qualifiers); only qualifiers whose categories include it
# are filled. See the water chemistry contract, "Not analyzed on this date".
NOT_REPORTED = "Not analyzed on this date"


def _expand_env(value):
    """Expand ``${VAR}`` references in a config value using the environment."""
    if not isinstance(value, str):
        return value
    return _ENV_RE.sub(lambda m: os.environ.get(m.group(1), ""), value)


def categories_from_lexicon(rows):
    """CoverageJSON categories from lexicon ``term``/``definition`` rows.

    Each category's id and label are the term. A description is added only
    where the definition says more than the term itself; many lexicon terms
    are their own definition, and repeating them adds nothing.
    """
    categories = []
    for row in rows:
        term, definition = row["term"], row["definition"]
        category = {"id": term, "label": {"en": term}}
        if definition and definition != term:
            category["description"] = {"en": definition}
        categories.append(category)
    return categories


class StationEDRProvider(BaseEDRProvider):
    """EDR provider serving CoverageJSON from a flat ogc_* readings view."""

    # Whether get_fields completed a discovery (fresh or cached) that read
    # every parameter_columns entry. Once it has, _is_off_unit skips rows of
    # parameters it did not find, which can only have reached the view since
    # a cached discovery was made.
    _discovery_complete = False

    def __init__(self, provider_def):
        super().__init__(provider_def)

        data = provider_def.get("data", {})
        self._conn_args = {
            "host": _expand_env(data.get("host", "localhost")),
            "port": int(_expand_env(str(data.get("port", 5432)))),
            "dbname": _expand_env(data.get("dbname", "postgres")),
            "user": _expand_env(data.get("user", "")),
            "password": _expand_env(data.get("password", "")),
        }
        # The backing view is a trusted, config-supplied identifier.
        self.table = provider_def["table"]
        self.id_field = provider_def["id_field"]
        self.parameter_columns = provider_def["parameter_columns"]
        self.station_properties = provider_def["station_properties"]
        self.independent_axis = provider_def["independent_axis"]["axis"]
        self.independent_axis_column_name = provider_def["independent_axis"]["column"]
        self.independent_axis_type = provider_def["independent_axis"]["type"]

        # optional - .get defaults to None if not present
        self.instance_field = provider_def.get("instance_field")

        if self.independent_axis == "t":
            self.domain_type = "PointSeries"

            if self.independent_axis_type == "date":
                self.independent_axis_transformer = date.isoformat
            elif self.independent_axis_type == "datetime":
                self.independent_axis_transformer = datetime.isoformat
            else:
                raise ValueError(
                    f"Unsupported independent axis type: {self.independent_axis_type}"
                )

            self.referencing = [GEOGRAPHIC_CRS, TEMPORAL_RS]
        else:
            # Only "t" (time) is currently supported as the independent axis.
            # Future support for other independent axes (e.g., vertical "z") may be added here.
            raise ValueError(f"Unsupported independent axis: {self.independent_axis}")

        self._fields = {}
        # parameter name -> CoverageJSON categories, for categorical parameters.
        # Filled by get_fields during discovery, since names come from the data.
        self._lexicon_categories = {}

        # Each request loads its own provider; get_fields reuses a discovery
        # made within FIELD_CACHE_TTL_SECONDS for the same relation.
        # parameter name -> the one unit symbol published for it, for
        # parameters whose rows report more than one (R13); rows in other
        # units are skipped. Filled by get_fields.
        self._kept_units = {}
        # parameter name -> the unit symbol (or None) published for it, for
        # every discovered parameter. A cached discovery can predate a unit
        # that arrived since; _is_off_unit skips such rows rather than publish
        # them under this unit. Filled by get_fields.
        self._published_units = {}
        # parameter name -> the label of its published unit symbol, for every
        # parameter with a unit. Kept off the field dicts, which pygeoapi
        # publishes on /schema. Filled by get_fields.
        self._unit_labels = {}
        self.get_fields()

    # ------------------------------------------------------------------ db
    def _connect(self):
        try:
            return psycopg2.connect(cursor_factory=RealDictCursor, **self._conn_args)
        except psycopg2.Error as err:
            LOGGER.error(f"EDR provider connection error: {err}")
            raise ProviderConnectionError(str(err))

    def _fetch(self, sql, params=None):
        conn = None
        try:
            conn = self._connect()
            with conn.cursor() as cur:
                cur.execute(sql, params or [])
                return cur.fetchall()
        except psycopg2.Error as err:
            LOGGER.error(f"EDR provider query error: {err}")
            raise ProviderConnectionError(str(err))
        finally:
            if conn is not None:
                conn.close()

    def _has_column(self, column):
        """Whether the backing relation exposes ``column``.

        Reads pg_attribute rather than information_schema.columns: the
        chemistry collections are backed by materialized views, which
        information_schema does not list at all.
        """
        try:
            rows = self._fetch(
                "SELECT 1 FROM pg_attribute "
                "WHERE attrelid = to_regclass(%s) AND attname = %s "
                "AND attnum > 0 AND NOT attisdropped LIMIT 1",
                [self.table, column],
            )
        except ProviderConnectionError:
            # View may not exist yet (e.g. OpenAPI generation before migrate).
            return False
        return bool(rows)

    # -------------------------------------------------------------- fields
    def get_fields(self):
        """Return the parameter-name fields present in the backing view.

        In an EDR provider ``fields`` are the parameters, not the supporting view's
        columns in the database.

        Each call hands back fresh per-field dicts. pygeoapi's
        get_collection_schema mutates what a provider returns in place --
        popping ``format``, assigning ``x-ogc-role`` -- so returning the
        cached dicts themselves would let one request's edits accumulate on
        the next one's response.
        """
        if self._fields:
            return {name: dict(field) for name, field in self._fields.items()}

        key = self._field_cache_key()
        with _field_cache_lock:
            entry = _field_cache.get(key)
        if entry is not None and entry[0] > time.monotonic():
            # copies, so a provider's edits never reach the cached values
            for attribute, value in copy.deepcopy(entry[1]).items():
                setattr(self, attribute, value)
            self._discovery_complete = True
            return {name: dict(field) for name, field in self._fields.items()}

        # A discovery that could not read a relation (e.g. the view does not
        # exist yet) is not cached, so its empty field set does not stick.
        discovery_failed = False
        fields = {}

        # parameter name -> {unit symbol: row count} (symbol None for a
        # parameter without a unit column, or a row with a null unit)
        unit_counts = {}
        # parameter name -> {unit symbol: unit label}
        unit_labels = {}
        # unit symbol -> names of the parameters using it, for symbols whose
        # label is the symbol itself; logged once per symbol after discovery
        unlabelled_units = {}

        # parameter name -> CoverageJSON categories
        lexicon_categories = {}

        # The fetched dict is the per-category cache, so chemistry qualifiers sharing a category cost one query.
        fetched = {}  # lexicon category -> categories, so each is queried once
        for spec in self.parameter_columns:
            name_column = spec["name_column"]
            unit_symbol_column = spec["unit_symbol_column"] or "NULL"
            unit_label_column = spec["unit_label_column"] or "NULL"
            data_type = spec["data_type"]
            lexicon_category = spec["lexicon_category"]

            try:
                # One row per (parameter, unit symbol, unit label) with its row
                # count. GROUP BY/ORDER BY use SELECT-list positions (1 = name,
                # 2 = symbol, 3 = label) so the query also works when the unit
                # columns are the literal NULL; keep them in step if the
                # SELECT list changes.
                rows = self._fetch(
                    f"SELECT {name_column} AS parameter_name, "
                    f"{unit_symbol_column} AS unit_symbol, "
                    f"{unit_label_column} AS unit_label, "
                    f"COUNT(*) AS row_count "
                    f"FROM {self.table} WHERE {name_column} IS NOT NULL "
                    f"GROUP BY 1, 2, 3 ORDER BY 1"
                )
                if lexicon_category and rows and lexicon_category not in fetched:
                    fetched[lexicon_category] = self._create_lexicon_categories(
                        lexicon_category
                    )
            except ProviderConnectionError:
                # View may not exist yet (e.g. OpenAPI generation before migrate).
                LOGGER.warning(
                    "View may not exist yet (e.g. OpenAPI generation before migrate)."
                )
                discovery_failed = True
                continue

            for row in rows:
                parameter_name = row["parameter_name"]
                unit_symbol = row["unit_symbol"]

                # A label equal to its symbol usually means the view had no
                # mapping for the spelling and passed it through. A null
                # symbol (a qualifier, or a unitless ratio) has no unit to
                # label, so it is not checked.
                if unit_symbol is not None and unit_symbol == row["unit_label"]:
                    unlabelled_units.setdefault(unit_symbol, set()).add(parameter_name)

                counts = unit_counts.setdefault(parameter_name, {})
                counts[unit_symbol] = counts.get(unit_symbol, 0) + row["row_count"]
                # the view maps each symbol to one label; setdefault keeps the
                # first if it ever does not
                unit_labels.setdefault(parameter_name, {}).setdefault(
                    unit_symbol, row["unit_label"]
                )
                fields[parameter_name] = {
                    "type": "number" if data_type == "float" else data_type,
                    "title": parameter_name,
                    "description": parameter_name,
                }

                # a categorical parameter's allowed values: categories for
                # CoverageJSON and parameter_names, enum for /schema. Names
                # sharing a lexicon category share one list.
                if lexicon_category:
                    categories = fetched[lexicon_category]
                    if not categories:
                        # this is to catch cases where a lexicon category has no terms
                        # often indicating a misconfiguration or missing data in the lexicon.
                        LOGGER.warning(
                            "%s: lexicon category %r has no terms; %r is published "
                            "without categories.",
                            self.table,
                            lexicon_category,
                            parameter_name,
                        )
                    lexicon_categories[parameter_name] = categories
                    fields[parameter_name]["enum"] = [c["id"] for c in categories]

        # One warning per unlabelled symbol, naming every parameter using it,
        # rather than one per parameter: discovery runs on every request.
        for unit_symbol, names in sorted(unlabelled_units.items()):
            LOGGER.warning(
                "%s: unit %r has no label of its own, likely a spelling the "
                "view does not map; used by %s.",
                self.table,
                unit_symbol,
                ", ".join(repr(name) for name in sorted(names)),
            )

        # R13: a parameter is published in one unit. When its rows report more
        # than one, the most common unit is kept and rows in any other unit are
        # skipped -- in coverages and in the row filter (_filters) -- rather
        # than publishing values under a unit they are not in.
        kept_units = {}
        kept_unit_labels = {}
        published_units = {}
        for parameter_name, counts in unit_counts.items():
            # most rows first; ties broken by unit (None last) so the choice
            # is the same on every request
            ranked = sorted(
                counts.items(),
                key=lambda item: (-item[1], item[0] is None, str(item[0])),
            )
            unit = ranked[0][0]
            published_units[parameter_name] = unit
            # NULL in the SQL arrives as None, not the string "NULL".
            # x-ogc-unit is the OGC name pygeoapi publishes on /schema; the
            # label stays off the field dict (see _unit_labels).
            if unit is not None:
                fields[parameter_name]["x-ogc-unit"] = unit
                label = unit_labels[parameter_name][unit]
                if label is not None:
                    kept_unit_labels[parameter_name] = label
            if len(ranked) > 1:
                kept_units[parameter_name] = unit
                LOGGER.warning(
                    "%s: parameter %r reports more than one unit; publishing its "
                    "%d rows in %r and skipping %s.",
                    self.table,
                    parameter_name,
                    ranked[0][1],
                    unit,
                    ", ".join(f"{n} rows in {u!r}" for u, n in ranked[1:]),
                )
        self._kept_units = kept_units
        self._published_units = published_units
        self._unit_labels = kept_unit_labels

        # Same prose source as the feature collections, keyed by parameter
        # name rather than column name. Parameter names are read out of the
        # data, so an undocumented analyte keeps its generated title.
        self._lexicon_categories = lexicon_categories
        self._fields = describe_fields(self.table, fields)

        if not discovery_failed:
            self._discovery_complete = True
            discovered = copy.deepcopy(
                {
                    attribute: getattr(self, attribute)
                    for attribute in _DISCOVERED_ATTRIBUTES
                }
            )
            with _field_cache_lock:
                _field_cache[key] = (
                    time.monotonic() + FIELD_CACHE_TTL_SECONDS,
                    discovered,
                )
        return {name: dict(field) for name, field in self._fields.items()}

    def _field_cache_key(self):
        """The discovery cache key: which database, which relation, and the
        parameter_columns spec, since two collections may read one relation
        through different columns."""
        conn_args = self._conn_args
        return (
            conn_args.get("host"),
            conn_args.get("port"),
            conn_args.get("dbname"),
            self.table,
            json.dumps(self.parameter_columns, sort_keys=True, default=str),
        )

    @property
    def fields(self):
        return self.get_fields()

    def get_parameters(self, parameters=None, as_list=False):
        """EDR parameter metadata for the collection page (``parameter_names``).

        Overrides BaseEDRProvider.get_parameters, which reads
        ``field["x-ogc-unit"]`` unconditionally: a parameter without a unit,
        like a categorical qualifier, would raise KeyError and 500 the
        collection page. Here ``unit`` is published only when the field has
        one, and in the same shape as the CoverageJSON parameters block: the
        symbol as a plain string, plus the label when the view supplies one.

        The base class also types the symbol as UCUM. Not every symbol here
        is a UCUM code ('per mil', 'TU', 'epm', 'deg C'), so no type is
        claimed.
        """
        fields = self.fields  # one call: each access builds fresh copies
        names = list(parameters) if parameters else list(fields)

        out_params = {}
        for name in names:
            field = fields[name]
            label = field.get("title", name)
            parameter = {
                "id": name,
                "type": "Parameter",
                "name": label,
                "observedProperty": {"id": name, "label": {"en": label}},
            }
            if field.get("description") is not None:
                parameter["observedProperty"]["description"] = {
                    "en": field["description"]
                }
            if field.get("x-ogc-unit") is not None:
                parameter["unit"] = {"symbol": field["x-ogc-unit"]}
                label = self._unit_labels.get(name)
                if label is not None:
                    parameter["unit"]["label"] = {"en": label}
            if name in self._lexicon_categories:
                parameter["observedProperty"]["categories"] = self._lexicon_categories[
                    name
                ]
            out_params[name] = parameter

        return list(out_params.values()) if as_list else out_params

    # ----------------------------------------------------------- instances
    def instances(self):
        """List transducer-deployment instance identifiers.

        Named for pygeoapi's EDR contract, not ours: ``get_collection_edr_
        instances`` calls ``p.instances()`` and ``p.instance(id)``, and
        ``BaseEDRProvider`` *returns* (rather than raises) a
        ``NotImplementedError`` instance from both. A provider that spells
        these ``get_instances``/``get_instance`` therefore does not override
        anything -- /instances iterates the NotImplementedError object and
        500s, and /instances/{id}/... validates against a truthy object, so
        any id at all is accepted.
        """
        if not self.instance_field:
            return []
        rows = self._fetch(
            f"SELECT DISTINCT {self.instance_field} AS iid "  # noqa: S608
            f"FROM {self.table} WHERE {self.instance_field} IS NOT NULL "
            f"ORDER BY {self.instance_field}"
        )
        return [str(row["iid"]) for row in rows]

    def instance(self, instance):
        """Validate an instance identifier."""
        return str(instance) in set(self.instances())

    # ------------------------------------------------------------ queries
    def locations(
        self,
        select_properties=None,
        datetime_=None,
        location_id=None,
        instance=None,
        bbox=None,
        **kwargs,
    ):
        """
        EDR locations query.

        With ``location_id`` set, return a CoverageJSON CoverageCollection for
        that station; otherwise return a GeoJSON FeatureCollection of the
        stations that have data.
        """
        if location_id is not None:
            rows = self._read(
                thing_id=location_id,
                datetime_=datetime_,
                select_properties=select_properties,
                instance=instance,
            )
            return self._coverage_collection(rows, select_properties=select_properties)

        # location listing: one feature per station with data
        clauses, params = self._filters(
            datetime_=datetime_,
            select_properties=select_properties,
            instance=instance,
            bbox=bbox,
        )

        non_specific_station_columns = [
            "thing_id",
            "thing_type",
            "name",
            "longitude",
            "latitude",
        ]
        specific_station_columns = [
            c for c in self.station_properties if c not in non_specific_station_columns
        ]
        columns = ", ".join(non_specific_station_columns + specific_station_columns)

        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._fetch(
            f"SELECT DISTINCT ON (thing_id) {columns} "  # noqa: S608 (trusted table/columns)
            f"FROM {self.table}{where} "
            "ORDER BY thing_id",
            params,
        )
        return {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "id": row["thing_id"],
                    "geometry": {
                        "type": "Point",
                        "coordinates": [row["longitude"], row["latitude"]],
                    },
                    "properties": self._station_properties(row),
                }
                for row in rows
            ],
        }

    def _station_properties(self, row):
        """GeoJSON properties for one station on /locations.

        Each column in the collection's ``station_properties`` config is
        published under its own name.
        """
        return {column: row[column] for column in self.station_properties}

    def area(
        self, wkt=None, select_properties=None, datetime_=None, instance=None, **kwargs
    ):
        """EDR area query: coverages for stations within a WKT polygon."""
        rows = self._read(
            wkt=wkt,
            datetime_=datetime_,
            select_properties=select_properties,
            instance=instance,
        )
        return self._coverage_collection(rows, select_properties=select_properties)

    def position(
        self, wkt=None, select_properties=None, datetime_=None, instance=None, **kwargs
    ):
        """EDR position query: coverages for stations intersecting the WKT."""
        rows = self._read(
            wkt=wkt,
            datetime_=datetime_,
            select_properties=select_properties,
            instance=instance,
        )
        return self._coverage_collection(rows, select_properties=select_properties)

    def cube(
        self, bbox=None, select_properties=None, datetime_=None, instance=None, **kwargs
    ):
        """EDR cube query: coverages for stations within a bbox."""
        rows = self._read(
            bbox=bbox,
            datetime_=datetime_,
            select_properties=select_properties,
            instance=instance,
        )
        return self._coverage_collection(rows, select_properties=select_properties)

    # --------------------------------------------------------- read/filter
    """
    Developer's notes:
    datetime_ filters the axis column, which for a time series (axis "t") is
    the time column. pygeoapi also passes the EDR `z` parameter, which arrives
    in the query methods' **kwargs and is ignored, as the water-level contract
    says. When a vertical-profile collection (axis "z") is added:
      - thread z through locations/area/position/cube -> _read -> _filters;
      - z filters the axis column (depth/elevation);
      - datetime_ must filter the profile's own time column instead, not the
        axis -- add a separate time column to independent_axis config;
      - coverages group by station + profile, not station alone.

    """

    def _filters(
        self, datetime_=None, select_properties=None, instance=None, bbox=None, wkt=None
    ):
        clauses = []
        params = []
        if datetime_:
            start, end = self._parse_interval(datetime_)
            if start is not None:
                clauses.append(f"{self.independent_axis_column_name} >= %s")
                params.append(start)
            if end is not None:
                clauses.append(f"{self.independent_axis_column_name} <= %s")
                params.append(end)
        if self._kept_units:
            # Skip the whole row when any parameter on it is in a unit other
            # than its kept one (R13) -- the observation is unpublishable, and
            # so is its qualifier on the same row. Mirrors _is_off_unit, so
            # /locations lists no station whose only rows are off-unit.
            kept_names = sorted(self._kept_units)
            kept_units = [self._kept_units[name] for name in kept_names]
            for s in self.parameter_columns:
                if s["unit_symbol_column"] is None:
                    continue
                # The alias's columns are named so they cannot shadow the
                # view's: were a view's unit column called `unit`, an alias
                # column `unit` would capture the bare reference, comparing
                # the kept unit with itself.
                clauses.append(
                    "NOT EXISTS (SELECT 1 FROM unnest(%s::text[], %s::text[]) "
                    "AS kept_units(kept_parameter_name, kept_unit) "
                    f"WHERE kept_parameter_name = {s['name_column']} "
                    f"AND kept_unit IS DISTINCT FROM {s['unit_symbol_column']})"
                )
                params.extend([kept_names, kept_units])
        if select_properties:
            names = list(select_properties)
            clauses.append(
                "("
                + " OR ".join(
                    f"{s['name_column']} = ANY(%s)" for s in self.parameter_columns
                )
                + ")"
            )
            params.extend([names] * len(self.parameter_columns))
        if instance and self.instance_field:
            clauses.append(f"{self.instance_field} = %s")
            params.append(instance)
        if bbox:
            clauses.append("longitude BETWEEN %s AND %s AND latitude BETWEEN %s AND %s")
            params.extend([bbox[0], bbox[2], bbox[1], bbox[3]])
        if wkt is not None:
            clauses.append(
                "ST_Intersects("
                "ST_SetSRID(ST_MakePoint(longitude, latitude), 4326), "
                "ST_GeomFromText(%s, 4326))"
            )
            params.append(wkt.wkt if hasattr(wkt, "wkt") else str(wkt))
        return clauses, params

    def _read(
        self,
        thing_id=None,
        wkt=None,
        bbox=None,
        datetime_=None,
        select_properties=None,
        instance=None,
    ):
        clauses, params = self._filters(
            datetime_=datetime_,
            select_properties=select_properties,
            instance=instance,
            bbox=bbox,
            wkt=wkt,
        )
        if thing_id is not None:
            clauses.append("thing_id = %s")
            params.append(thing_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""

        columns = [
            "thing_id",
            "longitude",
            "latitude",
            self.independent_axis_column_name,
        ]
        for parameter_column_set in self.parameter_columns:
            for key in (
                "name_column",
                "value_column",
                "unit_symbol_column",
                "unit_label_column",
            ):
                column = parameter_column_set[key]
                if column is not None and column not in columns:
                    columns.append(column)

        # only one row per independent axis is kept
        # id breaks ties between rows at the same axis value, so the row kept
        # by _coverage_collection's duplicate check is the same on every request.
        return self._fetch(
            f"SELECT {', '.join(columns)} "  # noqa: S608 (trusted, config-supplied columns)
            f"FROM {self.table}{where} "
            f"ORDER BY thing_id, {self.independent_axis_column_name}, {self.id_field}",
            params,
        )

    # ------------------------------------------------------- coveragejson
    def _parameter_documentation(self, parameter_name):
        """Documented title/description for one EDR parameter, or ``{}`` if
        undocumented in ogc-field-descriptions.yml and log with a warning."""
        entry = table_entries(self.table).get(parameter_name)
        if entry is None:
            LOGGER.warning(
                "No field description for EDR parameter %r in %s; "
                "falling back to its name.",
                parameter_name,
                self.table,
            )
            return {}
        return entry

    def _is_off_unit(self, row):
        """Whether any parameter on ``row`` is in a unit other than its kept
        one (R13), which makes the whole row unpublishable.

        Whole row, not just that value: in a wide view the row's other
        parameters (e.g. the groundwater level reason) qualify that very
        observation, and must not be published without it.

        Also checked against every parameter's published unit, not only the
        mixed-unit ones in _kept_units: discovery is cached, so a unit that
        reached the view since would otherwise be published under the
        cached one. For the same reason a parameter the discovery did not
        find at all is skipped: its unit was never chosen, so its rows could
        mix units under one label. It appears once the cache expires. The
        SQL row filter (_filters) does not check either, so for up to
        FIELD_CACHE_TTL_SECONDS /locations may list a station whose only
        rows are skipped here.
        """
        for parameter_column_set in self.parameter_columns:
            unit_symbol_column = parameter_column_set["unit_symbol_column"]
            if unit_symbol_column is None:
                continue
            name = row[parameter_column_set["name_column"]]
            if (
                self._discovery_complete
                and name is not None
                and name not in self._published_units
            ):
                return True
            for units in (self._kept_units, self._published_units):
                if name in units and row[unit_symbol_column] != units[name]:
                    return True
        return False

    @staticmethod
    def _unit(row, parameter_column_set):
        """The CoverageJSON unit for ``row``'s parameter, or None to leave
        ``unit`` out.

        Left out when the entry has no unit columns (a categorical qualifier)
        or the row's symbol is null (a unitless ratio such as Sr87:Sr86):
        CoverageJSON allows no ``unit`` but not ``"symbol": null``. The label
        is added only when the view supplies one.
        """
        symbol_column = parameter_column_set["unit_symbol_column"]
        symbol = row[symbol_column] if symbol_column is not None else None
        if symbol is None:
            return None

        unit = {"symbol": symbol}
        label_column = parameter_column_set["unit_label_column"]
        label = row[label_column] if label_column is not None else None
        if label is not None:
            unit["label"] = {"en": label}
        return unit

    def _collect_not_reported_pairs(self, row, not_reported):
        """Record, from one row, which parameter each fillable qualifier
        qualifies.

        The categorical entries (lexicon_category set) on a row qualify its
        measured entry (no lexicon_category). A qualifier is fillable when its
        categories include NOT_REPORTED. Read from every row, before the
        duplicate check, so a pair is known even when the row is skipped.
        """
        measured = [
            row[s["name_column"]]
            for s in self.parameter_columns
            if not s["lexicon_category"] and row[s["name_column"]] is not None
        ]
        if len(measured) != 1:
            # nothing to qualify, or no way to tell which one is qualified
            return
        for parameter_column_set in self.parameter_columns:
            if not parameter_column_set["lexicon_category"]:
                continue
            qualifier_name = row[parameter_column_set["name_column"]]
            if qualifier_name is None or qualifier_name in not_reported:
                continue
            categories = self._lexicon_categories.get(qualifier_name, [])
            if any(c["id"] == NOT_REPORTED for c in categories):
                not_reported[qualifier_name] = measured[0]

    @staticmethod
    def _fill_not_reported(ranges, filled, not_reported):
        """Fill each qualifier's slots with NOT_REPORTED where neither it nor
        the parameter it qualifies has a reading.

        Decided per axis value, not per row: two samples sharing a date share
        one slot, so an analyte read by either is not "not reported".
        ``filled`` is checked rather than the values, because a reading may
        itself be null (a null value recorded with a '<' qualifier), and that
        slot is reported. Only qualifiers in the response are filled, and only
        on the response's axis, so ``?parameter-name=`` naming one analyte
        gets no filled slots: its axis holds only that analyte's dates.
        """
        for qualifier_name, qualified_name in not_reported.items():
            qualifier_range = ranges.get(qualifier_name)
            if qualifier_range is None:
                continue
            for i in range(len(qualifier_range["values"])):
                if (qualifier_name, i) in filled or (qualified_name, i) in filled:
                    continue
                qualifier_range["values"][i] = NOT_REPORTED

    def _publishes(self, row, parameter_column_set, selected_properties):
        """Whether ``row``'s parameter in ``parameter_column_set`` goes into
        the coverage: the row has one in that column, and the request did not
        name only other parameters. Off-unit rows are skipped before this.
        """
        name = row[parameter_column_set["name_column"]]
        return name is not None and (
            selected_properties is None or name in selected_properties
        )

    def _coverage_collection(self, rows, select_properties=None):
        # _filters already keeps off-unit rows out of the query; this keeps
        # the coverage right for rows from anywhere else
        rows = [row for row in rows if not self._is_off_unit(row)]
        if not rows:
            raise ProviderNoDataError("No data found")

        # parameter name -> the ids of its categories, for categorical
        # parameters; built once per request rather than once per reading
        category_ids = {
            name: {c["id"] for c in categories}
            for name, categories in self._lexicon_categories.items()
        }

        # only keep the selected properties if specified
        selected_properties = set(select_properties) if select_properties else None

        # collect unique parameter metadata, where a parameter is assumed to always have the same unit
        # if a unit exists for that parameter
        parameters = {}
        stations = {}
        for row in rows:
            stations.setdefault(row["thing_id"], []).append(row)
            for parameter_column_set in self.parameter_columns:
                name = row[parameter_column_set["name_column"]]

                # Off-unit rows were dropped above, so the unit taken from the
                # row below is the parameter's published unit (x-ogc-unit).
                if not self._publishes(row, parameter_column_set, selected_properties):
                    continue

                if name not in parameters:
                    # A CoverageJSON client reads observedProperty.label for the
                    # display name and description for the explanation; both were
                    # the raw parameter name before the field metadata existed.
                    entry = self._parameter_documentation(name)
                    parameters[name] = {
                        "type": "Parameter",
                        "description": {"en": entry.get("description", name)},
                        "observedProperty": {
                            "id": name,
                            "label": {"en": entry.get("title", name)},
                        },
                    }

                    # a categorical parameter lists its allowed values. .get, not
                    # [name]: a name added to the view after discovery ran has
                    # no entry, and is published without categories.
                    categories = self._lexicon_categories.get(name)
                    if categories is not None:
                        parameters[name]["observedProperty"]["categories"] = categories

                    unit = self._unit(row, parameter_column_set)
                    if unit is not None:
                        parameters[name]["unit"] = unit

        # (parameter name, lexicon category, value) -> thing id -> readings,
        # for categorical values outside their categories. Logged once per
        # key after the loop: an unmapped legacy code (e.g. 'M') appears on
        # many readings, and a warning per reading per request would drown
        # out the rest.
        uncategorized = {}

        # build the coverage for each station, one at a time
        coverages = []
        for thing_id, station_rows in stations.items():
            lon = station_rows[0]["longitude"]
            lat = station_rows[0]["latitude"]

            # union of independent axis - e.g. timestamp or vertical depth - across params for this station
            independent_axis_raw_values = sorted(
                {r[self.independent_axis_column_name] for r in station_rows}
            )

            # used to look up the data with the raw independent axis values since transformed
            # values may not work (e.g. after converting timestamps to ISO format)
            independent_axis_index = {
                raw_value: i for i, raw_value in enumerate(independent_axis_raw_values)
            }

            # one range per parameter where each range's values are the same length
            # (meaning None if a parameter was not reported for a particular independent axis value,
            # such as when a parameter is not reported for a particular timestamp or depth)
            ranges = {}

            # (parameter name, axis index value) slots already filled. Tracked
            # separately from the values: a filled slot may hold None (a
            # reason-only reading), so `values[i] is not None` cannot tell
            # and could pair values and their qualifiers incorrectly

            # filled is a set of (name, axis index value) tuples indicating which slots have been filled
            filled = set()
            # qualifier name -> the name of the parameter it qualifies, for
            # qualifiers that can read NOT_REPORTED
            not_reported = {}
            for r in station_rows:
                axis_value = r[self.independent_axis_column_name]
                i = independent_axis_index[axis_value]
                self._collect_not_reported_pairs(r, not_reported)

                # this row's (parameter_column_set, name) pairs to publish. A
                # None name leaves the slot None, keeping every range the same
                # length; an unselected name is left out.
                row_parameters = [
                    (parameter_column_set, r[parameter_column_set["name_column"]])
                    for parameter_column_set in self.parameter_columns
                    if self._publishes(r, parameter_column_set, selected_properties)
                ]

                # Keep or skip the whole row, so a value and its qualifier
                # always come from the same row. Rows arrive ordered by id
                # within an axis value (_read), so the lowest id wins. Keyed by
                # name as well as index: in a long view (water_chemistry)
                # several parameters legitimately share an axis value.
                duplicates = [name for _, name in row_parameters if (name, i) in filled]
                if duplicates:
                    LOGGER.warning(
                        "Duplicate row for %s at %s=%s in station %s; keeping "
                        "the first row as ordered by id and skipping this one.",
                        ", ".join(repr(name) for name in duplicates),
                        self.independent_axis_column_name,
                        axis_value,
                        thing_id,
                    )
                    continue

                for parameter_column_set, name in row_parameters:
                    if name not in ranges:
                        ranges[name] = {
                            "type": "NdArray",
                            "dataType": parameter_column_set["data_type"],
                            "axisNames": [self.independent_axis],
                            "shape": [len(independent_axis_raw_values)],
                            "values": [None] * len(independent_axis_raw_values),
                        }

                    # this check is only for categorical parameters with defined categories
                    # which is why it checks that value is not None and categories is not None
                    # because the value is a categorical qualifier. The value is
                    # still published as recorded; it is only counted for the
                    # warning logged after the loop.
                    value = r[parameter_column_set["value_column"]]
                    allowed = category_ids.get(name)
                    if (
                        allowed is not None
                        and value is not None
                        and value not in allowed
                    ):
                        key = (name, parameter_column_set["lexicon_category"], value)
                        readings = uncategorized.setdefault(key, {})
                        readings[thing_id] = readings.get(thing_id, 0) + 1
                    ranges[name]["values"][i] = value
                    filled.add((name, i))

            self._fill_not_reported(ranges, filled, not_reported)

            # transform the raw independent axis values for the coverage output (e.g., ISO formatted timestamps)
            coverages.append(
                {
                    "type": "Coverage",
                    "id": str(thing_id),
                    "domain": {
                        "type": "Domain",
                        "domainType": self.domain_type,
                        "axes": {
                            "x": {"values": [lon]},
                            "y": {"values": [lat]},
                            self.independent_axis: {
                                "values": [
                                    self.independent_axis_transformer(raw_value)
                                    for raw_value in independent_axis_raw_values
                                ]
                            },
                        },
                        "referencing": self.referencing,
                    },
                    "ranges": ranges,
                }
            )

        self._log_uncategorized(uncategorized)

        return {
            "type": "CoverageCollection",
            "domainType": self.domain_type,
            "parameters": parameters,
            "coverages": coverages,
        }

    # -------------------------------------------------------------- helpers
    def _log_uncategorized(self, uncategorized):
        """Log one warning per (parameter, value) that is not a term in the
        parameter's lexicon category, instead of one warning per reading.

        The warning names the lexicon category, says the value was still
        published unchanged (as the value itself), and gives the total readings in this request (after its
        bbox, datetime and parameter-name filters, not the database total)
        and every thing id they came from, uncapped, so the log shows where
        the uncategorized data resides."""
        for (name, lexicon_category, value), readings in sorted(
            uncategorized.items(), key=lambda item: (item[0][0], str(item[0][2]))
        ):
            thing_ids = ", ".join(str(s) for s in sorted(readings))
            LOGGER.warning(
                "%s: %r value %r is not a term in lexicon category %r; "
                "published as %r in %d reading(s) in this request, "
                "at things with ids %s.",
                self.table,
                name,
                value,
                lexicon_category,
                value,
                sum(readings.values()),
                thing_ids,
            )

    @staticmethod
    def _parse_interval(datetime_):
        """Split an EDR datetime parameter into (start, end); '..' = open."""
        if "/" in datetime_:
            start, end = datetime_.split("/", 1)
            start = None if start in ("", "..") else start
            end = None if end in ("", "..") else end
            return start, end
        return datetime_, datetime_

    def _create_lexicon_categories(self, lexicon_category):
        """CoverageJSON categories for one lexicon category, read from the DB.

        The lexicon is the source of truth for a categorical parameter's
        allowed values, so the categories list every term in the category,
        not only the ones that occur in the response.
        """
        rows = self._fetch(
            "SELECT DISTINCT t.term, t.definition "
            "FROM lexicon_term t "
            "JOIN lexicon_term_category_association a ON a.term_id = t.id "
            "JOIN lexicon_category c ON c.id = a.category_id "
            "WHERE c.name = %s "
            "ORDER BY t.term",
            [lexicon_category],
        )
        return categories_from_lexicon(rows)

    def __repr__(self):
        return f"<StationEDRProvider> {self.table}"
