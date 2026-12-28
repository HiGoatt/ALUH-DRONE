"""mission_full.py — FULL mission: protocol v4.0 + proven vision-search flight.

Flow (per brief v6.0 + user spec 23 Dec):
  1. claim attempt, GET config (marker IDs from config, never hard-coded)
  2. connect, battery check, persistent video stream + live window
  3. takeoff at S -> hover -> camera down -> scan S marker (3 stable frames)
     -> POST START_SCAN -> wait for GO_TO_A           [timer starts server-side]
  4. fly ~2 m forward to A (timed stick; position telemetry untrusted)
  5. hover, camera down, scan table for object until confidence >= 0.80
     -> POST OBJECT_PREDICTION (server releases bin_mapping + closed edges)
  6. route_planner (C++) computes shortest S->A->BIN->S with closures removed
     -> POST ROUTE_PLAN -> wait for GO_TO_BIN
  7. fly toward bin (timed legs) while scanning for the BIN marker
     -> stable detection -> hover -> POST BIN_SCAN -> wait for RETURN_TO_S
  8. fly back toward S while scanning -> POST FINISH_SCAN -> LAND_NOW -> land

Usage:
  python hula_server.py serve                      (terminal 1)
  python mission_full.py --group G018 --token <TOK> [--height 0.8]
                          [--cam-down 90] [--dist-a 2.0] [--speed 0.35]
                          [--model model.joblib]   (omit -> operator enters material)

Practice-mode note: without --model the operator types the material when prompted
(allowed for PRACTICE; the graded run needs the trained classifier, brief s10).
"""
import argparse, json, os, sys, time, threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "pylibs"))
import cv2
from pyhulax import CameraPitchMode
from flight_adapter import HulaAdapter
from vision_detector import get_detector, detect_markers
from student_practice_client import request, send, route_cpp

LOG = []
ST = {"stop": False, "quit": False}
MIN_BATT = 30

def log(msg):
    t = time.strftime("%H:%M:%S")
    print(f"[{t}] {msg}", flush=True)
    LOG.append({"t": t, "msg": str(msg)})

# ---------- flight helpers (reuse the proven 23 Dec primitives) ----------
def motion(d, forward):
    while not ST["stop"]:
        try: d.drone.send_manual_control(forward=forward)
        except Exception: pass
        time.sleep(0.05)

def stop_motion(d, th):
    ST["stop"] = True
    if th: th.join(timeout=0.5)
    try: d.drone.send_manual_control()
    except Exception: pass
    time.sleep(0.8)

def fly(d, th_holder, seconds, forward):
    """Timed forward flight (telemetry untrusted without QR localization)."""
    ST["stop"] = False
    th = threading.Thread(target=motion, args=(d, forward), daemon=True)
    th_holder.append(th)
    th.start()
    time.sleep(seconds)

def scan_for(d, latest, det, mid, last_n, timeout, stable_need=3):
    """Poll stream for marker id; return marker info after `stable_need`
    consecutive agreeing frames, else None."""
    start, hits, n = time.time(), 0, last_n
    while time.time() - start < timeout and not ST["quit"]:
        if latest["frame"] is None or latest["n"] == n:
            time.sleep(0.02); continue
        n = latest["n"]
        marks = detect_markers(latest["frame"], det)
        m = next((x for x in marks if x["id"] == mid), None)
        if m:
            hits += 1
            if hits >= stable_need:
                cv2.imwrite(os.path.join(HERE, "logs", f"mission_id{mid}_{int(time.time())}.jpg"),
                            latest["frame"])
                return m, n
        else:
            hits = 0
    return None, n

