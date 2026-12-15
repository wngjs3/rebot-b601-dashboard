"""Dream-1 에게 묻고 reBot 관절 목표를 받는다. 팔 하나(오른팔 자리), 탑뷰 한 대.

설명서(docs.dreamlabs.ai, On another arm)의 규칙: 없는 왼팔은 고정 자세와 집게 1, 없는 손목 카메라는 검은 화면.
팔 파일은 dreamcli tcp 가 만든 것(손끝 점이 들어 있다). 키는 라이브러리가 ~/.dreamlabs/credentials 에서 읽는다.
"""
import base64
from pathlib import Path

import cv2
import dream
import numpy as np

ARM_FILE = Path(__file__).resolve().parent / "arm/rebot-rs.json"
ROLES = ("overhead", "wrist_l", "wrist_r")
FRAME_S, FRAMES = 0.2, 9  # 모델이 보는 사진 간격과 장수
ROW_HZ = 20


def _embodiment():
    parts, n = {}, 0
    for side in ("right", "left"):
        for name, w in (("arm", 6), ("grip", 1), ("eef_xyz", 3), ("eef_rot6", 6)):
            parts[f"{side}_{name}"] = [n, n + w]
            n += w
    return {"state": parts, "action": parts, "video": {r: f"observation.images.{r}" for r in ROLES}}


def jpeg(bgr):
    ok, buf = cv2.imencode(".jpg", cv2.resize(bgr, (320, 176), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise RuntimeError("사진을 JPEG 로 바꾸지 못했습니다")
    return base64.b64encode(buf.tobytes()).decode()


class DreamBrain:
    def __init__(self, task, arm_file=ARM_FILE, checkpoint="dreamlabs/dream-1-beta"):
        self.task = task
        self.black = jpeg(np.zeros((176, 320, 3), np.uint8))
        self.client = dream.DreamClient()
        self.client.policy({"checkpoint": checkpoint, "embodiment": _embodiment(),
                            "ik": {"arm": str(arm_file), "head": "eef"}})

    def see(self, top_bgr, q, grip, t):
        """0.2초마다 부른다. top_bgr: 16:9 탑뷰(팔 받침이 사진 아래쪽), q: 관절 6개 rad, grip: 0 닫힘 ~ 1 열림, t: 초."""
        self.client.set_observation(
            {"video.overhead": jpeg(top_bgr), "video.wrist_l": self.black, "video.wrist_r": self.black},
            {"prompt": self.task, "state.right_arm": list(map(float, q)), "state.right_grip": [float(grip)],
             "state.left_arm": [0.0] * 6, "state.left_grip": [1.0]}, timestamp=t)

    def ask(self):
        """다음 동작. (줄 수, 7) 배열: 관절 6개 rad, 집게 0~1. 안 되면 dream.DreamError 를 그대로 낸다(팔은 멈춰 둔다)."""
        rows = np.asarray(self.client.get_action()["q_r_chunk"], float)
        if rows.ndim != 2 or rows.shape[1] != 7 or not np.isfinite(rows).all():
            raise ValueError(f"쓸 수 없는 답: {rows.shape}")
        return rows

    def close(self):
        self.client.close()
