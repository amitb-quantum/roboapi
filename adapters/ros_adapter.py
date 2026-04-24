import asyncio
import time
import threading
import roslibpy

from adapters.base import BaseAdapter
from core.command import (
    CommandResponse, MoveCommand, StopCommand,
    RobotStatus, TelemetrySnapshot,
)


class RosAdapter(BaseAdapter):
    """
    ROS2 adapter — connects to any ROS2 robot via rosbridge WebSocket (port 9090).

    Key fix: ROS requires CONTINUOUS velocity publishing to keep a robot moving.
    A single Twist message causes the robot to move briefly then stop (safety feature).
    This adapter runs a background publish loop at 10Hz while a move is active.
    """

    def __init__(
        self,
        robot_id: str,
        host: str = "localhost",
        port: int = 9090,
        cmd_vel_topic: str = "/turtle1/cmd_vel",
        odom_topic: str = "/turtle1/pose",
    ):
        super().__init__(robot_id, host or "localhost", port or 9090)

        self.cmd_vel_topic = cmd_vel_topic
        self.odom_topic    = odom_topic

        self._client: roslibpy.Ros | None        = None
        self._publisher: roslibpy.Topic | None   = None
        self._subscriber: roslibpy.Topic | None  = None

        self._latest_pose: dict  = {}
        self._connected          = False
        self._status             = RobotStatus.IDLE
        self._started_at         = time.time()

        # Current active twist — published continuously at 10Hz
        self._current_twist: dict | None = None
        self._publish_task: asyncio.Task | None = None

        self._ros_thread: threading.Thread | None = None

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    async def connect(self) -> bool:
        loop = asyncio.get_event_loop()
        connected_event = threading.Event()
        error_holder = []

        def _run():
            try:
                self._client = roslibpy.Ros(host=self.host, port=self.port)
                self._client.on_ready(lambda: connected_event.set())

                self._publisher = roslibpy.Topic(
                    self._client,
                    self.cmd_vel_topic,
                    "geometry_msgs/Twist",
                )
                self._subscriber = roslibpy.Topic(
                    self._client,
                    self.odom_topic,
                    "turtlesim/Pose",
                )
                self._subscriber.subscribe(self._on_pose_update)
                self._client.run()

            except Exception as e:
                error_holder.append(e)
                connected_event.set()

        self._ros_thread = threading.Thread(target=_run, daemon=True)
        self._ros_thread.start()

        await loop.run_in_executor(None, lambda: connected_event.wait(timeout=5.0))

        if error_holder:
            raise ConnectionError(f"ROS connection failed: {error_holder[0]}")

        if not (self._client and self._client.is_connected):
            raise ConnectionError(
                f"Could not connect to rosbridge at {self.host}:{self.port}. "
                "Is rosbridge running?"
            )

        self._connected = True
        self._status    = RobotStatus.CONNECTED
        print(f"    🤖 [ROS] {self.robot_id} connected @ {self.host}:{self.port}")
        print(f"    📡 [ROS] cmd_vel → {self.cmd_vel_topic}")
        print(f"    📡 [ROS] pose    ← {self.odom_topic}")
        return True

    async def disconnect(self) -> None:
        await self._stop_publish_loop()
        self._send_zero_velocity()
        await asyncio.sleep(0.2)

        if self._subscriber:
            self._subscriber.unsubscribe()
        if self._client and self._client.is_connected:
            self._client.terminate()

        self._connected = False
        self._status    = RobotStatus.DISCONNECTED
        print(f"    🤖 [ROS] {self.robot_id} disconnected")

    # ── Commands ──────────────────────────────────────────────────────────────

    async def move(self, cmd: MoveCommand) -> CommandResponse:
        if not self._connected:
            return CommandResponse.error(self.robot_id, "Robot not connected")

        max_linear  = 2.0
        max_angular = 2.0

        twist = {
            "linear":  {"x": cmd.x * cmd.speed * max_linear,  "y": 0.0, "z": 0.0},
            "angular": {"x": 0.0, "y": 0.0, "z": cmd.y * cmd.speed * max_angular},
        }

        # Stop any existing movement loop first
        await self._stop_publish_loop()

        # Start continuous publish loop — this is what keeps the robot moving
        self._current_twist = twist
        self._status = RobotStatus.BUSY
        self._publish_task = asyncio.create_task(
            self._publish_loop(
                twist,
                duration_ms=cmd.duration_ms,
                hz=10.0
            )
        )

        return CommandResponse.ok(
            self.robot_id,
            f"[ROS] Moving continuously → linear.x={twist['linear']['x']:.2f} "
            f"angular.z={twist['angular']['z']:.2f}"
            + (f" for {cmd.duration_ms}ms" if cmd.duration_ms else " until stop()")
        )

    async def stop(self, cmd: StopCommand) -> CommandResponse:
        if not self._connected:
            return CommandResponse.error(self.robot_id, "Robot not connected")

        await self._stop_publish_loop()
        self._send_zero_velocity()
        self._status = RobotStatus.IDLE

        msg = "⚠️  Emergency stop" if cmd.emergency else "Graceful stop"
        return CommandResponse.ok(self.robot_id, f"[ROS] {msg} — velocity zeroed")

    # ── Telemetry ─────────────────────────────────────────────────────────────

    async def get_telemetry(self) -> TelemetrySnapshot:
        if not self._connected:
            raise RuntimeError(f"Robot {self.robot_id} is not connected")

        pose = self._latest_pose

        return TelemetrySnapshot(
            robot_id     = self.robot_id,
            timestamp    = time.time(),
            battery_pct  = 100.0,
            position     = {
                "x": round(pose.get("x", 0.0), 4),
                "y": round(pose.get("y", 0.0), 4),
                "z": 0.0,
            },
            orientation  = {
                "roll":  0.0,
                "pitch": 0.0,
                "yaw":   round(pose.get("theta", 0.0), 4),
            },
            velocity     = {
                "vx": round(pose.get("linear_velocity", 0.0), 4),
                "vy": 0.0,
                "vz": round(pose.get("angular_velocity", 0.0), 4),
            },
            joint_states = {},
            status       = self._status,
            extras       = {
                "adapter":       "ros",
                "ros_host":      f"{self.host}:{self.port}",
                "cmd_vel_topic": self.cmd_vel_topic,
                "odom_topic":    self.odom_topic,
                "uptime_s":      round(time.time() - self._started_at, 1),
            }
        )

    async def is_alive(self) -> bool:
        return self._connected and self._client is not None and self._client.is_connected

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _on_pose_update(self, message: dict):
        self._latest_pose = message
        # Update status based on actual velocity from ROS
        moving = (
            abs(message.get("linear_velocity", 0)) > 0.01
            or abs(message.get("angular_velocity", 0)) > 0.01
        )
        if moving:
            self._status = RobotStatus.BUSY
        elif self._publish_task is None or self._publish_task.done():
            self._status = RobotStatus.IDLE

    def _send_zero_velocity(self):
        """Publish a zero Twist immediately — hard stop."""
        if self._publisher and self._client and self._client.is_connected:
            zero = {
                "linear":  {"x": 0.0, "y": 0.0, "z": 0.0},
                "angular": {"x": 0.0, "y": 0.0, "z": 0.0},
            }
            try:
                self._publisher.publish(roslibpy.Message(zero))
            except Exception:
                pass

    async def _publish_loop(self, twist: dict, duration_ms: int | None, hz: float = 10.0):
        """
        Continuously publish a Twist message at `hz` frequency.
        ROS robots require this — a single message only moves the robot briefly.
        Stops after duration_ms if provided, otherwise runs until stop() is called.
        """
        interval  = 1.0 / hz
        elapsed   = 0.0
        duration_s = (duration_ms / 1000.0) if duration_ms else float("inf")

        try:
            while elapsed < duration_s:
                if self._publisher and self._client and self._client.is_connected:
                    self._publisher.publish(roslibpy.Message(twist))
                await asyncio.sleep(interval)
                elapsed += interval
        except asyncio.CancelledError:
            pass
        finally:
            # Always zero velocity when loop ends
            self._send_zero_velocity()
            self._status = RobotStatus.IDLE
            self._current_twist = None

    async def _stop_publish_loop(self):
        """Cancel the active publish loop if running."""
        if self._publish_task and not self._publish_task.done():
            self._publish_task.cancel()
            try:
                await self._publish_task
            except asyncio.CancelledError:
                pass
        self._publish_task = None