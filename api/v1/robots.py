from fastapi import APIRouter, HTTPException
from core.command import (
    ConnectRequest, MoveCommand, StopCommand,
    CommandResponse, TelemetrySnapshot, RobotInfo,
)
from core.robot_registry import registry
from adapters import get_adapter

router = APIRouter()


# ── POST /v1/robots/connect ───────────────────────────────────────────────────

@router.post("/connect", response_model=RobotInfo, summary="Connect a robot")
async def connect_robot(req: ConnectRequest):
    """
    Establish a connection to a robot and register it with RoboAPI.

    - Use `brand: simulated` (default) to connect a virtual robot instantly — no hardware needed.
    - The returned `robot_id` is used in all subsequent calls.
    """
    if registry.is_connected(req.robot_id):
        raise HTTPException(
            status_code=409,
            detail=f"Robot '{req.robot_id}' is already connected. Disconnect it first or use a different robot_id."
        )

    adapter = get_adapter(req.brand, req.robot_id, req.host, req.port)

    try:
        await adapter.connect()
    except ConnectionError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except NotImplementedError as e:
        raise HTTPException(status_code=501, detail=str(e))

    info = registry.register(
        robot_id=req.robot_id,
        brand=req.brand,
        adapter=adapter,
        host=req.host,
        port=req.port,
        metadata=req.metadata,
    )
    return info


# ── DELETE /v1/robots/{robot_id}/disconnect ───────────────────────────────────

@router.delete("/{robot_id}/disconnect", response_model=CommandResponse, summary="Disconnect a robot")
async def disconnect_robot(robot_id: str):
    """Gracefully disconnect a robot and remove it from the registry."""
    adapter = _get_or_404(robot_id)
    await adapter.disconnect()
    registry.deregister(robot_id)
    return CommandResponse.ok(robot_id, f"Robot '{robot_id}' disconnected successfully")


# ── POST /v1/robots/{robot_id}/move ──────────────────────────────────────────

@router.post("/{robot_id}/move", response_model=CommandResponse, summary="Move a robot")
async def move_robot(robot_id: str, cmd: MoveCommand):
    """
    Send a normalised movement command.

    - `x` = forward/backward (metres). Positive = forward.
    - `y` = left/right (metres). Positive = left.
    - `z` = up/down (for drones/arms).
    - `speed` = fraction of max speed, 0.0–1.0.
    - `duration_ms` = optional auto-stop after N milliseconds.

    The adapter translates this into the robot's native protocol automatically.
    """
    adapter = _get_or_404(robot_id)
    return await adapter.move(cmd)


# ── POST /v1/robots/{robot_id}/stop ──────────────────────────────────────────

@router.post("/{robot_id}/stop", response_model=CommandResponse, summary="Stop a robot")
async def stop_robot(robot_id: str, cmd: StopCommand = StopCommand()):
    """
    Stop a robot.

    - `emergency: false` (default) = graceful deceleration (~500ms).
    - `emergency: true` = immediate hardware-level halt. Use for safety scenarios.
    """
    adapter = _get_or_404(robot_id)
    return await adapter.stop(cmd)


# ── GET /v1/robots/{robot_id}/sense ──────────────────────────────────────────

@router.get("/{robot_id}/sense", response_model=TelemetrySnapshot, summary="Get robot sensor snapshot")
async def sense_robot(robot_id: str):
    """
    Poll the robot's current sensor state — position, battery, velocity, joint angles.

    For a live stream, use the WebSocket endpoint at `/v1/telemetry/{robot_id}/stream`.
    """
    adapter = _get_or_404(robot_id)
    try:
        return await adapter.get_telemetry()
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))


# ── GET /v1/robots/{robot_id}/status ─────────────────────────────────────────

@router.get("/{robot_id}/status", response_model=RobotInfo, summary="Get robot connection info")
async def robot_status(robot_id: str):
    """Return connection metadata and current status for a robot."""
    info = registry.get_info(robot_id)
    if not info:
        raise HTTPException(status_code=404, detail=f"Robot '{robot_id}' not found")
    return info


# ── GET /v1/robots ────────────────────────────────────────────────────────────

@router.get("/", response_model=list[RobotInfo], summary="List all connected robots")
async def list_robots():
    """Return all robots currently registered with this RoboAPI instance."""
    return registry.list_robots()


# ── Helper ────────────────────────────────────────────────────────────────────

def _get_or_404(robot_id: str):
    adapter = registry.get_adapter(robot_id)
    if not adapter:
        raise HTTPException(status_code=404, detail=f"Robot '{robot_id}' not found. Connect it first via POST /v1/robots/connect")
    return adapter
