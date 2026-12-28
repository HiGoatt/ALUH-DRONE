"""HULA mission client — protocol v4.0 + REAL flight/vision integration.

Combines:
  * student_practice_client.py protocol helpers (claim/config/events/route)
  * flight_adapter.HulaAdapter     (pyhulax drone control)
  * vision_detector.StationScanner (ArUco station confirmation)

Modes
-----
  (default)   protocol-only rehearsal, no hardware (same guarantees as the
              kit's student_practice_client.py — NEVER flight evidence)
  --dry       full mission flow with simulated drone + vision (integration test)
  --real      REAL drone: physical supervisor MUST be present. Flies the
              mission, confirms stations with actual camera frames.

Usage:
  python hula_server.py init
  python hula_server.py serve
  python hula_mission_client.py --group G012 --token DEMO-G012            # rehearsal
  python hula_mission_client.py --group G012 --token DEMO-G012 --dry     # integration test
  python hula_mission_client.py --group G012 --token <TOK> --real --height 0.8
"""

import argparse
import json
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# Make the kit's bundled pylibs importable (pyhulax, cv2, pymavlink, pyserial)
PYLIBS = HERE / "pylibs"
if PYLIBS.is_dir() and str(PYLIBS) not in sys.path:
    sys.path.insert(1, str(PYLIBS))

from student_practice_client import request, send, route_cpp  # noqa: E402

MIN_BATTERY_PCT = 30


# ----------------------------------------------------------------------
# Dry hardware (integration testing only — NEVER flight evidence)
# ----------------------------------------------------------------------
class DryDrone:
    """Mimics HulaAdapter's surface; logs moves instead of flying."""

    def __init__(self, waypoints):
        self.waypoints = waypoints
        self.batt = 90
        self.pos_cm = [0.0, 0.0, 80.0]
        self.landed = False

    def connect(self, *a, **k):
        print("[dry] drone connected (simulated)")

    def battery_percent(self):
        return self.batt

    def takeoff_to_approved_height(self, height_m):
        self.pos_cm[2] = round(height_m * 100)
        print(f"[dry] takeoff {height_m} m")

    def navigate_waypoints(self, nodes, map_data, origin=None):
        origin = origin or nodes[0]
        o = map_data["waypoints"][origin]
        end = map_data["waypoints"][nodes[-1]]
        self.pos_cm = [(end["x_m"] - o["x_m"]) * 100,
                       (end["y_m"] - o["y_m"]) * 100,
                       self.pos_cm[2]]
        print(f"[dry] fly {nodes} -> pos_cm={self.pos_cm[:2]}")
        return {"ok": True, "flown": list(nodes), "failed_at": None, "error": None}

    def land_safely(self):
        self.landed = True
        print("[dry] landed")

    def close(self):
        pass


class DryScanner:
    def __init__(self, station_markers):
        self.station_markers = station_markers

    def confirm_station(self, station, on_frame=None):
        print(f"[dry] station {station} confirmed (simulated)")
        return {"station": station, "confirmed": True, "marker_id": self.station_markers[station]}


