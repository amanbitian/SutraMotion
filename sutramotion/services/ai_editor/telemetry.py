"""Parse measured flight telemetry with explicit alignment and location privacy."""

from __future__ import annotations

import csv
from bisect import bisect_right
from datetime import datetime
from io import StringIO
from math import degrees, isfinite
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

from sutramotion.jobs.cancellation import checkpoint
from sutramotion.services.ai_editor.timeline import MAX_TIME_MS, Cue

_MAX_BYTES = 12 * 1024 * 1024
_MAX_ROWS = 120_000
_CLOCKS = {"time_ms": 1, "time_s": 1000, "time_us": .001, "time (us)": .001, "time (ms)": 1, "time (s)": 1000}
_GYRO_DPS = tuple(f"gyro_{axis}_dps" for axis in "xyz")
_GYRO_RAW = tuple(f"gyro_{axis}_raw" for axis in "xyz")
_RAW_COLUMNS = tuple(f"gyroadc[{index}]" for index in range(3))
_FIELD_UNITS = {
    "gyro_x_dps": "deg/s", "gyro_y_dps": "deg/s", "gyro_z_dps": "deg/s",
    "gyro_x_raw": "count", "gyro_y_raw": "count", "gyro_z_raw": "count",
    "accel_x_mps2": "m/s²", "accel_y_mps2": "m/s²", "accel_z_mps2": "m/s²",
    "altitude_m": "m", "speed_mps": "m/s", "battery_v": "V", "rssi_dbm": "dBm",
    "baro_altitude_m": "m",
    "throttle_percent": "%", "link_quality_percent": "%",
    "latitude": "deg", "longitude": "deg",
}
_BLACKBOX_COLUMNS = {
    "vbatlatest (v)": ("battery_v", 1.0),
    "vbatlatest (mv)": ("battery_v", .001),
    "baroalt (m)": ("baro_altitude_m", 1.0),
    "baroalt (cm)": ("baro_altitude_m", .01),
    "baroalt (ft)": ("baro_altitude_m", .3048),
    "gps_speed (m/s)": ("speed_mps", 1.0),
    "gps_speed (km/h)": ("speed_mps", 1 / 3.6),
    "gps_speed (mi/h)": ("speed_mps", .44704),
    **{f"gyroadc[{index}] (deg/s)": (field, 1.0) for index, field in enumerate(_GYRO_DPS)},
    **{f"gyroadc[{index}] (rad/s)": (field, degrees(1.0)) for index, field in enumerate(_GYRO_DPS)},
    **{f"accsmooth[{index}] (m/s/s)": (f"accel_{axis}_mps2", 1.0) for index, axis in enumerate("xyz")},
    **{f"accsmooth[{index}] (g)": (f"accel_{axis}_mps2", 9.80665) for index, axis in enumerate("xyz")},
}
_LOCATION = {"latitude", "longitude"}
_LIMITS = {
    "latitude": (-90, 90), "longitude": (-180, 180), "speed_mps": (0, 1000),
    "battery_v": (0, 500), "throttle_percent": (0, 100), "link_quality_percent": (0, 100),
}


def _number(value: str, field: str, scale: float = 1.0) -> float:
    try:
        number = float(value) * scale
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Telemetry contains an invalid value for {field}") from exc
    lower, upper = _LIMITS.get(field, (-1e18, 1e18))
    if not isfinite(number) or not lower <= number <= upper:
        raise ValueError(f"Telemetry value for {field} is outside its supported range")
    return number


def _read_csv(contents: str, include_location: bool):
    try:
        reader = csv.reader(StringIO(contents), strict=True)
        preamble = {}
        for line, row in enumerate(reader):
            if line >= 512:
                break
            names = [name.strip().lower() for name in row]
            blackbox = "loopiteration" in names and ("time" in names or bool(set(names) & _CLOCKS.keys()))
            if blackbox or bool(set(names) & _CLOCKS.keys()):
                return _blackbox_fields(names, preamble, blackbox, include_location), reader
            if len(row) == 2 and names[0] == "gyroscale":
                preamble[names[0]] = row[1]
    except csv.Error as exc:
        raise ValueError("Telemetry CSV is malformed") from exc
    raise ValueError("Telemetry CSV requires an explicit-unit time column or a Blackbox export header")


