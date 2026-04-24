from abc import ABC, abstractmethod
from core.command import TelemetrySnapshot, MoveCommand, StopCommand, CommandResponse


class BaseAdapter(ABC):
    """
    Every robot brand adapter implements this interface.
    RoboAPI core only ever talks to this contract — never to brand SDKs directly.

    To add a new robot brand:
        1. Create adapters/your_brand_adapter.py
        2. Subclass BaseAdapter
        3. Implement all abstract methods
        4. Register in adapters/__init__.py
    """

    def __init__(self, robot_id: str, host: str | None, port: int | None):
        self.robot_id = robot_id
        self.host = host
        self.port = port

    @abstractmethod
    async def connect(self) -> bool:
        """
        Establish connection to the robot.
        Returns True on success, raises on failure.
        """
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        """Gracefully close the robot connection."""
        ...

    @abstractmethod
    async def move(self, cmd: MoveCommand) -> CommandResponse:
        """
        Send a normalised movement command to the robot.
        Adapter translates to hardware-specific format internally.
        """
        ...

    @abstractmethod
    async def stop(self, cmd: StopCommand) -> CommandResponse:
        """
        Stop the robot.
        emergency=True must trigger an immediate hardware-level halt.
        """
        ...

    @abstractmethod
    async def get_telemetry(self) -> TelemetrySnapshot:
        """
        Return a snapshot of current robot sensor state.
        Adapter normalises all hardware-specific data into TelemetrySnapshot.
        """
        ...

    @abstractmethod
    async def is_alive(self) -> bool:
        """Health check — is the robot still reachable?"""
        ...
