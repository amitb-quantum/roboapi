from fastapi import APIRouter, HTTPException
from core.command import MoveCommand, StopCommand, CommandResponse, RobotInfo
from core.robot_registry import registry
import asyncio

router = APIRouter()


@router.get("/", response_model=list[RobotInfo], summary="List all robots in fleet")
async def fleet_list():
    """Returns all connected robots — same as GET /v1/robots but scoped to fleet context."""
    return registry.list_robots()


@router.post("/stop-all", response_model=list[CommandResponse], summary="Emergency stop all robots")
async def fleet_stop_all():
    """Send an emergency stop to every connected robot simultaneously."""
    robots = registry.list_robots()
    if not robots:
        raise HTTPException(status_code=404, detail="No robots currently connected")

    cmd = StopCommand(emergency=True)
    tasks = [registry.get_adapter(r.robot_id).stop(cmd) for r in robots]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    responses = []
    for robot, result in zip(robots, results):
        if isinstance(result, Exception):
            responses.append(CommandResponse.error(robot.robot_id, str(result)))
        else:
            responses.append(result)
    return responses


@router.post("/broadcast/move", response_model=list[CommandResponse], summary="Move all robots")
async def fleet_move(cmd: MoveCommand):
    """Send the same move command to every connected robot simultaneously."""
    robots = registry.list_robots()
    if not robots:
        raise HTTPException(status_code=404, detail="No robots currently connected")

    tasks = [registry.get_adapter(r.robot_id).move(cmd) for r in robots]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    return [
        result if not isinstance(result, Exception)
        else CommandResponse.error(robots[i].robot_id, str(result))
        for i, result in enumerate(results)
    ]
