"""Parse measured flight telemetry with explicit alignment and location privacy."""

from __future__ import annotations

import csv
from datetime import datetime
from io import StringIO
from math import isfinite
from pathlib import Path
from xml.etree import ElementTree

from sutramotion.jobs.cancellation import checkpoint

_MAX_BYTES = 12 * 1024 * 1024
_MAX_ROWS = 120_000
_CLOCKS = {"time_ms": 1, "time_s": 1000, "time_us": .001, "time (us)": .001}
_FIELD_UNITS = {
    "gyro_x_dps": "deg/s", "gyro_y_dps": "deg/s", "gyro_z_dps": "deg/s",
    "accel_x_mps2": "m/s²", "accel_y_mps2": "m/s²", "accel_z_mps2": "m/s²",
    "altitude_m": "m", "speed_mps": "m/s", "battery_v": "V", "rssi_dbm": "dBm",
    "throttle_percent": "%", "link_quality_percent": "%",
    "latitude": "deg", "longitude": "deg",
}
_LOCATION = {"latitude", "longitude"}
_LIMITS = {
    "latitude": (-90, 90), "longitude": (-180, 180), "speed_mps": (0, 1000),
    "battery_v": (0, 500), "throttle_percent": (0, 100), "link_quality_percent": (0, 100),
}


def _number(value: str, field: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Telemetry contains an invalid value for {field}") from exc
    lower, upper = _LIMITS.get(field, (-1e18, 1e18))
    if not isfinite(number) or not lower <= number <= upper:
        raise ValueError(f"Telemetry value for {field} is outside its supported range")
    return number


def _csv_rows(contents: str, include_location: bool):
    try:
        reader = csv.DictReader(StringIO(contents), strict=True)
        names = [name.strip().lower() for name in reader.fieldnames or []]
        if len(names) != len(set(names)) or len(names) > 128:
            raise ValueError("Telemetry CSV requires unique column names and up to 128 columns")
        clocks = [name for name in names if name in _CLOCKS]
        if len(clocks) != 1:
            raise ValueError("Telemetry CSV requires one time_ms, time_s or time_us column")
        clock = clocks[0]
        reader.fieldnames = names
        fields = set(names) & set(_FIELD_UNITS)
        if not include_location:
            fields -= _LOCATION
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Telemetry CSV row length differs from the header")
            time_ms = _number(row[clock], clock) * _CLOCKS[clock]
            values = {field: _number(row[field], field) for field in sorted(fields) if row[field].strip()}
            yield time_ms, values
    except csv.Error as exc:
        raise ValueError("Telemetry CSV is malformed") from exc


def _gpx_rows(contents: str, include_location: bool):
    # ElementTree does not fetch network resources. Reject DTD/entity declarations before parsing.
    upper = contents.upper()
    if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
        raise ValueError("Telemetry GPX must omit DTD and entity declarations")
    try:
        root = ElementTree.fromstring(contents)
    except ElementTree.ParseError as exc:
        raise ValueError("Telemetry GPX is malformed") from exc
    if root.tag.rpartition("}")[2] != "gpx":
        raise ValueError("Telemetry GPX requires a GPX document")
    for point in root.findall(".//{*}trkpt"):
        text = point.findtext("{*}time")
        if not text:
            raise ValueError("Telemetry GPX track points require timestamps")
        try:
            time = datetime.fromisoformat(text.strip())
            if time.tzinfo is None:
                raise ValueError("timestamp requires a timezone")
            time_ms = time.timestamp() * 1000
        except (ValueError, OverflowError, OSError) as exc:
            raise ValueError("Telemetry GPX contains an invalid timestamp") from exc
        values = {}
        altitude = point.findtext("{*}ele")
        if altitude:
            values["altitude_m"] = _number(altitude, "altitude_m")
        if include_location:
            values["latitude"] = _number(point.get("lat", ""), "latitude")
            values["longitude"] = _number(point.get("lon", ""), "longitude")
        yield time_ms, values


def read_telemetry(source: Path, *, include_location: bool = False) -> dict:
    """Read validated local CSV or GPX; omit GPS coordinates and absolute time by default."""
    kind = source.suffix.lower().lstrip(".")
    parsers = {"csv": _csv_rows, "gpx": _gpx_rows}
    if kind not in parsers:
        raise ValueError("Telemetry accepts explicit-unit CSV or GPX track points")
    with source.open("rb") as stream:
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("Telemetry file exceeds 12 MiB")
    try:
        contents = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Telemetry text must use UTF-8") from exc

    records = []
    observed: set[str] = set()
    origin = None
    previous = None
    for ordinal, (clock, values) in enumerate(parsers[kind](contents, include_location)):
        if ordinal % 256 == 0:
            checkpoint()
        if ordinal >= _MAX_ROWS:
            raise ValueError("Telemetry exceeds 120,000 samples")
        if previous is not None and clock <= previous:
            raise ValueError("Telemetry timestamps must strictly increase")
        previous = clock
        if origin is None:
            origin = clock
        milliseconds = round(clock - origin, 3)
        if records and milliseconds <= records[-1]["time_ms"]:
            raise ValueError("Telemetry timestamps must be separated at microsecond precision")
        observed.update(values)
        records.append({"time_ms": milliseconds, **values})
    if len(records) < 2:
        raise ValueError("Telemetry requires at least two timestamped records")
    if not observed:
        raise ValueError("Telemetry has no supported measurements under the selected privacy settings")
    return {
        "format": kind, "records": records, "sample_count": len(records),
        "duration_ms": records[-1]["time_ms"],
        "field_units": {field: _FIELD_UNITS[field] for field in sorted(observed)},
        "precise_location_included": bool(observed & _LOCATION),
    }


def align_telemetry(
    report: dict, *, video_duration_ms: int, offset_ms: int = 0,
    anchors: tuple[tuple[int, int], tuple[int, int]] | None = None,
) -> dict:
    """Map relative log time onto the source using a declared offset or two checked sync anchors."""
    if not 0 < video_duration_ms or abs(offset_ms) > 7 * 24 * 60 * 60 * 1000:
        raise ValueError("Telemetry requires a valid video duration and offset")
    rate = 1.0
    method = "manual_offset" if offset_ms else "shared_start_assumption"
    shift = float(offset_ms)
    if anchors is not None:
        if offset_ms:
            raise ValueError("Supply offset or sync anchors")
        (first_log, first_media), (last_log, last_media) = anchors
        if (not 0 <= first_log < last_log <= report["duration_ms"]
                or not 0 <= first_media < last_media <= video_duration_ms):
            raise ValueError("Sync anchors must be increasing and inside the log and video")
        rate = (last_media - first_media) / (last_log - first_log)
        if not .90 <= rate <= 1.10:
            raise ValueError("Sync anchors imply a clock difference greater than 10 percent")
        shift = first_media - first_log * rate
        method = "manual_two_point_calibration"
    records = []
    for ordinal, record in enumerate(report["records"]):
        if ordinal % 256 == 0:
            checkpoint()
        source_ms = round(record["time_ms"] * rate + shift, 3)
        if 0 <= source_ms <= video_duration_ms:
            records.append({**record, "source_time_ms": source_ms})
    return {
        **report, "records": records, "sample_count": len(records),
        "alignment": {
            "method": method, "offset_ms": round(shift, 3),
            "estimated_drift_ppm": round((rate - 1) * 1_000_000, 2) if anchors else None,
            "verification": "Confirm synchronization against observed events in the source video.",
        },
    }
