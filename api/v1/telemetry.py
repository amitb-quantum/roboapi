from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from core.robot_registry import registry
import asyncio
import json

router = APIRouter()


@router.websocket("/{robot_id}/stream")
async def telemetry_stream(
    robot_id: str,
    websocket: WebSocket,
    hz: float = Query(default=2.0, ge=0.1, le=10.0, description="Poll frequency in Hz (0.1–10)")
):
    """
    WebSocket stream of real-time telemetry from a connected robot.

    Connect to:  ws://localhost:8000/v1/telemetry/{robot_id}/stream?hz=5

    Each message is a JSON TelemetrySnapshot.
    The stream closes automatically if the robot disconnects.

    hz parameter controls update frequency — default 2Hz, max 10Hz.
    """
    await websocket.accept()

    if not registry.is_connected(robot_id):
        await websocket.send_json({"error": f"Robot '{robot_id}' not connected"})
        await websocket.close(code=1008)
        return

    adapter = registry.get_adapter(robot_id)
    interval = 1.0 / hz
    print(f"  📡 Telemetry stream started: {robot_id} @ {hz}Hz")

    try:
        while True:
            if not registry.is_connected(robot_id):
                await websocket.send_json({"error": f"Robot '{robot_id}' disconnected"})
                break

            try:
                snapshot = await adapter.get_telemetry()
                registry.touch(robot_id)
                await websocket.send_text(snapshot.model_dump_json())
            except Exception as e:
                await websocket.send_json({"error": str(e)})
                break

            await asyncio.sleep(interval)

    except WebSocketDisconnect:
        print(f"  📡 Telemetry stream closed: {robot_id}")
