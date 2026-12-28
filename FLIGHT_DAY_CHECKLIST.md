# Flight Day Checklist — HULA Physical Drone

Kit: `Desktop\HULA_Practice_Kit\ready` · Drone IP: `192.168.100.1` · **Supervisor required for every powered flight.**

## 0. Setup (no props spinning)
- [ ] Laptop on drone Wi-Fi AP; confirm reachability: `ping 192.168.100.1`
- [ ] Charge check: run `python -c "from flight_adapter import HulaAdapter; d=HulaAdapter(); d.connect(); print(d.battery_percent()); d.close()"` — need **>30%**, top up if below ~50%
- [ ] Prop guards on, flight area clear, supervisor present, manual-override controller in hand
- [ ] Place drone exactly on station **S** marker, nose aligned with map +x (photo/note the orientation!)

## 1. Smoke tests (drone on ground)
- [ ] `point_camera` calibration: `ad.point_camera(-20)` then `+20` — verify tilt direction/magnitude matches command (fix sign/mode in flight_adapter.py if inverted)
- [ ] Camera frame grab: `ad.capture_frame("test1.jpg")` — image not black/frozen, marker area visible
- [ ] `vision_detector` on real frames: point camera at S marker (id 0), B1 (10), B2 (11), B3 (12); confirm `read_marker_ids` returns them and `StationScanner.confirm_station` works at ~1 m

## 2. Axis mapping verification (SHORT, supervised)
- [ ] Takeoff 0.6 m (min height): `ad.takeoff_to_approved_height(0.6)`
- [ ] Fly ONE leg S→A: `ad.navigate_waypoints(["S","A"], cfg, origin="S")`
- [ ] **PASS:** drone lands near A marker
- [ ] **FAIL sideways (±90°):** set `AXIS_MAP = {"x": "y", "y": "x"}` in flight_adapter.py, retest
- [ ] **FAIL backwards:** add flip (`"flip_x"`/`"flip_y"`), retest
- [ ] Hover 30 s, check position drift: `ad.position()` should stay within ~±10 cm

## 3. Navigation robustness
- [ ] Repeat one full round trip S→A→C→S at 0.8 m (route from route_planner, closed edge avoided)
- [ ] Wave hand near sensors mid-leg → verify obstacle abort triggers `ctrl.stop()` + landing
- [ ] Test low-battery logic if time allows (software-only check, don't drain on purpose)

## 4. Vision in flight
- [ ] Hover over each station marker; confirm `StationScanner.confirm_station(name)` returns `confirmed: True` within timeout
- [ ] Note typical `offset_px` values when centered — tune centering tolerance if needed
- [ ] Check detection range: at what height does the marker drop out? Set mission height accordingly (≤1.0 m)

## 5. Full mission rehearsal (supervisor sign-off)
- [ ] Server: `python hula_server.py init` (first time) then `python hula_server.py serve`
- [ ] `--dry` run once to confirm protocol still green (uses G0xx, fresh group each run)
- [ ] **`--real` full mission:** `python hula_mission_client.py --group G0XX --token <TOK> --real --height 0.8`
- [ ] Watch: takeoff → S confirm → fly A → predict → route → fly bin → bin confirm → return → S confirm → LAND_NOW → land
- [ ] Supervisor confirms landing (admin endpoint)

## 6. Record for competition day
- [ ] Final verified values: AXIS_MAP setting, camera sign, working height, detection range, battery avg draw per mission
- [ ] Note anything the server rejected or timing surprises (per-leg flight times vs timeouts)
- [ ] Back up `ready/` folder + `logs/`

---
**Abort rules (any time):** obstacle collision risk, drift >20 cm uncontrollable, battery <20%, comms loss → `ctrl.stop()` + land, then diagnose on ground.