def display_thread(latest, det, status_fn):
    last_n = -1
    while not ST["quit"]:
        if latest["frame"] is None or latest["n"] == last_n:
            time.sleep(0.02); continue
        last_n = latest["n"]
        vis = latest["frame"].copy()
        try:
            for m in detect_markers(latest["frame"], det):
                pts = m["corners"].astype(int)
                cv2.polylines(vis, [pts], True, (0, 255, 0), 3)
                cv2.putText(vis, f"id {m['id']}", (pts[0][0], max(20, pts[0][1]-10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)
        except Exception: pass
        cv2.putText(vis, status_fn() + "  q=quit", (10, 35),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 255), 2)
        cv2.imshow("HULA Mission - LIVE", vis)
        if cv2.waitKey(30) & 0xFF in (ord("q"), 27):
            log("user quit from window"); ST["quit"] = True; ST["stop"] = True; break
    cv2.destroyAllWindows()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--height", type=float, default=0.8)
    ap.add_argument("--cam-down", type=float, default=90.0, help="camera pitch, deg below horizon")
    ap.add_argument("--dist-a", type=float, default=2.0, help="S->A distance m (brief: ~1.85-2)")
    ap.add_argument("--speed", type=float, default=0.35, help="calibrated ground speed m/s for timed legs")
    ap.add_argument("--scan-timeout", type=float, default=20.0)
    ap.add_argument("--cam-marker", type=float, default=60.0,
                    help="camera pitch for bin/S marker scans (hover 0.8 m, marker ~0.2 m)")
    ap.add_argument("--conf", type=float, default=0.80, help="min prediction confidence")
    ap.add_argument("--model", default=None, help="trained material model (.joblib); omit=operator input")
    a = ap.parse_args()

    # ---------- protocol: claim + config ----------
    claimed = request("POST", "/api/v1/attempts/claim", a.token,
                      {"group_id": a.group, "mode": "PRACTICE"})
    aid = claimed["attempt_id"]
    cfg = request("GET", claimed["configuration_url"], a.token)
    markers = cfg["station_markers"]          # NEVER hard-coded
    edges = cfg["edges"]
    log(f"attempt {aid}, markers={markers}")

    # ---------- hardware ----------
    d = HulaAdapter(); d.connect()
    batt = d.battery_percent()
    log(f"connected, battery={batt}%")
    if batt < MIN_BATT:
        log("ABORT: battery"); d.close(); sys.exit(1)
    det = get_detector()

    latest = {"frame": None, "n": 0}
    def on_frame(f):
        try: latest["frame"] = f.image.copy(); latest["n"] += 1
        except AttributeError: latest["frame"] = f; latest["n"] += 1
    stream = d.drone.start_video_stream(display=False)
    stream.add_callback(on_frame)
    time.sleep(2)
    status = {"s": "INIT"}
    threading.Thread(target=display_thread, args=(latest, det, lambda: status["s"]),
                     daemon=True).start()

    try:
        # ---------- takeoff + S scan ----------
        log(f"takeoff {a.height} m at S")
        d.takeoff_to_approved_height(a.height)
        time.sleep(3)
        log(f"airborne pos={d.position()}")
        try: d.drone.set_camera_angle(CameraPitchMode.DOWN_ABSOLUTE, int(a.cam_down))
        except Exception as e: log(f"camera cmd failed: {e}")
        time.sleep(1.5)

        status["s"] = "SCANNING S"
        m, n = scan_for(d, latest, det, markers["S"], -1, a.scan_timeout)
        if not m:
            log("S marker not seen — aborting (no START_SCAN sent)"); return
        log(f"S confirmed, area={m['area']:.0f} -> START_SCAN")
        r = send(a.group, aid, a.token, "START_SCAN", marker_id=markers["S"])
        assert r["next_action"] == "GO_TO_A", r
        log("GO_TO_A received — timer started server-side")

        # ---------- fly to A ----------
        status["s"] = "FLYING TO A"
        ths = []
        fly(d, ths, a.dist_a / a.speed, 0.08)
        stop_motion(d, None)
        log(f"arrived near A (timed {a.dist_a} m @ {a.speed} m/s), pos={d.position()}")
        time.sleep(2)

        # ---------- object scan + prediction ----------
        status["s"] = f"SCANNING OBJECT (conf>={a.conf})"
        pred = predict_material(d, latest, det, a)
        if not pred:
            log("no confident prediction — hovering, operator must resolve"); return
        r = send(a.group, aid, a.token, "OBJECT_PREDICTION",
                 predicted_material=pred["material"],
                 predicted_object_id=pred.get("object_id"),
                 confidence=pred["confidence"])
        assert r["next_action"] == "PLAN_ROUTE", r
        con = r["route_constraints"]
        dest = con["bin_mapping"][pred["material"]]
        log(f"prediction sent; destination={dest}, closures={con['closed_edge_ids']}")

        # object task done -> re-tilt for marker scanning (hover 0.8 m, marker ~0.2 m)
        log(f"camera down to {a.cam_marker} deg for marker scans")
        try: d.drone.set_camera_angle(CameraPitchMode.DOWN_ABSOLUTE, int(a.cam_marker))
        except Exception as e: log(f"camera re-tilt failed: {e}")
        time.sleep(1.5)

        # ---------- C++ route plan ----------
        route = route_cpp(edges, dest, con["closed_edge_ids"])
        nodes = route["route_nodes"] if isinstance(route, dict) else route
        log(f"route: {nodes}")
        r = send(a.group, aid, a.token, "ROUTE_PLAN", route_nodes=nodes)
        assert r["next_action"] == "GO_TO_BIN", r
        log("GO_TO_BIN received")

        # ---------- fly to bin, vision-confirm ----------
        ia = nodes.index("A"); ib = nodes.index(dest)
        # timed approximation: A->dest along planned path, split per hop
        hop_pts = nodes[ia:ib + 1]
        seg_len = 1.85  # fallback; refine with edges lookup
        emap = {(min(e["from"], e["to"]), max(e["from"], e["to"])): e["distance_m"] for e in edges}
        segs = []
        for x, y in zip(hop_pts, hop_pts[1:]):
            segs.append(emap.get((min(x, y), max(x, y)), seg_len))
        total_leg = sum(segs)
        log(f"flying A->{dest}: {total_leg:.2f} m via {hop_pts}")

        status["s"] = f"FLYING TO {dest}"
        t0 = time.time()
        fly(d, ths, total_leg / a.speed, 0.08)
        found = None
        # scan while drifting forward, then extended search
        found, _ = scan_for(d, latest, det, markers[dest], -1, a.scan_timeout)
        if not found:
            log(f"{dest} not seen — slow yaw search")
            try: d.drone.rotate(90)
            except Exception: pass
            found, _ = scan_for(d, latest, det, markers[dest], -1, a.scan_timeout)
        stop_motion(d, None)
        if not found:
            log(f"{dest} never confirmed — landing without BIN_SCAN"); return
        log(f"{dest} marker confirmed! area={found['area']:.0f} -> BIN_SCAN")
        r = send(a.group, aid, a.token, "BIN_SCAN", marker_id=markers[dest])
        if r.get("next_action") != "RETURN_TO_S":
            log(f"BIN_SCAN rejected: {r} — FAILED, landing safely"); return
        log("RETURN_TO_S received")

        # ---------- return to S ----------
        status["s"] = "RETURNING TO S"
        ib2 = nodes.index(dest)
        ret_pts = nodes[ib2:]
        segs2 = []
        for x, y in zip(ret_pts, ret_pts[1:]):
            segs2.append(emap.get((min(x, y), max(x, y)), seg_len))
        total_ret = sum(segs2)
        fly(d, ths, total_ret / a.speed, 0.08)
        status["s"] = "SCANNING S (FINISH)"
        m, _ = scan_for(d, latest, det, markers["S"], -1, a.scan_timeout)
        stop_motion(d, None)
        if not m:
            log("S not re-found — landing anyway (FINISH_SCAN not sent)"); return
        log("S re-confirmed -> FINISH_SCAN")
        r = send(a.group, aid, a.token, "FINISH_SCAN", marker_id=markers["S"])
        assert r["next_action"] == "LAND_NOW", r
        log("LAND_NOW — landing")
        d.land_safely()
        log(f"landed pos={d.position()} battery={d.battery_percent()}%")
        summ = request("GET", f"/api/v1/attempts/{aid}/summary", a.token)
        log("SUMMARY " + json.dumps(summ))
    finally:
        ST["quit"] = True
        try: d.land_safely()
        except Exception: pass
        try: stream.stop()
        except Exception: pass
        d.close()

def predict_material(d, latest, det, a):
    """Model-based when available; operator prompt otherwise (practice only).
    Confidence policy: >= a.conf, 3 agreeing frames."""
    if a.model:
        import joblib
        clf = joblib.load(a.model)
        start, hits, last_best = time.time(), 0, None
        n = -1
        while time.time() - start < a.scan_timeout * 2:
            if latest["frame"] is None or latest["n"] == n:
                time.sleep(0.02); continue
            n = latest["n"]
            res = clf.predict_center(latest["frame"]) if hasattr(clf, "predict_center") else None
            if res and res["confidence"] >= a.conf:
                hits += 1
                if hits >= 3:
                    log(f"model confident: {res}")
                    return res
            else:
                hits = 0
        return None
    print("\n[practice] No model file — ENTER material seen on the table "
          "(PLASTIC/METAL/PAPER), or 'skip':")
    mat = input("> ").strip().upper()
    if mat not in ("PLASTIC", "METAL", "PAPER"):
        return None
    return {"material": mat, "object_id": None, "confidence": 0.85}

if __name__ == "__main__":
    main()
