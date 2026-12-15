"""reBot B601-RS 대시보드 서버.  실행: ./run.sh  →  http://127.0.0.1:8000"""

from __future__ import annotations

import asyncio
import json
import math
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .dream_bridge import DreamBridge
from .robot import RobotError, RobotService
from .voice import Voice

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
    speeds: dict[int, float] | None = None  # 이번 이동에서만 쓰는 조인트별 deg/s
    clamp: bool = False


class Speed(BaseModel):
    speed: float


class Power(BaseModel):
    on: bool


class DreamStart(BaseModel):
    prompt: str
    mock: bool = False  # True 면 Dream-1 을 부르지 않고 가짜 응답으로 경로만 시험


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")  # 로봇 3D 모델(URDF, STL) 등


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


# ---- 음성 대화 (Codex CLI + 제스처) ----

voice = Voice(f"http://127.0.0.1:{os.environ.get('PORT', '8000')}")


class ChatIn(BaseModel):
    text: str


@app.get("/chat")
def chat_page():
    return FileResponse(ROOT / "static" / "chat.html")


@app.get("/api/chat/gestures")
def chat_gestures():
    return voice.gestures()


@app.post("/api/chat")
def chat(body: ChatIn):
    try:
        return voice.chat(body.text)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))


@app.post("/api/chat/reset")
def chat_reset():
    voice.reset()
    return {"ok": True}


@app.post("/api/chat/sim")
def chat_sim():
    """대화 화면용: 시뮬레이션 팔을 초기 자세로 켠다. 실물이 연결돼 있으면 건드리지 않는다."""
    st = robot.state()
    if st["connected"] and st["mode"] != "sim":
        raise HTTPException(400, "실물 로봇이 연결돼 있습니다. 대화 화면은 시뮬레이션에서만 팔을 움직입니다.")
    connect(Connect(mode="sim"))
    for _ in range(40):
        if robot.state()["status"] == "ready":
            break
        time.sleep(0.05)
    robot.enable()
    return robot.state()


@app.get("/api/config")
def config():
    return {"kinematics": robot.cfg["kinematics"], "tool": robot.cfg["tool"], "temp_warn_c": robot.cfg["control"]["temp_warn_c"]}


@app.get("/api/state")
def state():
    return robot.state()


@app.post("/api/connect")
def connect(body: Connect):
    robot.connect(body.mode)
    initial = ROOT / "config" / "initial_pose.json"
    if body.mode == "sim" and initial.exists():
        # 실물이 없을 때는 저장된 초기 자세에서 시작한다 (Dream-1 에 보내는 상태의 기준)
        robot.driver.pos = [math.radians(d) for d in json.loads(initial.read_text())]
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
    robot.move(body.targets, clamp=body.clamp, speeds=body.speeds)
    return robot.state()


@app.post("/api/zero/{index}")
def zero(index: int):
    """현재 위치를 조인트 index 의 영점으로 설정 (토크 OFF 에서만)."""
    robot.set_zero(index)
    return robot.state()


POSES = ("initial", "rest")  # initial = 작업 시작 자세, rest = 전원 없을 때의 기본(주차) 자세


def _pose_path(name: str) -> Path:
    if name not in POSES:
        raise HTTPException(404, f"자세 이름은 {POSES} 중 하나")
    return ROOT / "config" / f"{name}_pose.json"


def _load_pose(name: str) -> list[float]:
    path = _pose_path(name)
    if not path.exists():
        raise RobotError(f"저장된 {name} 자세가 없습니다.")
    return json.loads(path.read_text())


@app.get("/api/pose")
def pose_list():
    return {n: json.loads(_pose_path(n).read_text()) if _pose_path(n).exists() else None for n in POSES}


@app.post("/api/pose/{name}/save")
def pose_save(name: str):
    """현재 실측 자세를 저장."""
    path = _pose_path(name)
    pose = [j["pos"] for j in robot.state()["joints"]]
    if any(p is None for p in pose):
        raise RobotError("조인트 값을 읽을 수 없습니다.")
    pose = [round(max(j.min, min(j.max, p)), 1) for j, p in zip(robot.joints, pose)]
    path.write_text(json.dumps(pose))
    return {"pose": pose}


@app.post("/api/pose/{name}/go")
def pose_go(name: str):
    """저장된 자세로 이동 (속도 제한 적용)."""
    robot.move(dict(enumerate(_load_pose(name))))
    return robot.state()


@app.post("/api/park")
def park():
    """기본(rest) 자세로 이동한 뒤 도착하면 토크 OFF."""
    dream.running = False
    robot.park(_load_pose("rest"))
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
    dream.start(body.prompt, body.mock)
    return dream.status()


@app.get("/api/dream/debug")
def dream_debug():
    """Dream-1 에 마지막으로 보낸 입력(사진·상태·문장)과 받은 출력(관절 목표 48줄)."""
    return {**dream.status(), **dream.debug}


@app.post("/api/dream/stop")
def dream_stop():
    dream.stop()
    return dream.status()


@app.get("/api/camera/latest")
def camera_latest():
    """마지막으로 받은 카메라 사진. 끊긴 뒤의 옛 사진은 주지 않는다."""
    at, jpeg = getattr(app.state, "photo", (0, b""))
    if time.time() - at > 3:
        raise HTTPException(404, "카메라 사진이 없습니다. 카메라를 켜세요")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.post("/api/camera/{role}")
async def camera(role: str, request: Request):
    """카메라 프레임 입력 (본문 = JPEG 바이트). role 예: overhead, wrist_r"""
    jpeg = await request.body()
    app.state.photo = (time.time(), jpeg)
    dream.push_frame(role, jpeg)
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
