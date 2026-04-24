from typing import Dict, Optional
import time

from core.command import RobotInfo, RobotStatus, RobotBrand


class RobotRegistry:
    """
    In-memory registry of all connected robots.
    Phase 2: replace _robots with a Redis-backed store for multi-instance support.
    """

    def __init__(self):
        self._robots: Dict[str, dict] = {}          # robot_id → RobotInfo dict
        self._adapters: Dict[str, object] = {}       # robot_id → adapter instance

    # ── Registration ──────────────────────────────────────────────────────────

    def register(
        self,
        robot_id: str,
        brand: RobotBrand,
        adapter,
        host: Optional[str] = None,
        port: Optional[int] = None,
        metadata: dict = {},
    ) -> RobotInfo:
        info = RobotInfo(
            robot_id=robot_id,
            brand=brand,
            status=RobotStatus.CONNECTED,
            connected_at=time.time(),
            host=host,
            port=port,
            metadata=metadata,
            last_seen=time.time(),
        )
        self._robots[robot_id] = info.model_dump()
        self._adapters[robot_id] = adapter
        print(f"  ✅ Robot registered: {robot_id} ({brand})")
        return info

    def deregister(self, robot_id: str):
        self._robots.pop(robot_id, None)
        self._adapters.pop(robot_id, None)
        print(f"  ❌ Robot deregistered: {robot_id}")

    # ── Lookups ───────────────────────────────────────────────────────────────

    def get_info(self, robot_id: str) -> Optional[RobotInfo]:
        data = self._robots.get(robot_id)
        return RobotInfo(**data) if data else None

    def get_adapter(self, robot_id: str) -> Optional[object]:
        return self._adapters.get(robot_id)

    def list_robots(self) -> list[RobotInfo]:
        return [RobotInfo(**d) for d in self._robots.values()]

    def is_connected(self, robot_id: str) -> bool:
        return robot_id in self._robots

    # ── State updates ─────────────────────────────────────────────────────────

    def update_status(self, robot_id: str, status: RobotStatus):
        if robot_id in self._robots:
            self._robots[robot_id]["status"] = status
            self._robots[robot_id]["last_seen"] = time.time()

    def touch(self, robot_id: str):
        """Update last_seen timestamp — called on every telemetry tick."""
        if robot_id in self._robots:
            self._robots[robot_id]["last_seen"] = time.time()

    # ── Cleanup ───────────────────────────────────────────────────────────────

    async def disconnect_all(self):
        for robot_id, adapter in list(self._adapters.items()):
            try:
                await adapter.disconnect()
            except Exception:
                pass
        self._robots.clear()
        self._adapters.clear()


# Singleton — imported everywhere
registry = RobotRegistry()
