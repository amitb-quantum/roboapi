"""
RoboAPI — starter test suite
Run with:  pytest tests/ -v
"""
import pytest
from httpx import AsyncClient, ASGITransport
from api.main import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture(autouse=True)
async def clean_registry():
    """Ensure a clean registry between every test."""
    from core.robot_registry import registry
    await registry.disconnect_all()
    yield
    await registry.disconnect_all()


# ── Health ────────────────────────────────────────────────────────────────────

async def test_root(client):
    r = await client.get("/")
    assert r.status_code == 200
    assert r.json()["name"] == "RoboAPI"


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


# ── Connect ───────────────────────────────────────────────────────────────────

async def test_connect_simulated(client):
    r = await client.post("/v1/robots/connect", json={"robot_id": "test-bot", "brand": "simulated"})
    assert r.status_code == 200
    data = r.json()
    assert data["robot_id"] == "test-bot"
    assert data["status"] == "connected"


async def test_connect_duplicate_rejected(client):
    payload = {"robot_id": "dup-bot", "brand": "simulated"}
    await client.post("/v1/robots/connect", json=payload)
    r = await client.post("/v1/robots/connect", json=payload)
    assert r.status_code == 409


async def test_connect_sim_failure(client):
    r = await client.post("/v1/robots/connect", json={
        "robot_id": "fail-bot", "brand": "simulated", "host": "fail"
    })
    assert r.status_code == 503


# ── Move & Stop ───────────────────────────────────────────────────────────────

async def test_move_robot(client):
    await client.post("/v1/robots/connect", json={"robot_id": "mover", "brand": "simulated"})
    r = await client.post("/v1/robots/mover/move", json={"x": 1.0, "y": 0.0, "speed": 0.5})
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_stop_robot(client):
    await client.post("/v1/robots/connect", json={"robot_id": "stopper", "brand": "simulated"})
    await client.post("/v1/robots/stopper/move", json={"x": 1.0, "speed": 0.8})
    r = await client.post("/v1/robots/stopper/stop", json={"emergency": False})
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


async def test_emergency_stop(client):
    await client.post("/v1/robots/connect", json={"robot_id": "estopper", "brand": "simulated"})
    r = await client.post("/v1/robots/estopper/stop", json={"emergency": True})
    assert r.status_code == 200
    assert "Emergency" in r.json()["message"]


async def test_move_unknown_robot(client):
    r = await client.post("/v1/robots/ghost/move", json={"x": 1.0})
    assert r.status_code == 404


# ── Sense ─────────────────────────────────────────────────────────────────────

async def test_sense_robot(client):
    await client.post("/v1/robots/connect", json={"robot_id": "sensor", "brand": "simulated"})
    r = await client.get("/v1/robots/sensor/sense")
    assert r.status_code == 200
    data = r.json()
    assert "battery_pct" in data
    assert "position" in data
    assert "velocity" in data
    assert data["robot_id"] == "sensor"


# ── Fleet ─────────────────────────────────────────────────────────────────────

async def test_fleet_list(client):
    for i in range(3):
        await client.post("/v1/robots/connect", json={"robot_id": f"fleet-{i}", "brand": "simulated"})
    r = await client.get("/v1/fleet/")
    assert r.status_code == 200
    assert len(r.json()) == 3


async def test_fleet_stop_all(client):
    for i in range(2):
        await client.post("/v1/robots/connect", json={"robot_id": f"fs-{i}", "brand": "simulated"})
    r = await client.post("/v1/fleet/stop-all")
    assert r.status_code == 200
    assert len(r.json()) == 2
    assert all(res["status"] == "ok" for res in r.json())


async def test_fleet_stop_empty(client):
    r = await client.post("/v1/fleet/stop-all")
    assert r.status_code == 404


# ── Disconnect ────────────────────────────────────────────────────────────────

async def test_disconnect(client):
    await client.post("/v1/robots/connect", json={"robot_id": "bye-bot", "brand": "simulated"})
    r = await client.delete("/v1/robots/bye-bot/disconnect")
    assert r.status_code == 200
    # Should be gone now
    r2 = await client.get("/v1/robots/bye-bot/status")
    assert r2.status_code == 404
