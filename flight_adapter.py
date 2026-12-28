"""HULA flight adapter — real-drone implementation built on pyhulax.

Implements the API surface of flight_adapter_template.py using the verified
pyhulax commands (see github.com/NurhanAnn/Hula tutorials and your
HULA_Practice_Kit\pylibs installation).

SAFETY NOTES (read before any flight):
  * This is LAB EQUIPMENT. A physical supervisor must be present.
  * The map->drone axis mapping below is an ASSUMPTION that must be
    verified on the practice field before competition (see AXIS_MAP).
  * Fly at or below the approved height window (default 0.6-1.0 m).
  * The adapter aborts navigation on obstacle detection or low battery.

Set HULA_IP env var to override the default drone IP (192.168.100.1).
"""

from __future__ import annotations

import os
import time

DEFAULT_IP = "192.168.100.1"

# --------------------------------------------------------------------------
# Configuration (verify each of these in the lab before competition)
# --------------------------------------------------------------------------
DEFAULT_TARGET_HEIGHT_M = 0.8          # from sample_config flight_settings
SAFE_HEIGHT_MIN_M = 0.6
SAFE_HEIGHT_MAX_M = 1.0
MIN_BATTERY_PCT = 30                   # refuse takeoff below this
LOW_BATTERY_PCT = 20                   # abort navigation / force land below

# Map coordinates (x_m, y_m) -> drone controller coordinates (cm).
# pyhulax reports position in cm relative to the takeoff point.
# ASSUMPTION: drone +x matches map +x, drone +y matches map +y.
# If the drone flies 90 deg off during waypoint tests, set:
#   AXIS_MAP = {"x": "y", "y": "x"}   (swap axes)
# and/or "flip_x"/"flip_y" to negate an axis.
AXIS_MAP = {"x": "x", "y": "y"}       # map axis -> drone axis

# Flight controller tuning from the UM tutorials (3-movement-and-control)
CTRL_KWARGS = dict(
    kp_xy=2.0,
    kd_xy=0.2,
    control_rate_hz=10,
    max_horizontal_output=150,
    position_tolerance_cm=10,
)
CRUISE_SPEED_MPS = 0.5                # conservative; used only for timeouts
LEG_TIMEOUT_MARGIN_S = 6.0


class AdapterError(RuntimeError):
    """Raised when a flight operation fails or is unsafe to perform."""


