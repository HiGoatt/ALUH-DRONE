"""Live marker check WITH on-screen video window.
Opens a window on the laptop showing the drone camera feed; detected ArUco
markers get green boxes + ID labels. q/ESC in the window = quit. 5-min cap."""
import sys, os, time
sys.path.insert(0, os.path.join(os.getcwd(), "pylibs"))
import cv2
from flight_adapter import HulaAdapter

dic = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
det = cv2.aruco.ArucoDetector(dic, cv2.aruco.DetectorParameters())

d = HulaAdapter()
d.connect()
print("battery:", d.battery_percent(), "%  (new battery?)", flush=True)

latest = None
def cb(f):
    global latest
    try:
        latest = f.image.copy()
    except AttributeError:
        latest = f

stream = d.drone.start_video_stream(display=False)
stream.add_callback(cb)

t0 = time.time(); last_save = 0.0; seen = {}
print("WINDOW OPEN - show markers to the drone camera. q/ESC to quit.", flush=True)
try:
    while time.time() - t0 < 300:
        time.sleep(0.02)
        if latest is None:
            continue
        gray = cv2.cvtColor(latest, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = det.detectMarkers(gray)
        vis = latest.copy()
        if ids is not None:
            for c, i in zip(corners, ids.reshape(-1)):
                mid = int(i)
                pts = c.reshape(-1, 2).astype(int)
                cv2.polylines(vis, [pts], True, (0, 255, 0), 3)
                cv2.putText(vis, f"id {mid}", (pts[0][0], pts[0][1] - 10),
                            cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
                if mid not in seen or time.time() - seen[mid] > 3.0:
                    print(f"{time.strftime('%H:%M:%S')} DETECTED id={mid}", flush=True)
                seen[mid] = time.time()
        cv2.putText(vis, f"markers seen: {sorted(seen) or '-'}   q=quit",
                    (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 200, 255), 2)
        cv2.imshow("Drone Camera - Marker Check", vis)
        if time.time() - last_save > 1.0:
            cv2.imwrite("logs/live_check.jpg", latest)
            last_save = time.time()
        if cv2.waitKey(1) & 0xFF in (ord('q'), 27):
            print("quit by user", flush=True)
            break
finally:
    cv2.destroyAllWindows()
    stream.stop()
    d.close()
    print("stream stopped. markers seen:", sorted(seen) or "NONE", flush=True)
