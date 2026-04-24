import asyncio
import math
import random
import time

from adapters.base import BaseAdapter
from core.command import (
    CommandResponse, MoveCommand, StopCommand,
    RobotStatus, TelemetrySnapshot,
)


class SimAdapter(BaseAdapter):
    """
    A lightweight simulated robot — no hardware needed.

    Simulates:
      - Realistic battery drain (0.01% per second while moving)
      - Dead-reckoning position tracking based on move commands
      - Gentle sensor noise on all readings
      - Emergency stop latency vs graceful stop
      - Connection failures if you pass host='fail' (for testing)

    This is the adapter every developer uses first to validate their
    integration before touching real hardware.
    """

    def __init__(self, robot_id: str, host: str | None = None, port: int | None = None):
        super().__init__(robot_id, host, port)

        # Internal state
        self._connected     = False
        self._status        = RobotStatus.IDLE
        self._battery       = 100.0
        self._position      = {"x": 0.0, "y": 0.0, "z": 0.0}
        self._orientation   = {"roll": 0.0, "pitch": 0.0, "yaw": 0.0}
        self._velocity      = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
        self._last_move_cmd: MoveCommand | None = None
        self._started_at    = time.time()
        self._move_task: asyncio.Task | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def connect(self) -> bool:
        if self.host == "fail":
            raise ConnectionError(f"Simulated connection failure for robot '{self.robot_id}'")
        await asyncio.sleep(0.1)   # simulate handshake latency
        self._connected = True
        self._status    = RobotStatus.CONNECTED
        print(f"    🤖 [SIM] {self.robot_id} connected (simulated)")
        return True

    async def disconnect(self) -> None:
        if self._move_task and not self._move_task.done():
            self._move_task.cancel()
        self._connected = False
        self._status    = RobotStatus.DISCONNECTED
        self._velocity  = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
        print(f"    🤖 [SIM] {self.robot_id} disconnected")

    # ── Commands ──────────────────────────────────────────────────────────────

    async def move(self, cmd: MoveCommand) -> CommandResponse:
        if not self._connected:
            return CommandResponse.error(self.robot_id, "Robot not connected")

        self._status        = RobotStatus.BUSY
        self._last_move_cmd = cmd

        # Update velocity from command
        max_speed = 1.5   # m/s  (sim robot max)
        self._velocity = {
            "vx": cmd.x * cmd.speed * max_speed,
            "vy": cmd.y * cmd.speed * max_speed,
            "vz": cmd.z * cmd.speed * max_speed,
        }

        # Schedule the movement (updates position over time)
        if self._move_task and not self._move_task.done():
            self._move_task.cancel()
        self._move_task = asyncio.create_task(
            self._execute_move(cmd)
        )

        return CommandResponse.ok(
            self.robot_id,
            f"Moving → x={cmd.x:.2f} y={cmd.y:.2f} z={cmd.z:.2f} at speed={cmd.speed:.1f}"
        )

    async def stop(self, cmd: StopCommand) -> CommandResponse:
        if not self._connected:
            return CommandResponse.error(self.robot_id, "Robot not connected")

        if self._move_task and not self._move_task.done():
            self._move_task.cancel()

        if cmd.emergency:
            # Immediate halt
            self._velocity = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
            self._status = RobotStatus.IDLE
            return CommandResponse.ok(self.robot_id, "⚠️  Emergency stop executed")
        else:
            # Graceful deceleration over 500ms
            await self._decelerate()
            self._status = RobotStatus.IDLE
            return CommandResponse.ok(self.robot_id, "Graceful stop complete")

    # ── Telemetry ─────────────────────────────────────────────────────────────

    async def get_telemetry(self) -> TelemetrySnapshot:
        if not self._connected:
            raise RuntimeError(f"Robot {self.robot_id} is not connected")

        # Drain battery slowly — 0.005% per telemetry poll
        self._battery = max(0.0, self._battery - 0.005)

        # Add gentle sensor noise (real robots are never perfectly still)
        noise = lambda: random.gauss(0, 0.002)

        return TelemetrySnapshot(
            robot_id    = self.robot_id,
            timestamp   = time.time(),
            battery_pct = round(self._battery, 2),
            position    = {k: round(v + noise(), 4) for k, v in self._position.items()},
            orientation = {
                "roll":  round(self._orientation["roll"]  + noise(), 3),
                "pitch": round(self._orientation["pitch"] + noise(), 3),
                "yaw":   round(self._orientation["yaw"]   + noise(), 3),
            },
            velocity    = {k: round(v + noise(), 4) for k, v in self._velocity.items()},
            joint_states = {
                "left_hip":   round(math.sin(time.time() * 0.5) * 15 + noise(), 2),
                "right_hip":  round(math.sin(time.time() * 0.5 + math.pi) * 15 + noise(), 2),
                "left_knee":  round(abs(math.sin(time.time() * 0.5)) * 30 + noise(), 2),
                "right_knee": round(abs(math.sin(time.time() * 0.5 + math.pi)) * 30 + noise(), 2),
            },
            status      = self._status,
            extras      = {
                "uptime_s": round(time.time() - self._started_at, 1),
                "adapter":  "sim",
            }
        )

    async def is_alive(self) -> bool:
        return self._connected

    # ── Internal helpers ──────────────────────────────────────────────────────

    async def _execute_move(self, cmd: MoveCommand):
        """Dead-reckoning position update while moving."""
        dt = 0.05   # 50ms tick
        elapsed = 0.0
        duration = (cmd.duration_ms / 1000.0) if cmd.duration_ms else float("inf")

        while elapsed < duration:
            await asyncio.sleep(dt)
            self._position["x"] += self._velocity["vx"] * dt
            self._position["y"] += self._velocity["vy"] * dt
            self._position["z"] += self._velocity["vz"] * dt
            # Battery drains faster when moving
            self._battery = max(0.0, self._battery - 0.001)
            elapsed += dt

        # Auto-stop after duration
        self._velocity = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
        self._status   = RobotStatus.IDLE

    async def _decelerate(self):
        """Smoothly ramp velocity to zero over 500ms."""
        steps = 10
        for i in range(steps, 0, -1):
            factor = i / steps
            self._velocity = {k: v * factor for k, v in self._velocity.items()}
            await asyncio.sleep(0.05)
        self._velocity = {"vx": 0.0, "vy": 0.0, "vz": 0.0}
