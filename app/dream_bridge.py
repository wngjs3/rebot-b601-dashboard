"""Dream Labs Dream-1 → RobotService 브리지 (reBot B601-RS 한 팔, 카메라 한 대).

설정은 dream1/dream_brain.py 에서 검증한 방식 그대로다 (docs.dreamlabs.ai "On another arm"):
  - 팔은 오른팔 자리로 보낸다. 없는 왼팔은 고정 자세 + 집게 1(열림).
  - 카메라는 overhead 한 대. 없는 손목 카메라 두 개는 검은 화면.
  - 팔 파일 dream1/arm/rebot-rs.json (URDF + 손끝 점), head "eef" → 클라이언트가 역기구학으로
    관절 목표 48줄(q_r_chunk: 관절 6개 rad + 집게 0~1)을 돌려준다.

돌려받은 줄은 RobotService.move(clamp=True) 로 초당 20줄씩 보낸다. 즉 대시보드와 같은
조인트 한계·속도 제한을 탄다 (Dream 쪽은 한계를 걸어 주지 않는다).

디버깅용으로 마지막에 보낸 입력(사진, 상태, 문장)과 받은 출력(48줄, 응답 시간)을 보관한다.
키는 .env 의 DREAM_API_KEY 또는 ~/.dreamlabs/credentials 에서 읽는다. 코드에 넣지 않는다.
"""

from __future__ import annotations

import base64
import io
import math
import os
import threading
import time
from pathlib import Path

from .robot import RobotError, RobotService

ROOT = Path(__file__).parent.parent
ARM_FILE = ROOT / "dream1" / "arm" / "rebot-rs.json"
CHECKPOINT = os.environ.get("DREAM_CHECKPOINT", "dreamlabs/dream-1-beta")
ROLES = ("overhead", "wrist_l", "wrist_r")
FRAME_SIZE = (320, 176)  # 모델이 보는 크기 (w, h), 16:9
FRAME_S = 0.2  # 모델이 보는 사진 간격 (5 fps, 최근 9장)
ROW_HZ = 20  # 돌려받은 줄을 실행하는 속도
EXEC_ROWS = 30  # 한 청크에서 실행하고 다시 묻는 줄 수 (문서 기본 execution_horizon)
STALE_S = 1.0  # 카메라 프레임이 이보다 오래되면 묻지 않고 멈춘다


def _embodiment() -> dict:
    parts, n = {}, 0
    for side in ("right", "left"):
        for name, w in (("arm", 6), ("grip", 1), ("eef_xyz", 3), ("eef_rot6", 6)):
            parts[f"{side}_{name}"] = [n, n + w]
            n += w
    return {"state": parts, "action": parts, "video": {r: f"observation.images.{r}" for r in ROLES}}


def _jpeg_b64(img) -> str:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


