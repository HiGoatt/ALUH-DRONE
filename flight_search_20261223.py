"""Flight 2026-12-23: visual search for S marker (id 0) WITH live video window.
Takeoff 0.6m -> persistent video stream (laptop window) -> camera down 90 ->
fly forward slowly -> detect S at ~10fps -> stop -> hover 1s -> rotate 360 -> land.
Window stays open the whole flight. q/ESC in window = quit (drone lands).
"""
import sys, os, time, json, threading
sys.path.insert(0, os.path.join(os.getcwd(), "pylibs"))
import cv2
from flight_adapter import HulaAdapter
from pyhulax import CameraPitchMode
from vision_detector import get_detector, detect_markers

LOG = []
STATE = {"stop_motion": False, "found": False, "marker": None, "quit": False}
CAM_DOWN_DEG = 90
FORWARD_INPUT = 0.08
MAX_SEARCH_S = 15.0

def log(msg):
    t = time.strftime("%H:%M:%S")
    print(f"[{t}] {msg}", flush=True)
    LOG.append({"t": t, "msg": str(msg)})

def motion_thread(d):
    while not STATE["stop_motion"]:
        try:
            d.drone.send_manual_control(forward=FORWARD_INPUT)
        except Exception:
            pass
        time.sleep(0.05)

def display_thread(latest, det):
    """Show the live feed with detection boxes; watch for q/ESC quit."""
    last_n = -1
    while not STATE["quit"]:
        if latest["frame"] is None or latest["n"] == last_n:
            time.sleep(0.02)
            continue
        last_n = latest["n"]
        vis = latest["frame"].copy()
        try:
            marks = detect_markers(latest["frame"], det)
            for m in marks:
                pts = m["corners"].astype(int)
                col = (0, 255, 0) if m["id"] == 0 else (0, 200, 255)
                cv2.polylines(vis, [pts], True, col, 3)
                cv2.putText(vis, f"id {m['id']}", (pts[0][0], max(20, pts[0][1]-10)),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.0, col, 2)
        except Exception:
            pass
        status = "FOUND S!" if STATE["found"] else ("SEARCHING..." if not STATE["stop_motion"] else "STOPPED")
        cv2.putText(vis, status + "   q=quit", (10, 35),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 255), 2)
        cv2.imshow("Drone Search - LIVE", vis)
        if cv2.waitKey(30) & 0xFF in (ord("q"), 27):
            log("user quit from window")
            STATE["quit"] = True
            STATE["stop_motion"] = True
            break
    cv2.destroyAllWindows()

d = HulaAdapter()
d.connect()
b = d.battery_percent()
log(f"connected, battery={b}%")
if b < 30:
    log("ABORT: battery below 30%"); d.close(); sys.exit(1)

det = get_detector()

# start persistent stream BEFORE takeoff so the window shows from the start
latest = {"frame": None, "n": 0}
def on_frame(f):
    try:
        latest["frame"] = f.image.copy(); latest["n"] += 1
    except AttributeError:
        latest["frame"] = f; latest["n"] += 1
stream = d.drone.start_video_stream(display=False)
stream.add_callback(on_frame)
log("video stream started, warming up...")
time.sleep(2)

disp = threading.Thread(target=display_thread, args=(latest, det), daemon=True)
disp.start()

log("takeoff to 0.6 m")
d.takeoff_to_approved_height(0.6)
log(f"airborne, pos={d.position()}")
time.sleep(3)
log(f"hover done, pos={d.position()}")

log(f"camera down to {CAM_DOWN_DEG} deg")
try:
    d.drone.set_camera_angle(CameraPitchMode.DOWN_ABSOLUTE, CAM_DOWN_DEG)
except Exception as e:
    log(f"camera angle command failed: {e} (continuing)")
time.sleep(1.5)

start = time.time()
frames = 0
th = threading.Thread(target=motion_thread, args=(d,), daemon=True)
th.start()
log("searching: flying forward, watching for S (id 0)...")

last_n = -1
while time.time() - start < MAX_SEARCH_S and not STATE["quit"]:
    if latest["frame"] is None or latest["n"] == last_n:
        time.sleep(0.02)
        continue
    last_n = latest["n"]
    frame = latest["frame"]
    frames += 1
    marks = detect_markers(frame, det)
    ids = [m["id"] for m in marks]
    if 0 in ids:
        m = [x for x in marks if x["id"] == 0][0]
        log(f"S MARKER detected! t={time.time()-start:.1f}s center={m['center']} area={m['area']:.0f} -> STOPPING")
        cv2.imwrite("logs/search_frame_with_ids.jpg", frame)
        STATE["found"] = True
        STATE["marker"] = {"center": [float(m["center"][0]), float(m["center"][1])], "area": float(m["area"])}
        break

STATE["stop_motion"] = True
th.join(timeout=0.5)
try:
    d.drone.send_manual_control()
except Exception:
    pass
time.sleep(1)

if STATE["found"]:
    log("hover 1 s on target")
    time.sleep(1)
    log("rotating 360 deg...")
    try:
        r = d.drone.rotate(360)
        log(f"rotate result: {r}")
    except Exception as e:
        log(f"rotate failed: {e}")
    try:
        log(f"after turn: yaw={d.drone.get_orientation().yaw:.1f} pos={d.position()}")
    except Exception:
        pass
log(f"motion stopped. found={STATE['found']} pos={d.position()} elapsed={time.time()-start:.1f}s")

log("hover 5 s")
time.sleep(5)
log(f"landed sequence; pos={d.position()}")

log("landing")
d.land_safely()
time.sleep(2)
log(f"landed, pos={d.position()}, battery={d.battery_percent()}%")

try:
    stream.stop()
except Exception:
    pass
STATE["quit"] = True
d.close()

out = {"log": LOG, "found": STATE["found"], "marker": STATE["marker"],
       "frames_processed": frames, "search_s": round(time.time()-start, 1)}
with open("logs/flight_search_20261223.json", "w") as f:
    json.dump(out, f, indent=2)
print("RESULT:", "S FOUND" if STATE["found"] else "S NOT FOUND", "| log saved")