def _blackbox_fields(names: list[str], preamble: dict, blackbox: bool, include_location: bool) -> tuple:
    if len(names) != len(set(names)) or len(names) > 256:
        raise ValueError("Telemetry CSV requires unique column names and up to 256 columns")
    clocks = {**_CLOCKS, **({"time": .001} if blackbox else {})}
    matched = [(index, clocks[name]) for index, name in enumerate(names) if name in clocks]
    if len(matched) != 1:
        raise ValueError("Telemetry CSV requires exactly one time column")
    schema = {field: (field, 1.0) for field in _FIELD_UNITS}
    if blackbox:
        schema.update(_BLACKBOX_COLUMNS)
        try:
            gyro_scale = float(preamble.get("gyroscale", 0))
        except ValueError:
            gyro_scale = 0
        # The Viewer stores its normalized scale in radians per microsecond per count.
        # Its generic parser fallback of 0.0001 is not a valid usable calibration.
        calibrated = 0 < gyro_scale <= 1e-6
        raw_fields = _GYRO_DPS if calibrated else _GYRO_RAW
        factor = degrees(gyro_scale * 1_000_000) if calibrated else 1.0
        schema.update({column: (field, factor) for column, field in zip(_RAW_COLUMNS, raw_fields)})
    fields = [(index, *schema[name]) for index, name in enumerate(names) if name in schema
              and (include_location or schema[name][0] not in _LOCATION)]
    if len({field for _, field, _ in fields}) != len(fields):
        raise ValueError("Telemetry CSV contains multiple columns for the same measurement")
    dataset = "blackbox_viewer_csv" if blackbox and "time" in names else "blackbox_decode_csv" if blackbox else "explicit_unit_csv"
    return dataset, len(names), matched[0], fields


def _csv_rows(reader, layout: tuple):
    dataset, columns, (clock, clock_scale), fields = layout
    try:
        for row in reader:
            if not row:
                continue
            if len(row) != columns:
                raise ValueError("Telemetry CSV row length differs from the header")
            time_ms = _number(row[clock], "clock") * clock_scale
            values = {}
            for index, field, scale in fields:
                value = row[index].strip()
                if not value or (dataset.startswith("blackbox") and value.lower() == "nan"):
                    continue
                values[field] = _number(value, field, scale)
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
    if kind not in {"csv", "gpx"}:
        raise ValueError("Telemetry accepts explicit-unit CSV or GPX track points")
    with source.open("rb") as stream:
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("Telemetry file exceeds 12 MiB")
    try:
        contents = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Telemetry text must use UTF-8") from exc

    if kind == "csv":
        layout, reader = _read_csv(contents, include_location)
        observations = _csv_rows(reader, layout)
        dataset = layout[0]
    else:
        observations = _gpx_rows(contents, include_location)
        dataset = "gpx"

    records = []
    observed: set[str] = set()
    origin = None
    previous = None
    for ordinal, (clock, values) in enumerate(observations):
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
        "format": kind, "source_format": dataset, "records": records, "sample_count": len(records),
        "duration_ms": records[-1]["time_ms"],
        "field_units": {field: _FIELD_UNITS[field] for field in sorted(observed)},
        "precise_location_included": bool(observed & _LOCATION),
    }


def _correlation(first: np.ndarray, second: np.ndarray) -> float:
    a, b = first - np.mean(first), second - np.mean(second)
    denominator = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / denominator) if denominator > 1e-12 else -1.0


