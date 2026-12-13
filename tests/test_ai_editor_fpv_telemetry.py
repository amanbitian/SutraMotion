from __future__ import annotations

import json
from itertools import pairwise
from math import pi

import numpy as np
import pytest

from sutramotion.media.ffmpeg import run_ffmpeg
from sutramotion.services.ai_editor.fpv_telemetry import measure_optical_motion
from sutramotion.services.ai_editor.media import inspect, sha256
from sutramotion.services.ai_editor.render import render
from sutramotion.services.ai_editor.telemetry import (
    align_telemetry,
    read_telemetry,
    telemetry_cues,
)
from sutramotion.services.ai_editor.timeline import Clip, Profile, Timeline, Track


def test_blackbox_viewer_preamble_and_raw_gyro_columns_are_private(tmp_path):
    flight = tmp_path / "viewer.csv"
    preamble = '"Firmware revision","Betaflight 4.5.0"\n"DeviceUID","private-serial"\n"Craft name","Private drone"\n'
    columns = '"loopIteration","time","gyroADC[0]","gyroADC[1]","gyroADC[2]","GPS_coord[0]","GPS_speed","debug[0]"\n'
    rows = '100,5500000,15,-20,30,527000000,800,500\n101,5520000,20,NaN,45,527000100,900,510\n'
    flight.write_text(preamble + columns + rows, encoding="utf-8")
    report = read_telemetry(flight, include_location=True)
    assert report["source_format"] == "blackbox_viewer_csv"
    assert report["records"] == [{"time_ms": 0, "gyro_x_raw": 15, "gyro_y_raw": -20, "gyro_z_raw": 30},
                               {"time_ms": 20, "gyro_x_raw": 20, "gyro_z_raw": 45}]
    assert "private-serial" not in json.dumps(report) and "Private drone" not in json.dumps(report)
    assert not report["precise_location_included"]
    flight.write_text(preamble + f'"gyroScale",{pi / 180 / 1_000_000}\n' + columns + rows, encoding="utf-8")
    calibrated = read_telemetry(flight)
    assert calibrated["field_units"] == {"gyro_x_dps": "deg/s", "gyro_y_dps": "deg/s", "gyro_z_dps": "deg/s"}
    assert calibrated["records"][0]["gyro_y_dps"] == pytest.approx(-20)


def test_unit_tagged_blackbox_decoder_csv_uses_explicit_measurements(tmp_path):
    flight = tmp_path / "decode.csv"
    flight.write_text("loopIteration,time (ms),gyroADC[2] (rad/s),vbatLatest (V),baroAlt (cm),GPS_speed (km/h)\n"
                      "212,4131,1.5707963,16.12,-63,27\n213,4151,3.1415926,15.93,175,36\n", encoding="utf-8")
    report = read_telemetry(flight)
    assert report["source_format"] == "blackbox_decode_csv"
    last = report["records"][1]
    assert last["time_ms"] == 20 and last["gyro_z_dps"] == pytest.approx(180)
    assert last["speed_mps"] == 10 and last["baro_altitude_m"] == 1.75


def test_gyro_optical_alignment_confirms_nonperiodic_offset_and_exposes_evidence(tmp_path):
    pulses = [(900, 150, 20), (1670, 122, 7), (2010, 90, 17), (2870, 100, 15), (4020, 115, 11),
              (5750, 145, 14), (6370, 104, 19), (7070, 145, 8), (8020, 98, 16), (8920, 135, 14)]

    def waveform(times):
        return sum(height * np.exp(-((times - center) / width) ** 2) for center, width, height in pulses)

    flight = tmp_path / "motion.csv"
    times = np.arange(0, 11_000, 20)
    values = waveform(times)
    flight.write_text("time_ms,gyro_x_dps,gyro_y_dps,gyro_z_dps\n" + "".join(
        f"{time},0,0,{value:.6f}\n" for time, value in zip(times, values)), encoding="utf-8")
    offset = 680
    optical_times = np.arange(720, 10_200, 80)
    optical = [(int(time), float(value / 20)) for time, value in zip(optical_times, waveform(optical_times - offset))]
    report = align_telemetry(read_telemetry(flight), video_duration_ms=11_200, optical_motion=optical, search_ms=2200)
    assert report["alignment"]["method"] == "optical_gyro_offset"
    assert report["alignment"]["offset_ms"] == offset
    match = report["alignment"]["motion_evidence"]
    assert match["state"] == "matched" and match["correlation"] > .98 and match["minimum_half_correlation"] > .98
    assert report["alignment"]["estimated_drift_ppm"] is None


