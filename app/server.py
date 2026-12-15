"""reBot B601-RS 대시보드 서버.  실행: ./run.sh  →  http://127.0.0.1:8000"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel

from .dream_bridge import DreamBridge
from .robot import RobotError, RobotService

ROOT = Path(__file__).parent.parent
load_dotenv(ROOT / ".env")

robot = RobotService()
dream = DreamBridge(robot)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("ROBOT_MODE"):  # 예: ROBOT_MODE=sim ./run.sh
        robot.connect(os.environ["ROBOT_MODE"])
    yield
    dream.stop()
    robot.disconnect()  # 종료 시 토크 해제 + CAN 닫기


app = FastAPI(title="reBot B601-RS Dashboard", lifespan=lifespan)


@app.exception_handler(RobotError)
async def robot_error(_: Request, e: RobotError):
    from fastapi.responses import JSONResponse

    return JSONResponse({"detail": str(e)}, status_code=409)


class Connect(BaseModel):
    mode: str  # "sim" | "real"


class Enable(BaseModel):
    confirm_safe: bool = False  # 주변 안전을 확인했다는 명시적 플래그


class Move(BaseModel):
    targets: dict[int, float]  # {조인트 index(0~6): 각도(deg)}
    speed: float | None = None  # deg/s
    clamp: bool = False


class Speed(BaseModel):
    speed: float


class Power(BaseModel):
    on: bool


class DreamStart(BaseModel):
    prompt: str


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/config")
def config():
    return {"kinematics": robot.cfg["kinematics"], "tool": robot.cfg["tool"], "temp_warn_c": robot.cfg["control"]["temp_warn_c"]}


@app.get("/api/state")
def state():
    return robot.state()


@app.post("/api/connect")
def connect(body: Connect):
    robot.connect(body.mode)
    return robot.state()


@app.post("/api/disconnect")
def disconnect():
    dream.stop()
    robot.disconnect()
    return robot.state()


@app.post("/api/enable")
def enable(body: Enable):
    if not body.confirm_safe:
        raise HTTPException(400, "confirm_safe=true 가 필요합니다 (주변 안전 확인).")
    robot.enable()
    return robot.state()


@app.post("/api/disable")
def disable():
    dream.stop()
    robot.disable()
    return robot.state()


@app.post("/api/estop")
def estop():
    dream.running = False
    robot.estop()
    return robot.state()


@app.post("/api/hold")
def hold():
    dream.stop()
    return robot.state()


@app.post("/api/speed")
def speed(body: Speed):
    robot.set_speed(body.speed)
    return robot.state()


@app.post("/api/move")
def move(body: Move):
    if body.speed is not None:
        robot.set_speed(body.speed)
    robot.move(body.targets, clamp=body.clamp)
    return robot.state()


@app.post("/api/zero/{index}")
def zero(index: int):
    """현재 위치를 조인트 index 의 영점으로 설정 (토크 OFF 에서만)."""
    robot.set_zero(index)
    return robot.state()


INITIAL_PATH = ROOT / "config" / "initial_pose.json"


@app.get("/api/initial")
def initial_get():
    """저장된 초기 자세 (조인트별 deg). 없으면 null."""
    return {"pose": json.loads(INITIAL_PATH.read_text()) if INITIAL_PATH.exists() else None}


@app.post("/api/initial/save")
def initial_save():
    """현재 실측 자세를 초기 자세로 저장."""
    pose = [j["pos"] for j in robot.state()["joints"]]
    if any(p is None for p in pose):
        raise RobotError("조인트 값을 읽을 수 없습니다.")
    pose = [round(max(j.min, min(j.max, p)), 1) for j, p in zip(robot.joints, pose)]
    INITIAL_PATH.write_text(json.dumps(pose))
    return {"pose": pose}


@app.post("/api/initial/go")
def initial_go():
    """저장된 초기 자세로 이동 (속도 제한 적용)."""
    if not INITIAL_PATH.exists():
        raise RobotError("저장된 초기 자세가 없습니다.")
    robot.move(dict(enumerate(json.loads(INITIAL_PATH.read_text()))))
    return robot.state()


@app.post("/api/sim/power")
def sim_power(body: Power):
    if robot.mode != "sim":
        raise HTTPException(400, "시뮬레이션 모드에서만 사용합니다.")
    robot.driver.powered = body.on
    return robot.state()


# ---- Dream API / 카메라 ----


@app.get("/api/dream")
def dream_status():
    return dream.status()


@app.post("/api/dream/start")
def dream_start(body: DreamStart):
    dream.start(body.prompt)
    return dream.status()


@app.post("/api/dream/stop")
def dream_stop():
    dream.stop()
    return dream.status()


@app.post("/api/camera/{role}")
async def camera(role: str, request: Request):
    """카메라 프레임 입력 (본문 = JPEG 바이트). role 예: overhead, wrist_r"""
    dream.push_frame(role, await request.body())
    return {"ok": True}


# ---- WebSocket: 상태 20Hz 푸시 + 실시간 조그 수신 ----


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()

    async def push():
        while True:
            await sock.send_json(robot.state())
            await asyncio.sleep(0.05)

    task = asyncio.create_task(push())
    try:
        while True:
            msg = await sock.receive_json()
            try:
                if msg.get("type") == "jog":
                    robot.move({int(msg["joint"]): float(msg["deg"])}, clamp=True)
                elif msg.get("type") == "estop":
                    robot.estop()
            except (RobotError, KeyError, ValueError, IndexError):
                pass
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        if robot.enabled:
            robot.hold()  # 브라우저가 끊기면 그 자리에서 정지