def _motion_estimate(report: dict, motion: list[tuple[int, float]], *, video_duration_ms: int,
                     offset_ms: int, search_ms: int) -> dict:
    if len(motion) > 6000 or not 250 <= search_ms <= 30_000:
        raise ValueError("Motion sync uses up to 6000 samples and a search radius of 250–30,000 ms")
    samples = np.asarray(motion, dtype=float)
    if samples.size == 0:
        return {"state": "indeterminate", "reason": "No measured optical motion samples"}
    if (samples.ndim != 2 or samples.shape[1] != 2 or not np.isfinite(samples).all()
            or not ((samples[:, 0] >= 0) & (samples[:, 0] <= video_duration_ms)).all()
            or not (np.diff(samples[:, 0]) > 0).all() or not ((samples[:, 1] >= 0) & (samples[:, 1] <= 1e12)).all()):
        raise ValueError("Motion samples require increasing source milliseconds and nonnegative motion magnitudes")
    if len(samples) < 20 or samples[-1, 0] - samples[0, 0] < 2000:
        return {"state": "indeterminate", "reason": "Motion sync needs 20 samples across at least two seconds"}
    gyro = []
    for fields in (_GYRO_DPS, _GYRO_RAW):
        gyro = [(row["time_ms"], *(row[field] for field in fields)) for row in report["records"]
                if all(field in row for field in fields)]
        if len(gyro) >= 20:
            break
    if len(gyro) < 20:
        return {"state": "indeterminate", "reason": "Three simultaneously recorded gyro axes are required"}
    gyro_data = np.asarray(gyro, dtype=float)
    times = gyro_data[:, 0]
    values = np.linalg.norm(gyro_data[:, 1:], axis=1)
    maximum_gap = min(500, max(30, 3 * np.median(np.diff(times))))
    step_ms = round(float(np.clip(np.median(np.diff(samples[:, 0])) / 2, 40, 250)))
    optical = samples[:, 1]
    minimum_overlap = max(20, int(np.ceil(len(samples) * .75)))

    def evidence(shift: int) -> tuple[float, float, int]:
        query = samples[:, 0] - shift
        right = np.clip(np.searchsorted(times, query), 1, len(times) - 1)
        matched = ((query >= times[0]) & (query <= times[-1]) & (times[right] - times[right - 1] <= maximum_gap))
        count = int(matched.sum())
        if count < minimum_overlap:
            return -1.0, -1.0, count
        first = optical[matched]
        second = np.interp(query[matched], times, values)
        mid = count // 2
        stable = min(_correlation(first[:mid], second[:mid]), _correlation(first[mid:], second[mid:]))
        return _correlation(first, second), stable, count

    ranked = []
    for shift_step in range(-(search_ms // step_ms), search_ms // step_ms + 1):
        if shift_step % 16 == 0:
            checkpoint()
        shift = offset_ms + shift_step * step_ms
        score, agreement, support = evidence(shift)
        ranked.append((score, agreement, support, shift))
    result = {"state": "indeterminate", "resolution_ms": step_ms, "optical_samples": len(samples)}
    score, stable, count, best = max(ranked)
    if score < .65 or stable < .45:
        return {**result, "reason": "Gyro and optical motion did not agree consistently across both halves"}
    runner_up = max((candidate[0] for candidate in ranked if abs(candidate[3] - best) > 2 * step_ms), default=1.0)
    if score - runner_up < .10:
        return {**result, "reason": "More than one offset matched the observed motion"}
    if abs(best - offset_ms) + step_ms > search_ms:
        return {**result, "reason": "The best match was at the edge of the configured search window"}
    return {"state": "matched", "offset_ms": best, "correlation": round(score, 3),
            "competing_offset_correlation": round(runner_up, 3), "minimum_half_correlation": round(stable, 3),
            "optical_samples": len(samples), "matched_samples": count, "resolution_ms": step_ms,
            "gyro_unit": "deg/s" if fields == _GYRO_DPS else "count"}


def align_telemetry(
    report: dict, *, video_duration_ms: int, offset_ms: int = 0,
    anchors: tuple[tuple[int, int], tuple[int, int]] | None = None,
    optical_motion: list[tuple[int, float]] | None = None, search_ms: int = 5000,
) -> dict:
    """Map log time using manual anchors, or bounded gyro/optical offset estimation when requested."""
    if not 0 < video_duration_ms or abs(offset_ms) > 7 * 24 * 60 * 60 * 1000:
        raise ValueError("Telemetry requires a valid video duration and offset")
    rate = 1.0
    method = "manual_offset" if offset_ms else "shared_start_assumption"
    shift = float(offset_ms)
    motion_evidence = None
    if optical_motion is not None:
        if anchors is not None:
            raise ValueError("Supply sync anchors or optical motion")
        motion_evidence = _motion_estimate(report, optical_motion, video_duration_ms=video_duration_ms,
                                           offset_ms=offset_ms, search_ms=search_ms)
        if motion_evidence["state"] == "matched":
            shift = motion_evidence["offset_ms"]
            method = "optical_gyro_offset"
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
            "motion_evidence": motion_evidence,
            "verification": "Confirm synchronization against observed events in the source video.",
        },
    }


