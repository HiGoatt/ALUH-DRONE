"""mission_preview.py — server-free mission rehearsal (no scoring).
Takeoff 0.8 -> hover -> cam down -> scan S marker -> fly ~2 m to A ->
hover -> object scan (10 s) -> cam 60 scan -> land. Live window throughout.
"""
import sys, os, time, json, threading
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.join(HERE, "pylibs"))
import cv2
from pyhulax import CameraPitchMode
from flight_adapter import HulaAdapter
from vision_detector import get_detector, detect_markers

LOG = []
ST = {"quit": False, "stop": False}
HEIGHT, CAM1, CAM2 = 0.8, 90.0, 60.0
DIST_A, SPEED = 2.0, 0.35
MARKER_S = 0  # practice; official reads from config

def log(m):
    t = time.strftime("%H:%M:%S"); print(f"[{t}] {m}", flush=True)
    LOG.append({"t": t, "msg": str(m)})

def motion(d, fwd):
    while not ST["stop"]:
        try: d.drone.send_manual_control(forward=fwd)
        except Exception: pass
        time.sleep(0.05)

def scan_for(d, latest, det, mid, timeout, stable=3, last_n=[0]):
    start, hits = time.time(), 0
    while time.time() - start < timeout and not ST["quit"]:
        if latest["frame"] is None or latest["n"] == last_n[0]:
            time.sleep(0.02); continue
        last_n[0] = latest["n"]
        marks = detect_markers(latest["frame"], det)
        m = next((x for x in marks if x["id"] == mid), None)
        if m:
            hits += 1
            if hits >= stable: return m
        else: hits = 0
    return None

def display(latest, det, status):
    last_n = -1
    while not ST["quit"]:
        if latest["frame"] is None or latest["n"] == last_n:
            time.sleep(0.02); continue
        last_n = latest["n"]
        vis = latest["frame"].copy()
        try:
            for m in detect_markers(latest["frame"], det):
                pts = m["corners"].astype(int)
                cv2.polylines(vis, [pts], True, (0,255,0), 3)
                cv2.putText(vis, f"id {m['id']}", (pts[0][0], max(20, pts[0][1]-10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,255,0), 2)
        except Exception: pass
        cv2.putText(vis, status[0] + "  q=quit", (10, 35),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0,200,255), 2)
        cv2.imshow("Mission Preview - LIVE", vis)
        if cv2.waitKey(30) & 0xFF in (ord("q"), 27):
            ST["quit"] = True; ST["stop"] = True; break
    cv2.destroyAllWindows()

d = HulaAdapter(); d.connect()
b = d.battery_percent(); log(f"connected, battery={b}%")
if b < 30: log("ABORT battery"); d.close(); sys.exit(1)
det = get_detector()
latest = {"frame": None, "n": 0}
def on_frame(f):
    try: latest["frame"] = f.image.copy(); latest["n"] += 1
    except AttributeError: latest["frame"] = f; latest["n"] += 1
stream = d.drone.start_video_stream(display=False)
stream.add_callback(on_frame); time.sleep(2)
status = ["INIT"]
threading.Thread(target=display, args=(latest, det, status), daemon=True).start()

try:
    log(f"takeoff {HEIGHT} m")
    d.takeoff_to_approved_height(HEIGHT); time.sleep(3)
    log(f"airborne pos={d.position()}")
    try: d.drone.set_camera_angle(CameraPitchMode.DOWN_ABSOLUTE, CAM1)
    except Exception as e: log(f"cam cmd: {e}")
    time.sleep(1.5)

    status[0] = "SCAN S"
    m = scan_for(d, latest, det, MARKER_S, 12.0)
    log(f"S marker: {'FOUND area=%.0f' % m['area'] if m else 'not seen'} — continuing (no server)")

    status[0] = "FLY TO A"
    ST["stop"] = False
    th = threading.Thread(target=motion, args=(d, 0.08), daemon=True); th.start()
    t_fly = DIST_A / SPEED
    time.sleep(t_fly)
    ST["stop"] = True; th.join(timeout=0.5)
    try: d.drone.send_manual_control()
    except Exception: pass
    log(f"arrived A (timed {t_fly:.1f}s), pos={d.position()}")
    time.sleep(2)

    status[0] = "OBJECT SCAN (10 s)"
    t0 = time.time(); nfr = 0
    while time.time() - t0 < 10 and not ST["quit"]:
        if latest["n"] != nfr:
            nfr = latest["n"]
            marks = detect_markers(latest["frame"], det) if latest["frame"] is not None else []
            if marks: log(f"object-scan sees ids {[x['id'] for x in marks]}")
        time.sleep(0.05)
    log("object scan done (no object expected)")

    status[0] = "CAM 60 SCAN"
    try: d.drone.set_camera_angle(CameraPitchMode.DOWN_ABSOLUTE, CAM2)
    except Exception as e: log(f"cam cmd: {e}")
    time.sleep(1.5)
    m = scan_for(d, latest, det, MARKER_S, 8.0)
    log(f"60-deg scan: S {'seen' if m else 'not seen'}")

    log("landing")
    d.land_safely(); time.sleep(2)
    log(f"landed pos={d.position()} battery={d.battery_percent()}%")
finally:
    ST["quit"] = True
    try: stream.stop()
    except Exception: pass
    d.close()

with open(os.path.join(HERE, "logs", "mission_preview.json"), "w") as f:
    json.dump({"log": LOG}, f, indent=2)
print("PREVIEW DONE")
