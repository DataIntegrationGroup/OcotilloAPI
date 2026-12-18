# ===============================================================================
# Copyright 2026 ross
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
Sensor health rules: three checks every sensor gets, whatever its vendor.

- **Reporting**: time since the last reading against how often the sensor
  should deliver. Late past ``REPORTING_WARN_INTERVALS``, critical past
  ``REPORTING_CRITICAL_INTERVALS``.
- **Battery**: low under ``BATTERY_WARN_PERCENT``, critical under
  ``BATTERY_CRITICAL_PERCENT``, unknown when the sensor doesn't report one.
- **Data looks right**: recent readings are not negative and don't jump more
  than ``SERIES_JUMP_WARN`` between two readings.

A vendor source only supplies readings and whatever it knows (battery, extras).
``summarize_series`` and ``evaluate`` do the rest, so no rule here knows which
vendor a sensor came from.

Plain values in, plain dicts out: no database, no HTTP (ADR4).
"""

from datetime import date, datetime, timedelta
from itertools import pairwise

OK = "ok"
WARNING = "warning"
CRITICAL = "critical"
UNKNOWN = "unknown"

# Worst first. Unknown sorts after ok: no signal is not a problem by itself.
STATUS_RANK = {CRITICAL: 0, WARNING: 1, OK: 2, UNKNOWN: 3}

BATTERY_WARN_PERCENT = 30
BATTERY_CRITICAL_PERCENT = 15
REPORTING_WARN_INTERVALS = 2
REPORTING_CRITICAL_INTERVALS = 6
# Batched sources: one missed delivery is normal slack, three is a problem.
DELIVERY_WARN_INTERVALS = 1.5
DELIVERY_CRITICAL_INTERVALS = 3
SERIES_JUMP_WARN = 10.0
LOOKBACK_DAYS = 14
RECENT_READINGS = 6


_MINUTES_PER = {"second": 1 / 60, "minute": 1, "hour": 60, "day": 1440}


def interval_minutes(value: float | None, units: str | None) -> int | None:
    """A deployment's recording interval in whole minutes, or None if unknown."""
    if not value or value <= 0:
        return None
    per = _MINUTES_PER.get((units or "").strip().lower().rstrip("s"))
    if per is None:
        return None
    return max(1, round(value * per))


def format_interval(minutes: int) -> str:
    if minutes % (60 * 24) == 0:
        days = minutes // (60 * 24)
        if days == 7:
            return "week"
        return "day" if days == 1 else f"{days} days"
    if minutes % 60 == 0:
        return f"{minutes // 60} h"
    return f"{minutes} min"


def format_elapsed(then: datetime, now: datetime) -> str:
    minutes = max(0, round((now - then).total_seconds() / 60))
    if minutes < 60:
        return f"{minutes} min ago"
    hours = round(minutes / 60)
    if hours < 48:
        return f"{hours} h ago"
    return f"{round(hours / 24)} days ago"


def _check(key: str, label: str, status: str, message: str) -> dict:
    return {"key": key, "label": label, "status": status, "message": message}


def check_reporting(
    last_data_at: datetime | None,
    interval_minutes: int,
    now: datetime,
    delivery_minutes: int | None = None,
) -> dict:
    """How long since the last reading, against when it should have arrived.

    ``delivery_minutes`` is for sources that batch: a logger may record hourly
    but only reach the vendor's cloud weekly. Then lateness is judged against
    the delivery cadence, and the readings' own interval only sets the floor.
    """
    if last_data_at is None:
        return _check("reporting", "Reporting", CRITICAL, "No data received yet.")
    elapsed_minutes = (now - last_data_at).total_seconds() / 60
    ago = format_elapsed(last_data_at, now)

    if delivery_minutes and delivery_minutes > interval_minutes:
        cadence = f"data arrives every {format_interval(delivery_minutes)}"
        intervals = elapsed_minutes / delivery_minutes
        warn, critical = DELIVERY_WARN_INTERVALS, DELIVERY_CRITICAL_INTERVALS
    else:
        cadence = f"expected every {format_interval(interval_minutes)}"
        intervals = elapsed_minutes / interval_minutes
        warn, critical = REPORTING_WARN_INTERVALS, REPORTING_CRITICAL_INTERVALS

    if intervals > critical:
        return _check(
            "reporting",
            "Reporting",
            CRITICAL,
            f"Not reporting. Last reading {ago}, {cadence}.",
        )
    if intervals > warn:
        return _check(
            "reporting",
            "Reporting",
            WARNING,
            f"Late. Last reading {ago}, {cadence}.",
        )
    return _check(
        "reporting",
        "Reporting",
        OK,
        f"Last reading {ago}, on schedule ({cadence}).",
    )