_OVERLAYS = {
    "speed_mps": ("Speed", "km/h", 3.6, 1), "altitude_m": ("Altitude", "m", 1.0, 1),
    "baro_altitude_m": ("Baro altitude", "m", 1.0, 1), "battery_v": ("Battery", "V", 1.0, 2),
    "rssi_dbm": ("RSSI", "dBm", 1.0, 0), "throttle_percent": ("Throttle", "%", 1.0, 0),
    "link_quality_percent": ("Link", "%", 1.0, 0),
    **{field: (f"Gyro {axis.upper()}", "deg/s", 1.0, 0) for field, axis in zip(_GYRO_DPS, "xyz")},
}


def telemetry_cues(aligned_report: dict, *, fields: list[str], source_in_ms: int, source_out_ms: int,
                   start_ms: int = 0, speed: float = 1.0, interval_ms: int = 1000) -> list[Cue]:
    """Project fresh recorded values onto the edited span without inventing location or measurements."""
    if (not 0 <= source_in_ms < source_out_ms <= MAX_TIME_MS or not 0 <= start_ms <= MAX_TIME_MS
            or not .25 <= speed <= 4 or not 250 <= interval_ms <= 10_000):
        raise ValueError("Telemetry overlay requires valid clip times, speed and a 250–10,000 ms interval")
    if (not 1 <= len(fields) <= 4 or len(set(fields)) != len(fields)
            or any(field not in _OVERLAYS or field not in aligned_report["field_units"] for field in fields)):
        raise ValueError("Select up to four recorded overlay measurements. Coordinates and raw counts are excluded")
    if (source_out_ms - source_in_ms + interval_ms - 1) // interval_ms > 300:
        raise ValueError("Telemetry overlay exceeds 300 updates. Select a shorter clip or larger interval")
    records = aligned_report["records"]
    observed = [row["source_time_ms"] for row in records]
    fresh_ms = min(1000, interval_ms)
    cues = []
    for moment in range(source_in_ms, source_out_ms, interval_ms):
        checkpoint()
        index = bisect_right(observed, moment) - 1
        if index < 0 or moment - observed[index] >= fresh_ms:
            continue
        sample = records[index]
        values = []
        for field in fields:
            if field in sample:
                label, unit, factor, places = _OVERLAYS[field]
                values.append(f"{label} {sample[field] * factor:.{places}f} {unit}")
        if values:
            cue_start = start_ms + round((moment - source_in_ms) / speed)
            visible_to = min(moment + interval_ms, observed[index] + fresh_ms, source_out_ms)
            cue_end = start_ms + round((visible_to - source_in_ms) / speed)
            if cue_start < cue_end:
                cues.append(Cue(id=f"telemetry-{cue_start}", start_ms=cue_start, end_ms=cue_end, text=" · ".join(values)))
    return cues
