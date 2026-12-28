"""Dry-run test for flight_adapter.py using a simulated pyhulax backend."""
import sys, types, json

# ---- fake pyhulax package -------------------------------------------------
fake = types.ModuleType("pyhulax")

class Result:
    def __init__(self, ok=True): self.success = ok

class Vector3(tuple):
    pass

class FakeCtrl:
    def __init__(self): self.pos = [0.0, 0.0, 80.0]; self.log = []
    def configure(self, **kw): self.kw = kw; return self
    def get_position(self): return tuple(self.pos)
    def get_yaw(self): return 0.0
    def get_obstacles(self): return types.SimpleNamespace(forward=False, back=False, left=False, right=False, down=False)
    def fly_to(self, x, y, z, yaw=None, timeout=None):
        self.pos = [x, y, z]; self.log.append(("fly_to", x, y, z))
        return Result(True)
    def stop(self): self.log.append(("stop",))
    def takeoff(self, h): self.pos[2] = h; return True

class FakeDrone:
    def __init__(self): self.batt = 87; self.landed = False
    def connect(self, ip=None, timeout=5.0): self.ip = ip
    def get_battery(self): return self.batt
    def takeoff(self, height_cm=100, **kw):
        assert 60 <= height_cm <= 100, f"height {height_cm} outside safe window"
        return Result(True)
    def land(self, **kw): self.landed = True; return Result(True)
    def create_flight_controller(self, config=None): return FakeCtrl()
    def disconnect(self): pass
    def take_photo(self, download=True, timeout=5.0, save_path=None):
        from pathlib import Path
        p = Path(save_path or "photo.jpg"); p.write_bytes(b"fake"); return p
    def set_camera_angle(self, mode, angle=0): return Result(True)

fake.DroneAPI = FakeDrone
class CameraPitchMode:
    UP_ABSOLUTE=0; DOWN_ABSOLUTE=1; CALIBRATE=4; UP_RELATIVE=5; DOWN_RELATIVE=6
fake.CameraPitchMode = CameraPitchMode
sys.modules["pyhulax"] = fake

# ---- run adapter through the mission --------------------------------------
from flight_adapter import HulaAdapter, AdapterError

map_data = json.load(open(r"C:\Users\adamh\Desktop\HULA_Practice_Kit\sample_config_complete.json")) if False else None

# inline map (desktop file not readable from sandbox python)
import os
MAP = {
  "waypoints": {
    "S": {"x_m": 0.5, "y_m": 2.35}, "A": {"x_m": 2.35, "y_m": 2.35},
    "LT": {"x_m": 2.35, "y_m": 1.0}, "LM": {"x_m": 4.2, "y_m": 1.0},
    "C": {"x_m": 4.2, "y_m": 2.35}, "B2": {"x_m": 6.3, "y_m": 2.35},
  },
}

ad = HulaAdapter(ip="192.168.100.1")
ad.connect()
assert ad.battery_percent() == 87

ad.takeoff_to_approved_height(0.8)
ad.takeoff_to_approved_height(5.0)   # clamps to 1.0 m
ad.takeoff_to_approved_height(0.1)   # clamps to 0.6 m
print("clamping OK; pos:", ad.position())

photo = ad.capture_photo_file("sim_photo.jpg")
print("photo:", photo, os.path.getsize(photo), "bytes")

ad.point_camera(-30)
ad.point_camera(45)

res = ad.navigate_waypoints(["S", "A", "LT", "LM", "C", "B2"], MAP)
assert res["ok"], res
print("navigate OK:", res["flown"])
print("final pos (cm):", ad.position())

# expected: B2 is (6.3-0.5)=5.8 m right, (2.35-2.35)=0 y from origin
assert abs(ad.position()[0] - 580.0) < 1e-6 and abs(ad.position()[1] - 0.0) < 1e-6, ad.position()

ad.land_safely()
ad.close()

# low-battery abort path
ad2 = HulaAdapter(); ad2.connect(); ad2.drone.batt = 10
r2 = ad2.navigate_waypoints(["S", "A"], MAP)
assert not r2["ok"] and "battery" in r2["error"].lower(), r2
ad2.close()

# not-connected guard
try:
    HulaAdapter().battery_percent()
    raise SystemExit("FAIL: should have raised")
except AdapterError:
    print("not-connected guard OK")

print("\nALL DRY-RUN TESTS PASSED")
