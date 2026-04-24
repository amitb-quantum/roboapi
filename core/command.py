from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from enum import Enum
import uuid
import time


class RobotStatus(str, Enum):
    CONNECTED    = "connected"
    DISCONNECTED = "disconnected"
    BUSY         = "busy"
    ERROR        = "error"
    IDLE         = "idle"


class RobotBrand(str, Enum):
    SIMULATED        = "simulated"
    ROS              = "ros"
    BOSTON_DYNAMICS  = "boston_dynamics"
    UNIVERSAL_ROBOTS = "universal_robots"
    CUSTOM           = "custom"


# ── Requests ──────────────────────────────────────────────────────────────────

class ConnectRequest(BaseModel):
    robot_id:    str        = Field(...,  example="spot-01",     description="Your chosen robot identifier")
    brand:       RobotBrand = Field(RobotBrand.SIMULATED,        description="Robot brand / adapter to use")
    host:        Optional[str] = Field(None, example="192.168.1.100", description="Robot IP (not needed for sim)")
    port:        Optional[int] = Field(None, example=9090,       description="Robot port (not needed for sim)")
    api_key:     Optional[str] = Field(None,                     description="Your RoboAPI key (future auth)")
    metadata:    Dict[str, Any] = Field(default_factory=dict,    description="Optional tags / labels")


class MoveCommand(BaseModel):
    x:     float = Field(0.0,  description="Forward/backward in metres. Positive = forward.")
    y:     float = Field(0.0,  description="Left/right in metres. Positive = left.")
    z:     float = Field(0.0,  description="Up/down (for drones / arms). Metres.")
    speed: float = Field(0.5,  ge=0.0, le=1.0, description="Speed 0.0–1.0 (fraction of max)")
    duration_ms: Optional[int] = Field(None,   description="How long to move in ms. None = until stop().")


class StopCommand(BaseModel):
    emergency: bool = Field(False, description="True = immediate hardware halt. False = graceful deceleration.")


# ── Responses ─────────────────────────────────────────────────────────────────

class CommandResponse(BaseModel):
    command_id: str
    robot_id:   str
    status:     str
    message:    str
    timestamp:  float

    @classmethod
    def ok(cls, robot_id: str, message: str = "Command accepted") -> "CommandResponse":
        return cls(
            command_id=str(uuid.uuid4()),
            robot_id=robot_id,
            status="ok",
            message=message,
            timestamp=time.time(),
        )

    @classmethod
    def error(cls, robot_id: str, message: str) -> "CommandResponse":
        return cls(
            command_id=str(uuid.uuid4()),
            robot_id=robot_id,
            status="error",
            message=message,
            timestamp=time.time(),
        )


class TelemetrySnapshot(BaseModel):
    robot_id:   str
    timestamp:  float
    battery_pct: float                      = Field(..., ge=0.0, le=100.0)
    position:   Dict[str, float]            # { x, y, z }
    orientation: Dict[str, float]           # { roll, pitch, yaw } in degrees
    velocity:   Dict[str, float]            # { vx, vy, vz } m/s
    joint_states: Dict[str, float]          # joint_name → angle (degrees)
    status:     RobotStatus
    error_code: Optional[str] = None
    extras:     Dict[str, Any] = Field(default_factory=dict)


class RobotInfo(BaseModel):
    robot_id:    str
    brand:       RobotBrand
    status:      RobotStatus
    connected_at: float
    host:        Optional[str]
    port:        Optional[int]
    metadata:    Dict[str, Any]
    last_seen:   float
