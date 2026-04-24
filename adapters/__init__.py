from core.command import RobotBrand
from adapters.base import BaseAdapter
from adapters.sim_adapter import SimAdapter


def get_adapter(brand: RobotBrand, robot_id: str, host: str | None, port: int | None) -> BaseAdapter:
    """
    Adapter factory — returns the right adapter for a given robot brand.
    """
    match brand:
        case RobotBrand.SIMULATED:
            return SimAdapter(robot_id, host, port)
        case RobotBrand.ROS:
            from adapters.ros_adapter import RosAdapter
            return RosAdapter(
                robot_id=robot_id,
                host=host or "localhost",
                port=port or 9090,
            )
        case RobotBrand.BOSTON_DYNAMICS:
            raise NotImplementedError("Boston Dynamics adapter coming in Phase 2")
        case RobotBrand.UNIVERSAL_ROBOTS:
            raise NotImplementedError("Universal Robots adapter coming in Phase 2")
        case _:
            raise ValueError(f"Unknown robot brand: {brand}")