def check_battery(
    battery_percent: float | None,
    battery_voltage: float | None = None,
    voltage_warn: float | None = None,
    voltage_critical: float | None = None,
) -> dict:
    """Judge charge when the sensor reports it, otherwise voltage.

    Voltage is judged only against thresholds the source supplies for its
    hardware; without them it is shown but not judged.
    """
    if battery_percent is not None:
        pct = round(battery_percent)
        if battery_percent < BATTERY_CRITICAL_PERCENT:
            return _check(
                "battery", "Battery", CRITICAL, f"Battery critically low ({pct}%)."
            )
        if battery_percent < BATTERY_WARN_PERCENT:
            return _check("battery", "Battery", WARNING, f"Battery low ({pct}%).")
        return _check("battery", "Battery", OK, f"{pct}%.")

    if battery_voltage is not None:
        volts = f"{battery_voltage:.1f} V"
        if voltage_critical is not None and battery_voltage < voltage_critical:
            return _check(
                "battery", "Battery", CRITICAL, f"Battery critically low ({volts})."
            )
        if voltage_warn is not None and battery_voltage < voltage_warn:
            return _check("battery", "Battery", WARNING, f"Battery low ({volts}).")
        if voltage_warn is None and voltage_critical is None:
            return _check(
                "battery",
                "Battery",
                UNKNOWN,
                f"{volts}. No low-battery threshold is set for this sensor.",
            )
        return _check("battery", "Battery", OK, f"{volts}.")

    return _check(
        "battery", "Battery", UNKNOWN, "This sensor doesn't report its battery."
    )


def check_data(values: list[float], unit: str = "") -> dict:
    """Judge the most recent readings, oldest first."""
    label = "Data looks right"
    recent = values[-RECENT_READINGS:]
    if not recent:
        return _check("data", label, UNKNOWN, "No recent readings to judge.")

    negative = next((v for v in recent if v < 0), None)
    if negative is not None:
        return _check(
            "data",
            label,
            CRITICAL,
            f"Readings look wrong. Got a negative value ({negative}).",
        )

    jumps = [b - a for a, b in pairwise(recent) if abs(b - a) > SERIES_JUMP_WARN]
    if jumps:
        biggest = max(jumps, key=abs)
        suffix = f" {unit}" if unit else ""
        return _check(
            "data",
            label,
            WARNING,
            f"Readings look jumpy. Changed {abs(biggest):.1f}{suffix} "
            "between two readings.",
        )
    return _check(
        "data",
        label,
        OK,
        f"Last {len(recent)} readings steady, no negative values.",
    )


def median_gap_minutes(times: list[datetime]) -> int | None:
    gaps = sorted(
        g for g in ((b - a).total_seconds() / 60 for a, b in pairwise(times)) if g > 0
    )
    if not gaps:
        return None
    return round(gaps[len(gaps) // 2])


def daily_counts(
    times: list[datetime], now: datetime, days: int = LOOKBACK_DAYS
) -> list[dict]:
    counts: dict[date, int] = {}
    for t in times:
        counts[t.date()] = counts.get(t.date(), 0) + 1
    out = []
    for i in range(days):
        day = (now - timedelta(days=days - 1 - i)).date()
        out.append({"date": day.isoformat(), "received": counts.get(day, 0)})
    return out


def worst_status(statuses: list[str]) -> str:
    known = [s for s in statuses if s != UNKNOWN]
    if not known:
        return UNKNOWN
    return min(known, key=lambda s: STATUS_RANK[s])


def evaluate(
    *,
    readings: list[tuple[datetime, float]],
    now: datetime,
    battery_percent: float | None = None,
    battery_voltage: float | None = None,
    voltage_warn: float | None = None,
    voltage_critical: float | None = None,
    interval_minutes: int | None = None,
    fallback_interval_minutes: int = 60,
    delivery_minutes: int | None = None,
    unit: str = "",
) -> dict:
    """Everything health-related about one sensor, from its readings.

    ``readings`` are ``(time, value)`` pairs in any order, times timezone-aware.
    ``interval_minutes`` comes from the deployment when it records one; without
    it the interval is the median gap between readings.
    """
    points = sorted(readings, key=lambda p: p[0])
    times = [t for t, _ in points]
    interval = (
        interval_minutes or median_gap_minutes(times) or fallback_interval_minutes
    )
    last = times[-1] if times else None

    checks = [
        check_reporting(last, interval, now, delivery_minutes),
        check_battery(battery_percent, battery_voltage, voltage_warn, voltage_critical),
        check_data([v for _, v in points], unit),
    ]
    status = worst_status([c["status"] for c in checks])
    failing = sorted(
        (c for c in checks if c["status"] in (CRITICAL, WARNING)),
        key=lambda c: STATUS_RANK[c["status"]],
    )
    return {
        "status": status,
        "summary": failing[0]["message"] if failing else "",
        "checks": checks,
        "last_data_at": last,
        "reporting_interval_minutes": interval,
        "daily_counts": daily_counts(times, now),
    }


def sort_key(row: dict) -> tuple:
    """Problems first, then longest since last data."""
    last = row.get("last_data_at")
    return (
        STATUS_RANK[row["status"]],
        last.timestamp() if last is not None else float("-inf"),
    )
