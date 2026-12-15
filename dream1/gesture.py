"""움직임을 그대로 받아 적어 하나의 제스처로 저장하고 다시 튼다. Dream-1 이 한 동작이든 코드가 한 동작이든 같다.

녹화: rec = Recorder(hz=20); 팔에 보낸 목표를 보낼 때마다 rec.add(목표); rec.save("gestures/apple.json", note="...")
재생: play(load("gestures/apple.json"), send, now)   send(목표) 는 한 줄을 팔에 보내는 함수, now 는 지금 관절값
제스처는 앞을 보지 않는다. 물건이 녹화 때와 같은 자리에 있을 때만 같은 결과가 난다.
"""
import json
import time
from pathlib import Path

import numpy as np


class Recorder:
    def __init__(self, hz):
        self.hz, self.rows = hz, []

    def add(self, target):
        self.rows.append(np.asarray(target, float).round(5).tolist())

    def save(self, path, note=""):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"hz": self.hz, "note": note, "rows": self.rows}, ensure_ascii=False))
        return path


def load(path):
    return json.loads(Path(path).read_text())


def play(gesture, send, now, max_step=0.03, realtime=True):
    """지금 자세에서 첫 줄까지 부드럽게 맞춘 뒤(한 줄에 max_step 이하) 녹화한 줄을 같은 빠르기로 보낸다."""
    rows = np.array(gesture["rows"])
    gap = rows[0] - np.asarray(now, float)
    n = int(np.ceil(1.875 * np.abs(gap).max() / max_step))  # 1.875: 아래 곡선에서 가장 빠른 순간의 배수
    s = np.arange(1, n + 1) / max(n, 1)
    ramp = [rows[0] - gap * (1 - k) for k in 10 * s**3 - 15 * s**4 + 6 * s**5]  # 천천히 출발해 천천히 멈춘다
    for row in [*ramp, *rows]:
        t = time.monotonic()
        send(row)
        if realtime:
            time.sleep(max(0, 1 / gesture["hz"] - (time.monotonic() - t)))
