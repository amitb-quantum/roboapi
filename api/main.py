from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from api.v1 import robots, fleet, telemetry
from core.robot_registry import registry


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("🤖 RoboAPI v0.1.0 starting up...")
    yield
    print("🤖 RoboAPI shutting down. Disconnecting all robots...")
    await registry.disconnect_all()


app = FastAPI(
    title="RoboAPI",
    description="Universal Robot API Platform — connect any robot, any brand.",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(robots.router, prefix="/v1/robots", tags=["Robots"])
app.include_router(fleet.router,  prefix="/v1/fleet",  tags=["Fleet"])
app.include_router(telemetry.router, prefix="/v1/telemetry", tags=["Telemetry"])


@app.get("/", tags=["Health"])
async def root():
    return {
        "name": "RoboAPI",
        "version": "0.1.0",
        "status": "online",
        "docs": "/docs",
        "connected_robots": len(registry.list_robots()),
    }


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "ok"}