def test_periodic_motion_leaves_manual_offset_unchanged(tmp_path):
    flight = tmp_path / "ambiguous.csv"
    times = np.arange(0, 12_000, 20)
    log_values = 2 + np.sin(times * 2 * pi / 1000)
    flight.write_text("time_ms,gyro_x_dps,gyro_y_dps,gyro_z_dps\n" + "".join(
        f"{time},0,0,{value:.5f}\n" for time, value in zip(times, log_values)), encoding="utf-8")
    optical_times = np.arange(2000, 10_000, 80)
    optical_values = 2 + np.sin((optical_times - 700) * 2 * pi / 1000)
    optical = [(int(time), float(value)) for time, value in zip(optical_times, optical_values)]
    report = align_telemetry(read_telemetry(flight), video_duration_ms=12_000, offset_ms=300,
                             optical_motion=optical, search_ms=2000)
    assert report["alignment"]["method"] == "manual_offset"
    assert report["alignment"]["offset_ms"] == 300
    assert report["alignment"]["motion_evidence"]["state"] == "indeterminate"


def test_telemetry_cue_projection_respects_timing_privacy_and_stale_gaps(tmp_path):
    flight = tmp_path / "overlay.csv"
    flight.write_text("time_ms,speed_mps,battery_v,latitude\n"
                      "0,10,15.6,52.4\n850,12,15.1,52.4\n4000,20,14.8,52.4\n", encoding="utf-8")
    aligned = align_telemetry(read_telemetry(flight, include_location=True), video_duration_ms=5500, offset_ms=200)
    cues = telemetry_cues(aligned, fields=["speed_mps", "battery_v"], source_in_ms=200, source_out_ms=5000,
                          start_ms=1000, speed=2.0, interval_ms=1000)
    assert [(cue.start_ms, cue.end_ms) for cue in cues] == [(1000, 1500), (1500, 1925), (3000, 3400)]
    assert cues[0].text == "Speed 36.0 km/h · Battery 15.60 V"
    with pytest.raises(ValueError, match="Coordinates"):
        telemetry_cues(aligned, fields=["latitude"], source_in_ms=200, source_out_ms=5000)


def test_optical_motion_samples_actual_decoded_timestamps(tmp_path):
    pytest.importorskip("cv2")
    target = tmp_path / "rotating-grid.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=4", "-vf",
                "rotate=0.22*t:fillcolor=black,format=yuv420p", "-c:v", "libx264", "-threads", "2",
                str(target)], timeout=25)
    observed = measure_optical_motion(target, start_ms=500, end_ms=3500)
    assert len(observed) > 15 and all(500 < point[0] < 3500 for point in observed)
    assert all(first[0] < second[0] for first, second in pairwise(observed))
    assert max(point[1] for point in observed) > .02


def test_recorded_telemetry_cues_render_as_timed_overlay(tmp_path):
    source = tmp_path / "plain-background.mp4"
    run_ffmpeg(["-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=2", "-c:v", "libx264",
                "-threads", "2", str(source)], timeout=20)
    flight = tmp_path / "overlay.csv"
    flight.write_text("time_ms,speed_mps,battery_v\n0,10,15.6\n500,12,15.2\n1000,15,14.8\n", encoding="utf-8")
    report = align_telemetry(read_telemetry(flight), video_duration_ms=2000, offset_ms=500)
    cues = telemetry_cues(report, fields=["speed_mps", "battery_v"], source_in_ms=0, source_out_ms=2000, interval_ms=500)
    timeline = Timeline(profile=Profile(width=320, height=180, fps=25), tracks=[
        Track(id="picture", name="Picture", kind="video", clips=[Clip(id="shot", asset_id="black", start_ms=0, source_out_ms=2000)]),
        Track(id="telemetry", name="Recorded telemetry", kind="caption", cues=cues),
    ])
    output = tmp_path / "burned-telemetry.mp4"
    assets = {"black": {**inspect(source), "id": "black", "sha256": sha256(source)}}
    assert render(timeline, assets, lambda _: source, output, tmp_path / "cache", preview=False)["full_decode"]
    captions = output.with_suffix(".srt").read_text(encoding="utf-8")
    assert "00:00:00,500 --> 00:00:01,000\nSpeed 36.0 km/h · Battery 15.60 V" in captions

    def bright_pixels(at):
        frame = tmp_path / f"frame-{at}.gray"
        run_ffmpeg(["-v", "error", "-ss", str(at), "-i", str(output), "-frames:v", "1", "-threads", "1",
                    "-pix_fmt", "gray", "-f", "rawvideo", str(frame)], timeout=15)
        return np.count_nonzero(np.fromfile(frame, dtype=np.uint8) > 128)

    assert bright_pixels(.24) == 0 and bright_pixels(.76) > 40
