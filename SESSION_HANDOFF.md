# SESSION HANDOFF — HULA drone project (updated 2026-12-23, post-success)

**Start a new chat and say: "Read Desktop\HULA_Practice_Kit\ready\SESSION_HANDOFF.md and continue."**

## 23 Dec 2026 — PROVEN END-TO-END FLIGHT (the template run)
`flight_search_20261223.py` executed the full chain flawlessly (log: `logs/flight_search_20261223.json`):
1. Video streamed to laptop (on-screen window) from connect through landing
2. Takeoff 0.6 m -> camera 90 deg down -> forward stick
3. **S marker (ArUco id 0) detected at t=7.2 s** (area ~13.5k) -> immediate stop
4. Hover 1 s -> **360 deg turn completed** (yaw ended 5.1 deg, `SFTurnLeftTP finish`)
5. Landed safely. Battery 100% -> 93%.
This script is the WORKING template: persistent stream, ~10 fps detection polling, stop-on-detect,
hover, spin, land. Reuse it as the base for station tasks.

## What exists in ready/ (cleaned — failures deleted 23 Dec)
- `flight_adapter.py` — HulaAdapter: connect, battery, takeoff (0.6-1.0 m clamp), persistent-stream
  capture, point_camera, navigate_waypoints (obstacle+battery aborts), land_safely.
- `vision_detector.py` — ArUco DICT_4X4_50 detect_markers, StableMarker (3-consecutive-frame rule),
  StationScanner. Pure cv2, no ML deps.
- `flight_search_20261223.py` — proven search-flight template (see above).
- `live_marker_window.py` — ground marker check with live window + overlays (verified all 4 ids).
- `hula_server.py` + `hula_mission_client.py` + `hula_practice.sqlite` — practice protocol v4.0.
- `markers_print/` — station markers id 0/10/11/12 + test sheet (printed, detector-verified).
- `practice_edges.csv`, `route_planner.exe/.cpp`, `mission_controller.exe/.cpp` — map + route tools.
- `pylibs/` — self-contained deps: pyhulax 0.2.0, opencv-contrib 4.14 (cv2), pymavlink, pyserial.
- `FLIGHT_DAY_CHECKLIST.md` — ordered task list (still valid; §2 axis check is the open item).
- Tests: `test_flight_adapter_sim.py`, `test_vision_sim.py`, `test_server.py` — all pass.
- DELETED as failures: camera-v1 recognition experiment (dataset/model/laptop scripts), flight_sb3 v1-v3,
  flight_manual, and their logs. `../archive/` keeps superseded kit files + arena figures.

## Root causes learned (don't re-learn these)
- **QR localization never enabled** (PLANE_STATUS qr: 0) -> position is optical-flow dead reckoning:
  drifts meters, telemetry lies (said (0,0,0) while 1.5 m off), fly_to legs flew ~45 deg diagonals.
  FIX BEFORE ROUTE FLIGHT: find QR mat, `set_qr_localization(True)`, verify qr: 1. Until then trust
  vision search (flight_search template), NOT waypoints.
- `capture_frame()` restarts the stream per call (~5-8 s spin-up) -> only ~3 frames per 15 s.
  FIX (implemented in template): start persistent stream once, poll latest frame ~10 fps.
- Old battery pack was garbage (45%->2% in 30 s). NEW pack verified: 90-100% at rest, stable.
- Room clutter throws spurious ArUco ids (17, 37) -> the 3-consecutive-frame StableMarker rule matters.
- iPad screen works as the S marker at 0.6 m / 90 deg down, ~1-2 m ahead; place LOW (table edge/floor),
  not directly overhead.

## Key facts
- Drone IP 192.168.100.1; map origin S=(0.5, 2.35) m; stations S:0 B1:10 B2:11 B3:12; heights 0.6-1.0 m.
- CameraPitchMode: UP_ABSOLUTE=0, DOWN_ABSOLUTE=1, CALIBRATE=4, UP_RELATIVE=5, DOWN_RELATIVE=6.
- pip broken in sandbox (uv PermissionError) — use pylibs. OpenCV 4.14: use `generateImageMarker`
  (`drawMarker` removed). navigate_waypoints origin MUST be "S".
