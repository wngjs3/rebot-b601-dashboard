"""Dream Labs Dream API(dreamlabs-client) → RobotService 브리지.

정책이 돌려주는 조인트 청크(q_r_chunk: 48행 x [조인트 6개 rad + 그리퍼 0~1])를
RobotService.move(clamp=True) 로 흘려보낸다. 즉 대시보드와 똑같은 한계/속도 제한을 탄다.
(Dream 문서: 모델·클라이언트는 조인트/속도를 제한하지 않으므로 호출 측이 제한해야 함)

필요한 것:
  - DREAM_API_KEY (.env)                      — 키는 코드에 넣지 않는다
  - config/dream_policy.json                  — client.policy(...) 에 그대로 넘길 dict
  - 카메라 프레임: POST /api/camera/{role}    — 다른 프로세스(Aria 등)가 JPEG 를 밀어 넣는다

⚠ 실제 API 키·카메라로 검증하지 못한 코드다. README 의 "Dream API" 절 참고.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import threading
import time
from pathlib import Path

from .robot import RobotError, RobotService

POLICY_PATH = Path(__file__).parent.parent / "config" / "dream_policy.json"
FRAME_SIZE = (320, 176)  # Dream 문서 권장 입력 크기 (w, h)
ACTION_HZ = 20
EXEC_ROWS = 30  # 한 청크에서 실행할 행 수 (문서 기본 execution_horizon)


class DreamBridge:
    def __init__(self, robot: RobotService):
        self.robot = robot
        self.frames: dict[str, tuple[float, str]] = {}  # role -> (수신 시각, base64 JPEG)
        self.running = False
        self.prompt = ""
        self.message = "대기"
        self.calls = 0
        self._thread: threading.Thread | None = None

    # ---- 카메라 입력 ----

    def push_frame(self, role: str, jpeg: bytes):
        from PIL import Image

        img = Image.open(io.BytesIO(jpeg)).convert("RGB").resize(FRAME_SIZE)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        self.frames[role] = (time.time(), base64.b64encode(buf.getvalue()).decode())

    # ---- 제어 ----

    def status(self) -> dict:
        now = time.time()
        return {
            "running": self.running, "prompt": self.prompt, "message": self.message, "calls": self.calls,
            "has_key": bool(os.environ.get("DREAM_API_KEY")) or Path.home().joinpath(".dreamlabs/credentials").exists(),
            "has_policy": POLICY_PATH.exists(),
            "cameras": {r: round(now - t, 1) for r, (t, _) in self.frames.items()},
        }

    def start(self, prompt: str):
        if self.running:
            raise RobotError("Dream 정책이 이미 실행 중입니다.")
        st = self.status()
        if not st["has_key"]:
            raise RobotError("DREAM_API_KEY 가 없습니다 (.env 에 설정).")
        if not st["has_policy"]:
            raise RobotError("config/dream_policy.json 이 없습니다 (dream_policy.example.json 참고).")
        if not self.frames:
            raise RobotError("카메라 프레임이 없습니다. POST /api/camera/{role} 로 JPEG 를 보내세요.")
        if not self.robot.enabled:
            raise RobotError("토크가 꺼져 있습니다. 먼저 토크 ON 하세요.")
        self.prompt, self.running = prompt, True
        self._thread = threading.Thread(target=self._run, name="dream-bridge", daemon=True)
        self._thread.start()

    def stop(self):
        self.running = False
        self.robot.hold()

    def _observe(self, client):
        st = self.robot.state()["joints"]
        arm = [math.radians(j["pos"]) for j in st[:6]]
        g = st[6]
        grip = (g["pos"] - g["min"]) / (g["max"] - g["min"])
        frames = {f"video.{role}": b64 for role, (_, b64) in self.frames.items()}
        obs = {"prompt": self.prompt, "state.right_arm": arm, "state.right_gripper": [max(0.0, min(1.0, grip))]}
        client.set_observation(frames, obs)

    def _run(self):
        import dream

        try:
            policy = json.loads(POLICY_PATH.read_text())
            with dream.DreamClient(api_key=os.environ.get("DREAM_API_KEY")) as client:
                client.policy(policy)
                client.reset_episode()
                g = self.robot.joints[6]
                while self.running and self.robot.enabled:
                    self._observe(client)
                    try:
                        action = client.get_action()
                    except dream.DreamServerError as e:
                        if getattr(e, "retryable", False):
                            self.message = f"재시도 대기: {getattr(e, 'reason', e)}"
                            time.sleep(getattr(e, "retry_after_s", None) or 1.0)
                            continue
                        raise
                    self.calls += 1
                    self.message = "실행 중"
                    for row in list(action["q_r_chunk"])[:EXEC_ROWS]:
                        if not (self.running and self.robot.enabled):
                            break
                        targets = {i: math.degrees(float(row[i])) for i in range(6)}
                        targets[6] = g.min + float(row[6]) * (g.max - g.min)
                        self.robot.move(targets, clamp=True)
                        self._observe(client)
                        time.sleep(1.0 / ACTION_HZ)
            self.message = "정지됨"
        except Exception as e:
            self.message = f"오류: {e}"
        finally:
            self.running = False
            self.robot.hold()
