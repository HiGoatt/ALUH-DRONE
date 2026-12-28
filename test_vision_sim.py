"""Dry-run test for vision_detector.py using synthetic ArUco frames."""
import sys
import cv2
import numpy as np
from vision_detector import (
    StationScanner, StableMarker, detect_markers, read_marker_ids,
    id_to_station, get_detector, DEFAULT_DICT,
)

STATIONS = {"S": 0, "B1": 10, "B2": 11, "B3": 12}
dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)

def make_frame(marker_ids, marker_px=180):
    """Render a fake 'camera' frame with the given markers scattered on it."""
    frame = np.full((480, 640, 3), 40, np.uint8)
    # some texture/noise so it isn't trivially blank
    rng = np.random.default_rng(0)
    noise = rng.integers(0, 60, (480, 640, 3), dtype=np.uint8)
    frame = cv2.addWeighted(frame, 0.8, noise, 0.2, 0)
    positions = [(80, 60), (380, 60), (80, 280), (380, 280)]
    for mid, (x, y) in zip(marker_ids, positions):
        m = cv2.aruco.generateImageMarker(dic, mid, marker_px)
        frame[y:y+marker_px, x:x+marker_px] = cv2.cvtColor(m, cv2.COLOR_GRAY2BGR)
    return frame

# ---- 1. raw detection ------------------------------------------------------
frame = make_frame([0, 10, 11])
ids = read_marker_ids(frame)
assert sorted(ids) == [0, 10, 11], ids
marks = detect_markers(frame)
assert all(m["area"] > 10000 for m in marks)
print("1. raw detection OK:", sorted(ids))

# ---- 2. id -> station mapping ---------------------------------------------
assert id_to_station(10, STATIONS) == "B1"
assert id_to_station(99, STATIONS) is None
print("2. station mapping OK")

# ---- 3. StableMarker rule (3 consecutive frames, reset on miss) -----------
sm = StableMarker(3)
f_hit, f_miss = make_frame([0]), np.zeros((480, 640, 3), np.uint8)
seq = [f_hit, f_hit, f_miss, f_hit, f_hit, f_hit]
results = [sm.update(f, 0) for f in seq]
assert results == [False, False, False, False, False, True], results
print("3. StableMarker rule OK:", results)

# ---- 4. StationScanner over a fake adapter ---------------------------------
class FakeAdapter:
    def __init__(self, script):
        self.script = list(script)   # frames to hand out, one per call
        self.calls = 0
    def capture_frame(self):
        self.calls += 1
        return self.script.pop(0) if self.script else None

# confirms S (id 0) after 2 misses then 3 hits
frames = [make_frame([10]), np.zeros((480,640,3),np.uint8),
          make_frame([0]), make_frame([0]), make_frame([0])]
scanner = StationScanner(FakeAdapter(frames), STATIONS, required_frames=3, scan_timeout_s=5)
info = scanner.confirm_station("S")
assert info["confirmed"] and info["marker_id"] == 0 and info["elapsed_s"] < 5
assert "center_px" in info and "offset_px" in info
print("4. confirm_station OK:", {k: info[k] for k in ("station","marker_id","offset_px","area_px2")})

# ---- 5. timeout path --------------------------------------------------------
blank = np.zeros((480,640,3), np.uint8)
scanner2 = StationScanner(FakeAdapter([blank]*10), STATIONS, required_frames=3, scan_timeout_s=1)
try:
    scanner2.confirm_station("B2")
    raise SystemExit("FAIL: expected TimeoutError")
except TimeoutError as e:
    print("5. timeout OK:", str(e)[:60], "...")

# ---- 6. confirm_all happy + partial ----------------------------------------
frames_ok = []
for st in ("S", "B1", "B2"):
    frames_ok += [make_frame([STATIONS[st]])] * 3
res = StationScanner(FakeAdapter(frames_ok), STATIONS).confirm_all(["S", "B1", "B2"])
assert res["ok"] and res["confirmed"] == ["S", "B1", "B2"], res
print("6a. confirm_all OK:", res["confirmed"])

frames_partial = [make_frame([0])]*3 + [blank]*3
res2 = StationScanner(FakeAdapter(frames_partial), STATIONS, scan_timeout_s=1).confirm_all(["S", "B1"])
assert not res2["ok"] and res2["confirmed"] == ["S"], res2
print("6b. partial confirm_all OK:", res2["confirmed"])

# ---- 7. unknown station guard ----------------------------------------------
try:
    StationScanner(FakeAdapter([]), STATIONS).confirm_station("XX")
    raise SystemExit("FAIL: expected KeyError")
except KeyError:
    print("7. unknown-station guard OK")

print()
print("ALL VISION DRY-RUN TESTS PASSED")