- Server: one-shot attempt per group; G015-G017 consumed; next fresh group **G018**.
  `python hula_server.py init` once, then `serve`.
- Interpreter note: user PowerShell python = 3.15 + sklearn 1.10; sandbox python = 3.13 + sklearn 1.7.
  joblib pickles are NOT cross-version compatible — retrain with the loading interpreter.

## Still UNVERIFIED / next steps (in order)
1. **AXIS_MAP** in flight_adapter.py (default x->x, y->y identity) — no straight leg has ever flown
   correctly. Verify via checklist §2 only AFTER QR localization (or don't use waypoints at all).
2. QR-mat localization: locate mat in kit box or print one; enable; confirm qr:1; then retest one
   short leg S->A (supervisor + markers taped down).
3. Station tasks: chain the search template with per-station actions (scan/relay) — detection is proven.
4. 360-turn reliability: completed once (5.1 deg error); retest at competition height.
5. Battery discipline: charge/swap before every session; abort below 20%.

## Brief v6.0 compliance notes (23 Dec, from HULA_Drone_Student_Project_Brief_v6_0.pdf)
- Full mission: S scan -> fly A -> search 1-of-6 slots -> OBJECT_PREDICTION -> server releases
  bin_mapping + 0-3 closed edges -> C++ ROUTE_PLAN -> fly + camera-verify B marker -> BIN_SCAN
  -> return, FINISH_SCAN -> land. Scores = server timestamps; PI = 100 x Tref/Tactual.
- TWO-IPLAN PLAN: only 2 markers needed per attempt (S + assigned bin). Waypoint precision NOT
  required by brief -- arrival is camera-confirmed. So full mission test = flight_search template
  chained through the protocol, QR mat optional (tidiness, not blocker).
- COMPLIANCE: never hard-code marker IDs (read config["station_markers"]); hover 0.8 m provisional;
  markers vertical 18-20 cm on stands, centre ~0.8 m; retry failed POST with SAME client_event_id;
  409 on BIN_SCAN = FAILED, land; new UUID only for genuinely new events.
- REQUIRED BUT REDO: trained material classifier (15 marks + mission-critical). >=100 real varied
  frames x 9 object types (P01-03/M01-03/R01-03), split 70/15/15 by physical item, confusion matrix,
  3-frame confidence policy, unseen-object test. Web product photos banned as sole training data.
  (camera-v1 approach deleted as failure -- rebuild properly with real object photos.)
- C++ must own mission state machine (member roles in brief s4.1); kit has route_planner.cpp
  (Dijkstra, reads practice_edges.csv + closure list) and mission_controller.cpp as starters.

## End of 23 Dec session — mission scripts built + preview flown
- `mission_full.py` — complete protocol mission (START_SCAN -> A -> OBJECT_PREDICTION -> route_planner
  -> BIN_SCAN -> FINISH_SCAN), marker IDs from config, camera re-tilts to --cam-marker (60 deg) after
  prediction, model hook (--model) or manual practice prompt, fails safe (lands) if no prediction.
- `mission_preview.py` — same flight flow with NO server (no attempt consumed). Used 13:29: takeoff 0.8m,
  S detected ~1.5s (area 12323), timed transit to A, scan-stop, landed safe, battery 98->92%.
  Bug fixed: camera angle must be int (float -> "required argument is not an integer").
- `dataset/` structure ready for material classifier: seeds_brief_raw/ (7 PDF extractions, grid not
  isolated yet), manifest.csv, split_dataset.py (70/15/15 by session), README_CAPTURE.md checklist.
- Server: G018 token = DEMO-G018 (hash-verified). Server stopped; restart with `python hula_server.py serve`.
- Next: camera angle int fix is in; calibrate --speed on measured 1m; capture object dataset; then
  first full mission_full.py run with server (fresh group G018).