class DreamBridge:
    def __init__(self, robot: RobotService):
        from PIL import Image

        self.robot = robot
        self.black = _jpeg_b64(Image.new("RGB", FRAME_SIZE))
        self.frame: tuple[float, str] | None = None  # (수신 시각, overhead base64 JPEG 320x176)
        self.running = False
        self.mock = False
        self.prompt = ""
        self.message = "대기"
        self.calls = 0
        self.debug: dict = {"input": None, "output": None, "history": []}
        self._thread: threading.Thread | None = None

    # ---- 카메라 입력 (대시보드의 브라우저 카메라나 다른 프로세스가 JPEG 를 밀어 넣는다) ----

    def push_frame(self, role: str, jpeg: bytes):
        from PIL import Image, ImageOps

        if role != "overhead":
            raise RobotError("지금은 overhead 카메라 한 대만 씁니다.")
        img = ImageOps.fit(Image.open(io.BytesIO(jpeg)).convert("RGB"), FRAME_SIZE)  # 16:9 가운데 자르기
        self.frame = (time.time(), _jpeg_b64(img))

    # ---- 상태 ----

    def has_key(self) -> bool:
        return bool(os.environ.get("DREAM_API_KEY")) or (Path.home() / ".dreamlabs/credentials").exists()

    def status(self) -> dict:
        return {
            "running": self.running, "mock": self.mock, "prompt": self.prompt, "message": self.message,
            "calls": self.calls, "has_key": self.has_key(), "checkpoint": CHECKPOINT,
            "arm_file": str(ARM_FILE.relative_to(ROOT)), "arm_file_ok": ARM_FILE.exists(),
            "frame_age": None if self.frame is None else round(time.time() - self.frame[0], 2),
        }

    def start(self, prompt: str, mock: bool = False):
        if self.running:
            raise RobotError("Dream 정책이 이미 실행 중입니다.")
        if not prompt.strip():
            raise RobotError("작업 지시문을 입력하세요.")
        if not mock and not self.has_key():
            raise RobotError("DREAM_API_KEY 가 없습니다. .env 에 넣거나 ~/.dreamlabs/credentials 를 만드세요.")
        if self.frame is None or time.time() - self.frame[0] > STALE_S:
            raise RobotError("카메라 프레임이 들어오지 않습니다. 대시보드에서 카메라를 먼저 켜세요.")
        if not self.robot.enabled:
            raise RobotError("토크가 꺼져 있습니다. 먼저 연결하고 토크 ON 하세요 (실물이 없으면 시뮬레이션).")
        self.prompt, self.mock, self.running, self.calls = prompt.strip(), mock, True, 0
        self.debug = {"input": None, "output": None, "history": []}
        self._thread = threading.Thread(target=self._run, name="dream-bridge", daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        self.robot.hold()

    # ---- 실행 루프 ----

    def _state(self):
        """Dream 에 보낼 상태: 관절 6개(rad), 집게(0 닫힘 ~ 1 열림)."""
        st = self.robot.state()["joints"]
        g = st[6]
        grip = max(0.0, min(1.0, (g["pos"] - g["min"]) / (g["max"] - g["min"])))
        return [math.radians(j["pos"]) for j in st[:6]], grip

    def _see(self, client, t: float):
        q, grip = self._state()
        age = time.time() - self.frame[0]
        frames = {"video.overhead": self.frame[1], "video.wrist_l": self.black, "video.wrist_r": self.black}
        obs = {
            "prompt": self.prompt, "state.right_arm": q, "state.right_grip": [grip],
            "state.left_arm": [0.0] * 6, "state.left_grip": [1.0],
        }
        if client is not None:
            client.set_observation(frames, obs, timestamp=t)
        self.debug["input"] = {
            "t": round(t, 2), "frame_age": round(age, 2), "overhead_jpeg": self.frame[1],
            "prompt": self.prompt, "state": {k: v for k, v in obs.items() if k != "prompt"},
            "wrist": "검은 화면 (카메라 없음)",
        }
        return q, grip, age

    def _mock_rows(self, q, grip):
        """키 없이 화면·제어 경로를 시험하기 위한 가짜 응답: 현재 자세 주변의 작은 흔들림."""
        rows = []
        for i in range(48):
            s = 0.15 * math.sin(2 * math.pi * i / 48)
            rows.append([q[0] + s, q[1], q[2], q[3], q[4] + s, q[5], grip])
        time.sleep(0.4)
        return rows

    def _ask(self, client, q, grip):
        import dream

        t0 = time.time()
        if client is None:
            rows, extra = self._mock_rows(q, grip), {}
        else:
            action = client.get_action()
            rows = [[float(v) for v in row] for row in action["q_r_chunk"]]
            per_key = action.get("per_key") or {}
            xyz = per_key.get("action.right_eef_xyz")
            extra = {"eef_xyz_first": None if xyz is None else [round(float(v), 4) for v in xyz[0]],
                     "eef_xyz_last": None if xyz is None else [round(float(v), 4) for v in xyz[-1]]}
        if not rows or any(len(r) != 7 or not all(math.isfinite(v) for v in r) for r in rows):
            raise ValueError("쓸 수 없는 응답 (q_r_chunk 형식 오류)")
        self.calls += 1
        out = {"call": self.calls, "latency_ms": round((time.time() - t0) * 1000), "rows": rows,
               "mock": client is None, **extra}
        self.debug["output"] = out
        self.debug["history"] = (self.debug["history"] + [
            {"call": self.calls, "latency_ms": out["latency_ms"], "first": rows[0], "last": rows[-1]}])[-20:]
        return rows

    def _run(self):
        client = None
        try:
            if not self.mock:
                import dream

                client = dream.DreamClient(api_key=os.environ.get("DREAM_API_KEY") or None)
                client.policy({"checkpoint": CHECKPOINT, "embodiment": _embodiment(),
                               "ik": {"arm": str(ARM_FILE), "head": "eef"}})
                client.reset_episode()
            g = self.robot.joints[6]
            t0 = time.monotonic()
            # 첫 물음 전에 사진 창을 조금 채운다
            for _ in range(3):
                self._see(client, time.monotonic() - t0)
                time.sleep(FRAME_S)
            while self.running and self.robot.enabled:
                q, grip, age = self._see(client, time.monotonic() - t0)
                if age > STALE_S:
                    self.message = f"카메라 프레임이 {age:.1f}초 전 것 — 멈추고 기다리는 중"
                    self.robot.hold()
                    time.sleep(FRAME_S)
                    continue
                try:
                    rows = self._ask(client, q, grip)
                except Exception as e:
                    if getattr(e, "retryable", False):
                        wait = getattr(e, "retry_after_s", None) or 1.0
                        self.message = f"재시도 대기 {wait:.0f}초: {getattr(e, 'reason', e)}"
                        self.robot.hold()
                        time.sleep(min(wait, 30))
                        continue
                    raise
                self.message = "실행 중" + (" (모의 응답)" if self.mock else "")
                for n, row in enumerate(rows[:EXEC_ROWS]):
                    if not (self.running and self.robot.enabled):
                        break
                    if time.time() - self.frame[0] > STALE_S:  # 카메라가 끊기면 줄 실행도 바로 멈춘다
                        self.robot.hold()
                        break
                    targets = {i: math.degrees(row[i]) for i in range(6)}
                    targets[6] = g.min + max(0.0, min(1.0, row[6])) * (g.max - g.min)
                    self.robot.move(targets, clamp=True)
                    if n % int(ROW_HZ * FRAME_S) == 0:
                        self._see(client, time.monotonic() - t0)
                    time.sleep(1.0 / ROW_HZ)
            self.message = "정지됨"
        except Exception as e:
            self.message = f"오류: {type(e).__name__}: {str(e)[:300]}"
        finally:
            self.running = False
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            try:
                self.robot.hold()
            except Exception:
                pass
