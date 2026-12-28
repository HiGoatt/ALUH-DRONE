"""HULA vision side — ArUco station-marker detection on real drone frames.

Composes:
  * flight_adapter.HulaAdapter  -> real BGR frames from the drone camera
  * cv2.aruco                   -> DICT_4X4_50 marker detection (per kit config)
  * kit aruco_scan_example.py   -> the 3-consecutive-frame confirmation rule

Station marker IDs come from the practice config, e.g.:
    "station_markers": {"S": 0, "B1": 10, "B2": 11, "B3": 12}

NOTE: detection alone does NOT prove physical proximity (per kit brief).
Use it to trigger START_SCAN events, never as the sole safety signal.
"""

from __future__ import annotations

import time

import cv2
import numpy as np

DEFAULT_DICT = "DICT_4X4_50"


# ----------------------------------------------------------------------
# Detection primitives
# ----------------------------------------------------------------------
def get_detector(dict_name: str = DEFAULT_DICT):
    aruco = cv2.aruco
    dic = aruco.getPredefinedDictionary(getattr(aruco, dict_name))
    params = aruco.DetectorParameters()
    return aruco.ArucoDetector(dic, params)


def detect_markers(frame, detector=None, dict_name: str = DEFAULT_DICT):
    """Return list of dicts: {id, corners (4x2), center (x,y), area}."""
    if frame is None:
        return []
    detector = detector or get_detector(dict_name)
    corners, ids, _rejected = detector.detectMarkers(frame)
    if ids is None:
        return []
    out = []
    for c, i in zip(corners, ids.flatten().tolist()):
        pts = np.asarray(c).reshape(4, 2)
        center = pts.mean(axis=0)
        area = cv2.contourArea(pts)
        out.append({"id": int(i), "corners": pts, "center": center, "area": area})
    return out


def read_marker_ids(bgr_frame, dictionary_name: str = DEFAULT_DICT):
    """Kit-compatible helper: plain list of detected marker IDs."""
    return [m["id"] for m in detect_markers(bgr_frame, dict_name=dictionary_name)]


def id_to_station(marker_id: int, station_markers: dict) -> str | None:
    """Reverse of config {'S': 0, ...} -> {'0': 'S', ...}."""
    for name, mid in station_markers.items():
        if int(mid) == int(marker_id):
            return name
    return None


# ----------------------------------------------------------------------
# Stable confirmation (kit rule: N consecutive frames required)
# ----------------------------------------------------------------------
class StableMarker:
    """Same semantics as the kit's aruco_scan_example.StableMarker."""

    def __init__(self, required_frames: int = 3):
        self.expected = None
        self.count = 0
        self.required = required_frames

    def update(self, frame, expected_marker_id, dictionary_name: str = DEFAULT_DICT) -> bool:
        ids = read_marker_ids(frame, dictionary_name)
        if self.expected != expected_marker_id:
            self.expected, self.count = expected_marker_id, 0
        self.count = self.count + 1 if expected_marker_id in ids else 0
        return self.count >= self.required


# ----------------------------------------------------------------------
# Drone-facing scanner
# ----------------------------------------------------------------------
class StationScanner:
    """Confirm expected station markers using real frames from HulaAdapter.

    Parameters
    ----------
    adapter        : connected HulaAdapter (capture_frame() must work)
    station_markers: config dict {"S": 0, "B1": 10, ...}
    required_frames: consecutive-frame confirmation count (kit default 3)
    scan_timeout_s : per-station deadline before giving up
    """

    def __init__(self, adapter, station_markers: dict,
                 required_frames: int = 3, scan_timeout_s: float = 15.0):
        self.adapter = adapter
        self.station_markers = dict(station_markers)
        self.required_frames = required_frames
        self.scan_timeout_s = scan_timeout_s
        self.detector = get_detector()

    def grab_frame(self):
        return self.adapter.capture_frame()

    def confirm_station(self, station_name: str,
                        on_frame=None) -> dict:
        """Hover/scan until station marker confirmed. Returns info dict.

        on_frame(frame): optional callback invoked for every grabbed frame
        (e.g. to run search maneuvers or draw debug output).
        Raises TimeoutError if the station is not confirmed in time.
        """
        if station_name not in self.station_markers:
            raise KeyError(f"Unknown station {station_name!r}")
        expected_id = int(self.station_markers[station_name])

        confirmer = StableMarker(self.required_frames)
        start = time.time()
        last_ids: list[int] = []
        best = None  # largest recent detection of the expected marker

        while time.time() - start < self.scan_timeout_s:
            frame = self.grab_frame()
            if on_frame is not None:
                on_frame(frame)
            if frame is None:
                continue

            markers = detect_markers(frame, self.detector)
            last_ids = [m["id"] for m in markers]
            for m in markers:
                if m["id"] == expected_id and (best is None or m["area"] > best["area"]):
                    best = m

            if confirmer.update(frame, expected_id):
                info = {
                    "station": station_name,
                    "marker_id": expected_id,
                    "confirmed": True,
                    "elapsed_s": round(time.time() - start, 2),
                    "frames_seen": last_ids,
                }
                if best is not None:
                    h, w = frame.shape[:2]
                    cx, cy = best["center"]
                    info.update({
                        "center_px": (round(float(cx), 1), round(float(cy), 1)),
                        "offset_px": (round(float(cx - w / 2), 1), round(float(cy - h / 2), 1)),
                        "area_px2": round(float(best["area"]), 1),
                    })
                return info

        raise TimeoutError(
            f"Station {station_name} (marker {expected_id}) not confirmed "
            f"within {self.scan_timeout_s}s; last seen IDs: {last_ids}"
        )

    def confirm_all(self, station_names: list[str], on_frame=None) -> dict:
        """Confirm a list of stations in order. Partial results on timeout."""
        confirmed, results = [], {}
        for name in station_names:
            try:
                results[name] = self.confirm_station(name, on_frame=on_frame)
                confirmed.append(name)
            except TimeoutError as exc:
                results[name] = {"station": name, "confirmed": False, "error": str(exc)}
                return {"ok": False, "confirmed": confirmed, "results": results}
        return {"ok": True, "confirmed": confirmed, "results": results}
