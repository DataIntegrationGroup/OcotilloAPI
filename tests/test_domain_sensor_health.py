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
"""Sensor health rules (domain/sensor_health.py). No database."""

from datetime import UTC, datetime, timedelta

from domain import sensor_health as rules

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def hours_ago(h: float) -> datetime:
    return NOW - timedelta(hours=h)


def series(values, every_hours=4):
    n = len(values)
    return [(hours_ago((n - 1 - i) * every_hours), v) for i, v in enumerate(values)]


def test_reporting_ok_within_two_intervals():
    assert rules.check_reporting(hours_ago(7), 240, NOW)["status"] == "ok"


def test_reporting_warns_past_two_and_is_critical_past_six_intervals():
    assert rules.check_reporting(hours_ago(9), 240, NOW)["status"] == "warning"
    assert rules.check_reporting(hours_ago(25), 240, NOW)["status"] == "critical"


def test_reporting_scales_with_interval():
    assert rules.check_reporting(hours_ago(3), 60, NOW)["status"] == "warning"


def test_reporting_without_data_is_critical():
    assert rules.check_reporting(None, 60, NOW)["status"] == "critical"


def test_battery_thresholds():
    assert rules.check_battery(None)["status"] == "unknown"
    assert rules.check_battery(8)["status"] == "critical"
    assert rules.check_battery(22)["status"] == "warning"
    assert rules.check_battery(30)["status"] == "ok"


def test_data_flags_negative_and_jumps():
    assert rules.check_data([40, 40.1, 40.2])["status"] == "ok"
    assert rules.check_data([40, 40, 58])["status"] == "warning"
    assert rules.check_data([40, -1, 40])["status"] == "critical"
    assert rules.check_data([])["status"] == "unknown"


def test_worst_status_ignores_unknown_unless_all_unknown():
    assert rules.worst_status(["ok", "unknown"]) == "ok"
    assert rules.worst_status(["unknown", "unknown"]) == "unknown"
    assert rules.worst_status(["ok", "warning", "critical"]) == "critical"


def test_evaluate_infers_interval_and_counts_days():
    result = rules.evaluate(readings=series([40, 40.1, 40.2, 40.1, 40]), now=NOW)
    assert result["reporting_interval_minutes"] == 240
    assert result["last_data_at"] == NOW
    assert len(result["daily_counts"]) == 14
    assert sum(d["received"] for d in result["daily_counts"]) == 5
    assert result["status"] == "ok"
    assert result["summary"] == ""


def test_evaluate_uses_the_deployment_interval_when_given():
    result = rules.evaluate(
        readings=series([40, 40], every_hours=4), now=NOW, interval_minutes=15
    )
    assert result["reporting_interval_minutes"] == 15


def test_evaluate_summarises_with_the_worst_failing_check():
    result = rules.evaluate(
        readings=series([40, 40.1], every_hours=4)[:1],
        now=NOW,
        battery_percent=22,
        fallback_interval_minutes=240,
    )
    # Last reading 4 h ago at a 4 h interval is fine; low battery is the issue.
    assert result["status"] == "warning"
    assert result["summary"].startswith("Battery low")


def test_evaluate_with_no_readings_is_critical():
    result = rules.evaluate(readings=[], now=NOW, fallback_interval_minutes=240)
    assert result["status"] == "critical"
    assert result["last_data_at"] is None
    assert result["reporting_interval_minutes"] == 240


def test_sort_key_puts_problems_first_then_oldest_data():
    rows = [
        {"status": "ok", "last_data_at": hours_ago(1)},
        {"status": "critical", "last_data_at": hours_ago(1)},
        {"status": "warning", "last_data_at": hours_ago(1)},
        {"status": "warning", "last_data_at": hours_ago(5)},
    ]
    rows.sort(key=rules.sort_key)
    assert [r["status"] for r in rows] == ["critical", "warning", "warning", "ok"]
    assert rows[1]["last_data_at"] == hours_ago(5)


def test_interval_minutes_converts_deployment_units():
    assert rules.interval_minutes(24, "hour") == 1440
    assert rules.interval_minutes(15, "minute") == 15
    assert rules.interval_minutes(30, "second") == 1
    assert rules.interval_minutes(2, "hours") == 120
    assert rules.interval_minutes(None, "hour") is None
    assert rules.interval_minutes(5, "fortnight") is None


def test_battery_shows_voltage_and_judges_it_only_with_thresholds():
    shown = rules.check_battery(None, 3.6)
    assert shown["status"] == rules.UNKNOWN
    assert shown["message"].startswith("3.6 V")
    assert rules.check_battery(None, 3.6, 3.4, 3.2)["status"] == rules.OK
    assert rules.check_battery(None, 3.3, 3.4, 3.2)["status"] == rules.WARNING
    assert rules.check_battery(None, 3.1, 3.4, 3.2)["status"] == rules.CRITICAL
    # Charge wins when a sensor reports both.
    assert rules.check_battery(80, 3.1, 3.4, 3.2)["status"] == rules.OK


def test_batched_sources_are_judged_by_delivery_not_recording_interval():
    week = 7 * 24 * 60

    def hours_ago(h):
        return NOW - timedelta(hours=h)

    # Hourly readings, but delivered weekly: 5 days old is on schedule.
    ok = rules.check_reporting(hours_ago(5 * 24), 60, NOW, week)
    assert ok["status"] == rules.OK
    assert "data arrives every week" in ok["message"]
    assert rules.check_reporting(hours_ago(12 * 24), 60, NOW, week)["status"] == (
        rules.WARNING
    )
    assert rules.check_reporting(hours_ago(22 * 24), 60, NOW, week)["status"] == (
        rules.CRITICAL
    )
    # Without a delivery cadence the same 5 days is far overdue.
    assert rules.check_reporting(hours_ago(5 * 24), 60, NOW)["status"] == (
        rules.CRITICAL
    )
