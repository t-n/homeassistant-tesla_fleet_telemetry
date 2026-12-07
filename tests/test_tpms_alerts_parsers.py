"""Unit tests for TPMS TireLocation and alert parsers (no HA runtime)."""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path


def _install_ha_stubs() -> None:
    """Provide minimal homeassistant stubs for parsers import."""
    ha = types.ModuleType("homeassistant")
    ha.__path__ = []  # mark as package
    ha_const = types.ModuleType("homeassistant.const")

    class Platform:
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"
        DEVICE_TRACKER = "device_tracker"

    ha_const.Platform = Platform
    ha_util = types.ModuleType("homeassistant.util")
    ha_util.__path__ = []
    ha_dt = types.ModuleType("homeassistant.util.dt")

    def parse_datetime(value: str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    ha_dt.parse_datetime = parse_datetime
    ha_dt.now = datetime.now
    ha_dt.utcnow = datetime.utcnow
    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.const"] = ha_const
    sys.modules["homeassistant.util"] = ha_util
    sys.modules["homeassistant.util.dt"] = ha_dt


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_REPO_ROOT = Path(__file__).resolve().parents[1]
_COMPONENT = _REPO_ROOT / "custom_components" / "tesla_fleet_stream"
_install_ha_stubs()

# Load as a lightweight package so relative imports in parsers work.
_pkg = types.ModuleType("tesla_fleet_stream")
_pkg.__path__ = [str(_COMPONENT)]
sys.modules["tesla_fleet_stream"] = _pkg
_load_module("tesla_fleet_stream.const", _COMPONENT / "const.py")
parsers = _load_module("tesla_fleet_stream.parsers", _COMPONENT / "parsers.py")

extract_tpms_warnings = parsers.extract_tpms_warnings
extract_alerts = parsers.extract_alerts
alert_name_token = parsers.alert_name_token
is_washer_fluid_alert = parsers.is_washer_fluid_alert


_ALL_CLEAR = {
    "front_left": False,
    "front_right": False,
    "rear_left": False,
    "rear_right": False,
}


class ExtractTpmsWarningsTests(unittest.TestCase):
    def test_invalid_sentinel_is_all_clear(self) -> None:
        self.assertEqual(extract_tpms_warnings({"invalid": True}), _ALL_CLEAR)

    def test_fleet_invalid_string_is_all_clear(self) -> None:
        self.assertEqual(extract_tpms_warnings("<invalid>"), _ALL_CLEAR)
        self.assertEqual(extract_tpms_warnings("null"), _ALL_CLEAR)
        self.assertEqual(extract_tpms_warnings("Invalid"), _ALL_CLEAR)

    def test_unrecognized_string_is_none(self) -> None:
        # "clear" is not a TireLocation enum name; leave previous sample alone.
        self.assertIsNone(extract_tpms_warnings("clear"))

    def test_empty_tire_location_is_all_clear(self) -> None:
        self.assertEqual(extract_tpms_warnings({}), _ALL_CLEAR)

    def test_partial_proto3_defaults_missing_false(self) -> None:
        self.assertEqual(
            extract_tpms_warnings({"front_left": True}),
            {
                "front_left": True,
                "front_right": False,
                "rear_left": False,
                "rear_right": False,
            },
        )

    def test_timestamp_only_is_none(self) -> None:
        self.assertIsNone(
            extract_tpms_warnings({"CreatedAt": "2026-11-15T10:00:00Z"})
        )


class ExtractAlertsTests(unittest.TestCase):
    def test_history_ignored(self) -> None:
        self.assertIsNone(
            extract_alerts(
                {"StartedAt": "2026-11-15T10:00:00Z", "Audiences": ["Customer"]},
                topic_alert_name="VCFRONT_a185_washerFluidLow",
                subtopic="history",
            )
        )

    def test_current_active_without_name_uses_topic(self) -> None:
        events = extract_alerts(
            {"StartedAt": "2026-11-15T10:00:00Z", "Audiences": ["Customer"]},
            topic_alert_name="VCFRONT_a185_washerFluidLow",
            subtopic="current",
        )
        assert events is not None
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["active"])
        self.assertEqual(events[0]["name"], "VCFRONT_a185_washerFluidLow")

    def test_current_ended_at_is_clear(self) -> None:
        events = extract_alerts(
            {
                "StartedAt": "2026-11-15T10:00:00Z",
                "EndedAt": "2026-11-15T12:00:00Z",
                "Audiences": ["Customer"],
            },
            topic_alert_name="VCFRONT_a185_washerFluidLow",
            subtopic="current",
        )
        assert events is not None
        self.assertFalse(events[0]["active"])

    def test_null_payload_is_not_synthetic_clear(self) -> None:
        self.assertIsNone(
            extract_alerts(
                None,
                topic_alert_name="VCFRONT_a185_washerFluidLow",
                subtopic="current",
            )
        )


class WasherTokenTests(unittest.TestCase):
    def test_token_extraction(self) -> None:
        self.assertEqual(
            alert_name_token("VCFRONT_a185_washerFluidLow"), "washerFluidLow"
        )
        self.assertEqual(
            alert_name_token("VCFRONT_a361_washerFluidLowMomentary"),
            "washerFluidLowMomentary",
        )

    def test_allowlist_excludes_momentary(self) -> None:
        self.assertTrue(is_washer_fluid_alert("VCFRONT_a185_washerFluidLow"))
        self.assertTrue(is_washer_fluid_alert("MCU_u002_washerFluidLow"))
        self.assertTrue(
            is_washer_fluid_alert("BCFRONT_w043_WndshldWashFluidLow")
        )
        self.assertFalse(
            is_washer_fluid_alert("VCFRONT_a361_washerFluidLowMomentary")
        )
        self.assertFalse(is_washer_fluid_alert("APP_w269_autopilotLimited"))


if __name__ == "__main__":
    unittest.main()
