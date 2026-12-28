# HULA Autonomous Drone Competition — Practice Kit v4.0

**This kit runs the SAME challenge generation, waypoint graph, event validation, SQLite schema, and reference-time calculations intended for the event. It is a local software simulator, NOT a tested HULA flight controller and NOT a production-secure scoring server.** Students are not given the official competition database.

## 1. What the database is

`hula_practice.sqlite` is a SQLite 3 relational database on the machine running `hula_server.py`. Students **do not send SQL**. They send JSON over HTTP to the server, which records events with its own timestamps.

Tables: `groups`, `objects`, `stations`, `nodes`, `edges`, `attempts`, `events`, `results`. IDs such as `G012`, `G012-P001` and `E08` are keys, not arbitrary text.

## 2. Install the practice server

Install Python 3.11 (the server needs only the standard library). Open Windows Command Prompt / PowerShell in this folder:

```powershell
py -3.11 hula_server.py init
py -3.11 hula_server.py serve
```

Open <http://127.0.0.1:8765/>. Do not use the university Wi-Fi for a public practice server; it is designed for `localhost` by default.

`hula_practice.sqlite` is seeded with 41 groups and all nine objects. An example token for Group 12 is `DEMO-G012`. **This is not an official competition credential.**

To change the local port, set `HULA_PORT` before launching. On an approved isolated LAN only, `HULA_HOST=0.0.0.0` would permit other computers to connect. **Never expose this demonstration server on the public internet.**

## 3. Compile the C++17 shortest-route example

Using MinGW g++ in Command Prompt / PowerShell:

```powershell
g++ -std=c++17 -O2 route_planner.cpp -o route_planner.exe
```

Or Linux/macOS:

```bash
g++ -std=c++17 -O2 route_planner.cpp -o route_planner
```

The C++ program receives an edge CSV, a destination, and closed edge IDs, computes a shortest valid route and prints JSON.

## 4. Run an entire practice mission (SIMULATION ONLY)

Leave the server terminal running. Open a second terminal:

```powershell
py -3.11 student_practice_client.py --group G012 --token DEMO-G012 --mode PRACTICE
```

It demonstrates:

1. `POST /api/v1/attempts/claim` with `group_id` and `mode=PRACTICE`. The server issues `G012-P001`; no need to guess a run number.
2. `GET /api/v1/attempts/G012-P001/config`: marker mapping and graph only; **no secret object, bin mapping or closed edges**.
3. `START_SCAN` (simulated in this script): server responds `accepted=true, next_action=GO_TO_A`. No movement before permission.
4. `OBJECT_PREDICTION`: server logs material, then returns material-to-bin mapping and 0–3 closed edge IDs. No declaration that the prediction is correct.
5. C++ shortest route; `ROUTE_PLAN`: server validates the sequence and returns `GO_TO_BIN`.
6. `BIN_SCAN`: server validates the station and replies `RETURN_TO_S` or `STOP_AND_LAND_SAFELY`.
7. `FINISH_SCAN`: server stops the official timer and replies `LAND_NOW`.
8. An independent supervisor must confirm safe landing for a real scored result.

In this example only, `GET /api/v1/practice/attempts/{attempt_id}/scenario` reveals the ground truth so the simulator can supply an artificial classification and bin confirmation. **This endpoint is forbidden for OFFICIAL attempts and is not a substitute for camera recognition.**

To start the *next* practice attempt, first finish the previous one (with a safe-landing confirmation) OR call `POST /api/v1/attempts/abandon` with `group_id` and `attempt_id` to close an unfinished PRACTICE attempt. Then claim again to obtain `P002`. This endpoint is not available for official attempts. Do not delete a competition DB.

## 5. Python vision training (separate from drone control)

Install Python 3.11 and create a separate virtual environment:

```powershell
py -3.11 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements_vision.txt
```

Place photos in:

```
dataset/
  PLASTIC/  P01_view001.jpg P02_view001.jpg ...
  METAL/    M01_view001.jpg M02_view001.jpg ...
  PAPER/    R01_view001.jpg R02_view001.jpg ...
```

Train and predict:

```powershell
python train_material_example.py train dataset
python train_material_example.py predict your_test_photo.jpg
```

The example uses basic OpenCV features and a Random Forest. It is **only a baseline**, not a validated high-accuracy system. Group students must collect their own images, test unseen sessions/objects, check confusion matrices, and improve the method.

`aruco_scan_example.py` demonstrates how to detect a marker ID from a **real BGR camera frame** using `opencv-contrib-python`, with three consecutive confirmations.

## 6. PyHULA integration

See `flight_adapter_template.py`: every hardware-control method is intentionally a `NotImplementedError`. Implement using the **independently tested laboratory PyHULA package** after a stationary camera test, flight safety review and supervised calibration. The publicly distributed `pyhula` wheel is constrained to Windows CPython 3.6; if that is your build, use a separate Python 3.6 drone process and send JSON to a modern Python 3.11 vision/C++ process. **Do not assume Python 3.11 can import a Python 3.6 binary.**

The suggested initial **test-only** flight configuration is 0.8 m hover height above the takeoff surface, with supervised 0.6–1.0 m verification band; vertical printed marker centre approximately 0.8 m, marker width approximately 18–20 cm, facing the approved approach. THESE ARE PROVISIONAL and must be confirmed on actual drones and in the arena before being designated mandatory.

## 7. Official attempts and physical scenario setup

`POST /api/v1/admin/arm` (staff token only) uses the **same `generate()` algorithm** as practice. It creates a new `G012-C001` official attempt, with a random or staff-overridden object, table slot, material-bin mapping and 0–3 closures (restricted so that every bin remains reachable). The staff retrieves the actual setup from `GET /api/v1/admin/attempts/G012-C001` and prepares the physical scene.

Student `POST /api/v1/attempts/claim` with `mode=OFFICIAL` returns **only the armed attempt ID**, never generates a new official challenge and never returns the ground truth.

After a verified FINISH and safe landing, authorised staff sends `POST /api/v1/admin/landing`; then the backend finalises stage times and updates the public leaderboard. Test-generated practice events never appear in official rankings.

## 8. Operational cautions

- The server timestamps **receipt** of valid events (not exact camera exposure); group devices must use the same local network and delay should be evaluated.
- The server cannot prove actual drone movement, marker image validity or physical route compliance without independently verified camera evidence/telemetry and supervision.
- The dashboard's blue route is the student-submitted *plan*, not actual telemetry. Green reference appears only when complete.
- Admin tokens and demo group tokens are insecure examples; production needs stronger authentication, access control, HTTPS where appropriate, backups and run controls.
- Plan only the permitted graph edges; a closed edge removes both directions.
- An accepted FINISH_SCAN stops the timer, but safe landing remains mandatory before scoring.