# ----------------------------------------------------------------------
# Mission
# ----------------------------------------------------------------------
def run_mission(group, token, real, dry, height_m, model_path=None, refs_path=None):
    hardware = real or dry
    drone = scanner = None

    # ---- claim + config --------------------------------------------------
    claimed = request("POST", "/api/v1/attempts/claim", token,
                      {"group_id": group, "mode": "PRACTICE"})
    aid = claimed["attempt_id"]
    print("CLAIMED", json.dumps(claimed))
    cfg = request("GET", claimed["configuration_url"], token)
    markers = cfg["station_markers"]

    # ---- hardware bring-up ------------------------------------------------
    if hardware:
        if real:
            from flight_adapter import HulaAdapter
            from vision_detector import StationScanner
            drone = HulaAdapter()
            drone.connect()
            scanner = StationScanner(drone, markers)
        else:
            drone = DryDrone(cfg["waypoints"])
            drone.connect()
            scanner = DryScanner(markers)

        batt = drone.battery_percent()
        print(f"Battery: {batt}%")
        if batt < MIN_BATTERY_PCT:
            raise RuntimeError(f"Battery {batt}% below {MIN_BATTERY_PCT}% — aborting before takeoff")
        drone.takeoff_to_approved_height(height_m)

    try:
        # ---- Phase 1: confirm S, request scan -----------------------------
        if hardware:
            info = scanner.confirm_station("S")
            print("S confirmed:", {k: info.get(k) for k in ("station", "marker_id", "offset_px")})
        start = send(group, aid, token, "START_SCAN", marker_id=markers["S"])
        assert start["next_action"] == "GO_TO_A", start

        # ---- Phase 2: fly to A -------------------------------------------
        if hardware:
            res = drone.navigate_waypoints(["S", "A"], cfg, origin="S")
            if not res["ok"]:
                raise RuntimeError(f"Flight to A failed: {res['error']}")

        # ---- Phase 3: prediction ------------------------------------------
        # REAL mode: classify the object from an actual camera frame
        # (object_recognizer — trained model with rule-based fallback).
        # DRY/rehearsal modes: server ground truth (practice convenience).
        if real:
            from object_recognizer import ObjectRecognizer
            rec = ObjectRecognizer(model_path, refs_path)
            frame = drone.capture_frame("detection_frame.jpg")
            rec_result = rec.predict(frame)
            print("Recognition:", json.dumps(rec_result))
            predicted_material = rec_result["material"]
            predicted_object_id = rec_result.get("object_id")
            confidence = rec_result["confidence"]
        else:
            truth = request("GET", f"/api/v1/practice/attempts/{aid}/scenario", token)
            print("Scenario:", json.dumps(truth))
            predicted_material = truth["material"]
            predicted_object_id = truth["object_id"]
            confidence = 0.91
        pred = send(group, aid, token, "OBJECT_PREDICTION",
                    predicted_material=predicted_material,
                    predicted_object_id=predicted_object_id,
                    confidence=confidence)
        assert pred["next_action"] == "PLAN_ROUTE", pred
        constraints = pred["route_constraints"]
        dest = constraints["bin_mapping"][truth["material"]]
        print(f"Destination bin: {dest}")

        # ---- Phase 4: plan route, ask permission --------------------------
        route = route_cpp(cfg["edges"], dest, constraints["closed_edge_ids"])
        print("Route:", route)
        perm = send(group, aid, token, "ROUTE_PLAN", route_nodes=route)
        assert perm["next_action"] == "GO_TO_BIN", perm

        # ---- Phase 5: fly A -> dest, confirm bin marker -------------------
        if hardware:
            i_dest = route.index(dest)
            res = drone.navigate_waypoints(route[1:i_dest + 1], cfg, origin="S")
            if not res["ok"]:
                raise RuntimeError(f"Flight to bin failed: {res['error']}")
            info = scanner.confirm_station(dest)
            print(f"{dest} confirmed:", {k: info.get(k) for k in ("station", "marker_id")})
        arrival = send(group, aid, token, "BIN_SCAN", marker_id=markers[dest])
        assert arrival["next_action"] == "RETURN_TO_S", arrival

        # ---- Phase 6: fly dest -> S, confirm S, finish --------------------
        if hardware:
            ret = route[route.index(dest) + 1:]          # ends at "S"
            res = drone.navigate_waypoints(ret, cfg, origin="S")
            if not res["ok"]:
                raise RuntimeError(f"Return flight failed: {res['error']}")
            scanner.confirm_station("S")
        finish = send(group, aid, token, "FINISH_SCAN", marker_id=markers["S"])
        assert finish["next_action"] == "LAND_NOW", finish

    finally:
        if drone is not None:
            drone.land_safely()
            drone.close()

    print("LAND_NOW issued. Supervisor verifies physical landing (admin endpoint).")
    print("SUMMARY", json.dumps(request("GET", f"/api/v1/attempts/{aid}/summary", token), indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--group", default="G012")
    ap.add_argument("--token", default="DEMO-G012")
    ap.add_argument("--real", action="store_true",
                    help="fly the REAL drone (supervisor required)")
    ap.add_argument("--dry", action="store_true",
                    help="simulated drone/vision integration test")
    ap.add_argument("--height", type=float, default=0.8,
                    help="takeoff height in metres (clamped 0.6-1.0 by adapter)")
    ap.add_argument("--model", default=None,
                    help="path to trained material model (.joblib); default = rule-based fallback")
    ap.add_argument("--refs", default=None,
                    help="path to calibrated per-object template bank (.joblib)")
    args = ap.parse_args()

    if args.real and args.dry:
        raise SystemExit("Pick either --real or --dry, not both")
    if args.real:
        print("*** REAL FLIGHT MODE — physical supervisor MUST be present ***")
        resp = input("Type FLY to continue: ").strip()
        if resp != "FLY":
            raise SystemExit("Aborted by operator")

    run_mission(args.group, args.token, real=args.real, dry=args.dry,
                height_m=args.height, model_path=args.model, refs_path=args.refs)


if __name__ == "__main__":
    main()
