"""시뮬레이션 팔을 rebot-b601-dashboard 와 같은 HTTP API 로 부를 수 있게 한다. 이 컴퓨터 안에서만 열린다(127.0.0.1).

같은 이름과 뜻으로 답하는 주소: GET /api/state, GET /api/pose, POST /api/move, POST /api/hold, POST /api/speed, /api/enable, /api/disable, /api/pose/initial/go
각도는 도, 관절 0~5 = J1~J6, 6 = 집게(0~345). 집게는 0 이 닫힘, 345 가 다 벌림이라고 보고 곧게 나눴다(실물에서 잰 값 아님).
HTTP 쪽은 목표만 바꾸고, 팔은 시뮬레이션 루프가 tick() 에서 속도 제한을 걸어 움직인다.
"""
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

from harness import arm_setup

GRIP_DEG, GRIP_M = 345.0, 0.05


class RobotApi:
    def __init__(self, arm, port):
        self.arm, self.lock = arm, threading.Lock()
        self.lo = np.r_[np.degrees(arm_setup.LO), 0.0]
        self.hi = np.r_[np.degrees(arm_setup.HI), GRIP_DEG]
        self.max_speed = math.degrees(arm_setup.MAX_SPEED)
        self.speed, self.message, self.busy = 20.0, "", False
        self.enabled = True  # 시뮬레이션에서는 표시만 바꾼다. 꺼도 팔이 떨어지지 않는다
        self.home = np.r_[np.degrees(arm_setup.pose("initial")), 0.0]
        self.target = self.cmd = self.pos = self._read()[0]
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a): ...

            def _answer(self, code, body):
                data = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/api/state":
                    self._answer(200, api.state())
                elif self.path == "/api/pose":
                    self._answer(200, {"initial": api.home.round(1).tolist(), "rest": np.r_[np.degrees(arm_setup.pose("rest")), 0.0].round(1).tolist()})
                else:
                    self._answer(404, {"detail": "시뮬레이션에는 없는 주소입니다"})

            def do_POST(self):
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    api.post(self.path, body)
                    self._answer(200, api.state())
                except LookupError as e:
                    self._answer(404, {"detail": str(e)})
                except (ValueError, TypeError, KeyError) as e:
                    self._answer(409, {"detail": str(e)})

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _read(self):
        a = self.arm
        cmd = np.r_[np.degrees(a.q_cmd[:6]), a.q_cmd[6] / GRIP_M * GRIP_DEG]
        q = a.d.qpos[a.qadr]
        return cmd, np.r_[np.degrees(q[:6]), q[6] / GRIP_M * GRIP_DEG]

    def state(self):
        with self.lock:
            names = ["J1", "J2", "J3", "J4", "J5", "J6", "Gripper"]
            return {"status": "enabled" if self.enabled else "ready", "mode": "sim", "connected": True, "powered": True, "enabled": self.enabled, "limits_ok": True,
                    "moving": bool(self.busy or np.abs(self.target - self.cmd).max() > 0.05), "message": self.message,
                    "speed": self.speed, "max_speed": self.max_speed,
                    "joints": [{"name": n, "min": float(l), "max": float(h), "pos": float(p), "target": float(t), "cmd": float(c)}
                               for n, l, h, p, t, c in zip(names, self.lo, self.hi, self.pos, self.target, self.cmd)]}

    def post(self, path, body):
        with self.lock:
            if path == "/api/hold":
                self.target = self.cmd.copy()
                return
            if path in ("/api/enable", "/api/disable"):
                self.enabled, self.target = path == "/api/enable", self.cmd.copy()
                return
            if path not in ("/api/move", "/api/speed", "/api/pose/initial/go"):
                raise LookupError("시뮬레이션에는 없는 주소입니다")
            if body.get("speed") is not None:
                self.speed = max(1.0, min(self.max_speed, float(body["speed"])))
            if path == "/api/speed":
                return
            if not self.enabled:
                raise ValueError("토크가 꺼져 있습니다. 먼저 토크 ON 하세요.")
            if self.busy:
                raise ValueError("다른 명령을 하는 중입니다")
            new = self.target.copy()
            for i, v in (enumerate(self.home[:6]) if path.endswith("/go") else body["targets"].items()):
                i, v = int(i), float(v)
                if not 0 <= i <= 6 or not math.isfinite(v):
                    raise ValueError(f"잘못된 목표: {i} {v}")
                if not self.lo[i] - 1e-6 <= v <= self.hi[i] + 1e-6:
                    if not body.get("clamp"):
                        raise ValueError(f"관절 {i}: {v:.1f}도는 한계 [{self.lo[i]:.0f}, {self.hi[i]:.0f}] 밖입니다")
                    v = min(self.hi[i], max(self.lo[i], v))
                new[i] = v
            self.target, self.message = new, ""

    def tick(self, dt):
        """시뮬레이션 루프가 걸음마다 부른다. API 로 온 목표 쪽으로 속도 제한 안에서 한 걸음. 움직이는 중이면 True."""
        with self.lock:
            self.cmd, self.pos = self._read()
            gap = self.target - self.cmd
            if np.abs(gap).max() < 1e-4:
                return False
            lim = np.full(7, self.speed * dt)
            lim[6] = GRIP_DEG * 4 * dt  # 집게는 0.25초에 다 벌어진다고 둔다. 실물 대시보드는 집게도 팔 속도 제한을 받아 더 느리다
            c = self.cmd + np.clip(gap, -lim, lim)
            self.arm.q_cmd[:6], self.arm.q_cmd[6] = np.radians(c[:6]), c[6] / GRIP_DEG * GRIP_M
            return True

    def settle(self, message=None):
        """API 밖에서 팔을 움직였거나 막혀서 멈춘 뒤, 지금 자리를 목표로 삼는다."""
        with self.lock:
            self.cmd, self.pos = self._read()
            self.target = self.cmd.copy()
            if message is not None:
                self.message = message