class HulaAdapter:
    """Thin, safety-checked wrapper around pyhulax.DroneAPI."""

    def __init__(self, ip: str | None = None):
        self.ip = ip or os.environ.get("HULA_IP", DEFAULT_IP)
        self.drone = None          # DroneAPI instance (lazy import)
        self.ctrl = None           # ManualFlightController
        self._stream = None
        self.connected = False

    # ------------------------------------------------------------------
    # context manager
    # ------------------------------------------------------------------
    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.land_safely()
        finally:
            self.close()
        return False

    # ------------------------------------------------------------------
    # connection / lifecycle
    # ------------------------------------------------------------------
    def connect(self, timeout: float = 5.0) -> None:
        # Lazy import so the module can be imported (and unit-tested)
        # without pyhulax installed.
        from pyhulax import DroneAPI

        if self.connected:
            return
        self.drone = DroneAPI()
        self.drone.connect(self.ip, timeout=timeout)
        self.connected = True
        self.ctrl = self.drone.create_flight_controller()
        self.ctrl.configure(**CTRL_KWARGS)
        print(f"[adapter] connected to {self.ip}, battery={self.battery_percent()}%")

    def close(self) -> None:
        try:
            if self._stream is not None:
                self._stream.stop()
                self._stream = None
        finally:
            if self.drone is not None:
                try:
                    self.drone.disconnect()
                except Exception:
                    pass
            self.connected = False
            self.ctrl = None

    # ------------------------------------------------------------------
    # telemetry
    # ------------------------------------------------------------------
    def battery_percent(self) -> int:
        self._require_conn()
        return int(self.drone.get_battery())

    def position(self) -> tuple[float, float, float]:
        """Current (x, y, z) in cm relative to takeoff point."""
        self._require_conn()
        return self.ctrl.get_position()

    # ------------------------------------------------------------------
    # flight operations (template API)
    # ------------------------------------------------------------------
    def takeoff_to_approved_height(self, height_m: float) -> None:
        self._require_conn()
        batt = self.battery_percent()
        if batt < MIN_BATTERY_PCT:
            raise AdapterError(f"Battery {batt}% < {MIN_BATTERY_PCT}% — not taking off")

        height_m = min(max(height_m, SAFE_HEIGHT_MIN_M), SAFE_HEIGHT_MAX_M)
        height_cm = int(round(height_m * 100))
        print(f"[adapter] takeoff to {height_m:.2f} m ({height_cm} cm)")
        result = self.drone.takeoff(height_cm=height_cm)
        if not getattr(result, "success", True):
            raise AdapterError(f"Takeoff failed: {result}")

    def capture_frame(self, save_path: str | None = None):
        """Grab one real camera frame from the drone video stream.

        Returns a numpy BGR image (or None if no frame arrived in time).
        If save_path is given, the frame is also written to disk.
        """
        self._require_conn()
        import numpy as np  # noqa: F401  (ensures cv2 deps present)

        latest = None

        def on_frame(frame):
            nonlocal latest
            try:
                latest = frame.image.copy()
            except AttributeError:
                latest = frame

        stream = self.drone.start_video_stream(display=False)
        self._stream = stream
        stream.add_callback(on_frame)
        deadline = time.time() + 8.0  # stream takes ~5 s to spin up (verified 23 Dec)
        try:
            while latest is None and time.time() < deadline:
                time.sleep(0.05)
        finally:
            stream.stop()
            self._stream = None

        if latest is None:
            raise AdapterError("No camera frame received within 3 s")
        if save_path:
            import cv2
            cv2.imwrite(save_path, latest)
        return latest

    def capture_photo_file(self, save_path: str) -> str:
        """Alternative capture via the drone's own photo command."""
        self._require_conn()
        path = self.drone.take_photo(save_path=save_path, timeout=10.0)
        if path is None:
            raise AdapterError("take_photo returned no file")
        return str(path)

    def point_camera(self, tilt_degrees: float) -> None:
        """Aim the camera. Positive = up, negative = down (deg from level).

        Uses pyhulax CameraPitchMode absolute modes; clamps to a sane range.
        NOTE: absolute-angle convention varies between firmware builds —
        verify once with the drone on the ground before the flight.
        """
        from pyhulax import CameraPitchMode

        self._require_conn()
        tilt_degrees = max(-90.0, min(90.0, float(tilt_degrees)))
        if tilt_degrees >= 0:
            mode = CameraPitchMode.UP_ABSOLUTE
        else:
            mode = CameraPitchMode.DOWN_ABSOLUTE
        result = self.drone.set_camera_angle(mode, abs(int(tilt_degrees)))
        if not getattr(result, "success", True):
            raise AdapterError(f"set_camera_angle failed: {result}")

    # ------------------------------------------------------------------
    # waypoint navigation
    # ------------------------------------------------------------------
    def navigate_waypoints(self, nodes: list[str], map_data: dict,
                           origin: str | None = None) -> dict:
        """Fly a sequence of map nodes (e.g. ['S', 'A', 'LT', 'C']).

        origin: node name whose map coords are the drone-frame origin
        (default: nodes[0]). For multi-leg missions the drone takes off
        from S, so pass origin='S' for EVERY leg — fly_to targets are
        absolute in the drone frame relative to the takeoff point.

        map_data: dict with 'waypoints': {name: {'x_m':..,'y_m':..}} and
        optionally 'edges'. Distances come from the graph edges when
        available, otherwise from map coordinates.

        Returns {'ok': bool, 'flown': [...], 'failed_at': node|None,
                 'error': str|None}. On any failure the drone hovers->stops
        and lands; the caller must not continue the mission.
        """
        self._require_conn()
        waypoints = map_data.get("waypoints", {})
        missing = [n for n in nodes if n not in waypoints]
        if missing:
            raise AdapterError(f"Unknown nodes in map: {missing}")

        # Map origin = takeoff point (default: first node of this leg).
        origin_name = origin if origin is not None else nodes[0]
        if origin_name not in waypoints:
            raise AdapterError(f"Unknown origin node in map: {origin_name}")
        origin = waypoints[origin_name]

        flown = [nodes[0]]
        for i in range(1, len(nodes)):
            a, b = nodes[i - 1], nodes[i]
            pa, pb = waypoints[a], waypoints[b]
            dx = (pb["x_m"] - pa["x_m"]) * 100.0
            dy = (pb["y_m"] - pa["y_m"]) * 100.0
            dist_cm = max(abs(dx), abs(dy))

            # ---- pre-leg safety checks ----
            batt = self.battery_percent()
            if batt < LOW_BATTERY_PCT:
                return self._abort(f"Low battery {batt}% before leg {a}->{b}", flown)

            try:
                obs = self.ctrl.get_obstacles()
            except Exception:
                obs = None
            if obs is not None and any(
                getattr(obs, d, False) for d in ("forward", "back", "left", "right", "down")
            ):
                return self._abort(f"Obstacle detected before leg {a}->{b}", flown)

            # ---- absolute target in drone frame (cm, relative to origin) ----
            # NOTE: verify axis alignment on the practice field; if the drone
            # flies 90 deg off, swap/flip the deltas here (see AXIS_MAP note).
            mx, my = (pb["x_m"] - origin["x_m"]) * 100.0, (pb["y_m"] - origin["y_m"]) * 100.0
            if AXIS_MAP["x"] == "y":
                mx, my = my, mx
            if AXIS_MAP["y"] == "flip_x":
                mx = -mx
            tx, ty = mx, my
            # keep current height
            tz = self.position()[2]

            timeout = dist_cm / (CRUISE_SPEED_MPS * 100.0) + LEG_TIMEOUT_MARGIN_S
            print(f"[adapter] leg {a}->{b}: dx={dx:.0f}cm dy={dy:.0f}cm t={timeout:.1f}s")
            try:
                result = self.ctrl.fly_to(tx, ty, tz, yaw=None, timeout=timeout)
            except Exception as exc:  # comm error etc.
                return self._abort(f"fly_to exception on {a}->{b}: {exc}", flown)

            if not getattr(result, "success", False):
                return self._abort(f"Leg {a}->{b} did not converge: {result}", flown)

            flown.append(b)
            print(f"[adapter] reached {b}, pos={self.position()}")

        return {"ok": True, "flown": flown, "failed_at": None, "error": None}

    # ------------------------------------------------------------------
    # landing
    # ------------------------------------------------------------------
    def land_safely(self) -> None:
        if self.ctrl is not None:
            try:
                self.ctrl.stop()
            except Exception:
                pass
        if self.drone is not None and self.connected:
            print("[adapter] landing...")
            self.drone.land()

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------
    def _abort(self, reason: str, flown: list[str]) -> dict:
        print(f"[adapter] ABORT: {reason}")
        self.land_safely()
        return {"ok": False, "flown": flown, "failed_at": reason, "error": reason}

    def _require_conn(self):
        if not self.connected or self.drone is None:
            raise AdapterError("Not connected — call connect() first")
