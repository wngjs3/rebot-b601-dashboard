"""로봇 제어 인터페이스 (RobotService).

대시보드(REST/WebSocket)와 Dream API 브리지가 모두 이 클래스 하나만 거친다.
조인트 한계·속도 제한·추종 오차 감시는 전부 여기서 적용되므로 어느 경로로
명령이 들어와도 같은 안전 규칙을 탄다. 외부 단위는 deg, 드라이버 단위는 rad.
"""

from __future__ import annotations

import math
import queue
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path

import yaml

CONFIG_PATH = Path(__file__).parent.parent / "config" / "robot.yaml"


@dataclass
class Joint:
    name: str
    motor_id: int
    model: str
    kp: float
    kd: float
    min: float
    max: float
    max_speed: float | None = None  # 이 조인트만의 속도 상한(deg/s). 없으면 전체 상한


class RobotError(Exception):
    pass


# --------------------------------------------------------------------------- drivers


class SimDriver:
    """하드웨어 없이 UI를 보기 위한 모의 드라이버."""

    def __init__(self, joints: list[Joint], host_id: int, channel: str):
        self.pos = [math.radians(max(j.min, min(j.max, 0.0))) for j in joints]
        self.vel = [0.0] * len(joints)
        self.cmd: list[float] | None = None
        self.powered = True
        self.enabled = False
        self._t = time.monotonic()

    def open(self): ...

    def probe(self) -> list[bool]:
        return [self.powered] * len(self.pos)

    def read(self) -> list[dict]:
        if not self.powered:
            self.enabled = False
            raise RobotError("모터 응답 없음 (시뮬레이션 전원 OFF)")
        now = time.monotonic()
        dt, self._t = now - self._t, now
        if self.enabled and self.cmd:
            a = min(1.0, dt * 20)
            for i, c in enumerate(self.cmd):
                new = self.pos[i] + (c - self.pos[i]) * a
                self.vel[i] = (new - self.pos[i]) / dt if dt > 0 else 0.0
                self.pos[i] = new
        else:
            self.vel = [0.0] * len(self.pos)
        return [{"pos": p, "vel": v, "torque": 0.0, "temp": 30.0} for p, v in zip(self.pos, self.vel)]

    def enable(self):
        self.enabled = True

    def disable(self):
        self.enabled, self.cmd = False, None

    def set_zero(self, index: int):
        self.pos[index] = 0.0

    def send(self, rad: list[float]):
        self.cmd = list(rad)

    def close(self): ...


class RobStrideDriver:
    """motorbridge SDK 로 RobStride 모터(RS06 x3, RS00 x4)를 CAN 1Mbps 로 제어.

    공식 LAN-GER/rebot_control 과 같은 호출 순서를 따른다:
    add_robstride_motor → ensure_mode(MIT) → enable_all → send_mit(pos, 0, kp, kd, 0)
    """

    MECH_POS = 0x7019  # RobStride mechPos 파라미터

    def __init__(self, joints: list[Joint], host_id: int, channel: str):
        self.joints, self.host_id, self.channel = joints, host_id, channel
        self.ctl = None
        self.motors = []
        self.enabled = False
        self._aux = [{"vel": None, "torque": None, "temp": None} for _ in joints]
        self._next_aux = 0.0

    def open(self):
        from motorbridge import Controller

        self.ctl = Controller(self.channel)
        self.motors = [self.ctl.add_robstride_motor(j.motor_id, self.host_id, j.model) for j in self.joints]

    def probe(self) -> list[bool]:
        out = []
        for m in self.motors:
            try:
                m.robstride_get_param_f32(self.MECH_POS, timeout_ms=60)
                out.append(True)
            except Exception:
                out.append(False)
        return out

    def _feedback(self):
        """MIT 피드백 프레임에서 속도/토크/온도를 갱신 (실패해도 무시)."""
        try:
            self.ctl.poll_feedback_once()
        except Exception:
            pass
        states = []
        for i, m in enumerate(self.motors):
            try:
                st = m.get_state()
            except Exception:
                st = None
            states.append(st)
            if st is not None:
                self._aux[i] = {"vel": st.vel, "torque": st.torq, "temp": st.t_mos}
        return states

    def read(self) -> list[dict]:
        states = [None] * len(self.motors)
        if self.enabled:
            states = self._feedback()  # MIT 명령마다 피드백 프레임이 온다
        elif time.monotonic() >= self._next_aux:
            self._next_aux = time.monotonic() + 1.0
            for m in self.motors:
                try:
                    m.request_feedback()
                except Exception:
                    pass
            self._feedback()
        out = []
        for i, m in enumerate(self.motors):
            st = states[i]
            pos = st.pos if st is not None else m.robstride_get_param_f32(self.MECH_POS, timeout_ms=100)
            out.append({"pos": float(pos), **self._aux[i]})
        return out

    def enable(self):
        from motorbridge import Mode

        for m in self.motors:
            m.ensure_mode(Mode.MIT, 1000)
            time.sleep(0.05)
        self.ctl.enable_all()
        time.sleep(0.3)
        self.enabled = True

    def disable(self):
        self.enabled = False
        if self.ctl is not None:
            self.ctl.disable_all()

    def set_zero(self, index: int):
        self.motors[index].set_zero_position()

    def send(self, rad: list[float]):
        for m, j, p in zip(self.motors, self.joints, rad):
            m.send_mit(float(p), 0.0, j.kp, j.kd, 0.0)

    def close(self):
        for fn in [self.disable, *[m.close for m in self.motors]]:
            try:
                fn()
            except Exception:
                pass
        for name in ("shutdown", "close"):
            try:
                getattr(self.ctl, name)()
            except Exception:
                pass
        self.ctl, self.motors = None, []


DRIVERS = {"sim": SimDriver, "real": RobStrideDriver}

# --------------------------------------------------------------------------- service


class RobotService:
    def __init__(self, config_path: Path = CONFIG_PATH):
        cfg = yaml.safe_load(config_path.read_text())
        self.cfg = cfg
        self.joints = [Joint(**j) for j in cfg["joints"]]
        c = cfg["control"]
        self.hz = float(c["hz"])
        self.max_speed = float(c["max_speed"])
        self.speed = float(c["default_speed"])
        self.follow_error = float(c["follow_error_deg"])
        self.limit_tol = float(c["limit_tolerance_deg"])
        n = len(self.joints)
        self.lock = threading.Lock()
        self.driver = None
        self.mode: str | None = None
        self.powered = False
        self.enabled = False
        self.limits_ok = True
        self.responding = [False] * n
        self.message = ""
        self.pos: list[float | None] = [None] * n
        self.aux = [{"vel": None, "torque": None, "temp": None} for _ in range(n)]
        self.target = [0.0] * n
        self.cmd = [0.0] * n
        self.joint_speed: dict[int, float] = {}  # 이번 이동에서만 쓰는 조인트별 속도
        self.loop_hz = 0.0
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._run = False
        self._estop = threading.Event()
        self._park = False  # 목표 도달 후 토크 OFF 예약

    # ---- public API (스레드 안전) ----

    def connect(self, mode: str):
        if mode not in DRIVERS:
            raise RobotError(f"알 수 없는 모드: {mode}")
        self.disconnect()
        driver = DRIVERS[mode](self.joints, int(self.cfg["can"]["host_id"]), self.cfg["can"]["channel"])
        try:
            driver.open()
        except Exception as e:
            raise RobotError(f"CAN 연결 실패: {e}") from e
        self.driver, self.mode = driver, mode
        self.powered = self.enabled = False
        self.message = ""
        self._estop.clear()
        self._run = True
        self._thread = threading.Thread(target=self._loop, name="robot-loop", daemon=True)
        self._thread.start()

    def disconnect(self):
        if self._thread is None:
            return
        self._run = False
        self._thread.join(timeout=5)
        self._thread = None
        try:
            self.driver.close()
        finally:
            self.driver, self.mode = None, None
            self.powered = self.enabled = False
            self.pos = [None] * len(self.joints)

    def enable(self):
        """토크 ON. 현재 실측 위치를 목표로 잡아 튀지 않게 한다."""
        self._call(self._do_enable)

    def disable(self):
        """토크 OFF (팔이 중력으로 내려갈 수 있음)."""
        self._call(self._do_disable)

    def set_zero(self, index: int):
        """현재 위치를 해당 조인트의 영점(0°)으로 설정. 토크 OFF 에서만 허용."""
        def do():
            if self.enabled:
                raise RobotError("토크가 켜져 있으면 영점을 바꿀 수 없습니다.")
            if not self.powered:
                raise RobotError("모터가 응답하지 않습니다.")
            self.driver.set_zero(index)
            self.message = f"{self.joints[index].name} 영점 설정"
        self._call(do)

    def estop(self):
        """비상 정지: 즉시 명령 송신을 멈추고 토크를 해제한다."""
        self._estop.set()
        self.message = "비상 정지: 토크 해제됨"

    def park(self, pose: list[float]):
        """기본 자세로 이동한 뒤, 도착하면 토크를 끈다. move/hold 가 들어오면 취소된다."""
        self.move(dict(enumerate(pose)))
        self._park = True
        self.message = "기본 자세로 복귀 중 → 도착하면 토크 OFF"

    def hold(self):
        """현재 명령 위치에서 정지 (토크 유지)."""
        self._park = False
        with self.lock:
            self.target = list(self.cmd)

    def set_speed(self, deg_s: float):
        self.speed = max(1.0, min(self.max_speed, float(deg_s)))

    def move(self, targets: dict[int, float], *, clamp: bool = False, speeds: dict[int, float] | None = None):
        """조인트 목표(deg) 설정. targets = {조인트 index: 각도}.

        clamp=False(목표값 이동)면 한계를 벗어난 값은 거부하고,
        clamp=True(실시간 조그/외부 정책)면 한계로 잘라서 적용한다.
        speeds = {조인트 index: deg/s} 는 이번 이동에서만 그 조인트에 전체 속도 대신 쓴다(조인트 상한까지).
        실제 이동은 제어 루프가 속도 제한을 걸어 수행한다.
        """
        if not self.enabled:
            raise RobotError("토크가 꺼져 있습니다. 먼저 토크 ON 하세요.")
        self._park = False
        new = {}
        for i, deg in targets.items():
            j = self.joints[int(i)]
            deg = float(deg)
            if not math.isfinite(deg):
                raise RobotError(f"{j.name}: 잘못된 값")
            if not (j.min <= deg <= j.max):
                if not clamp:
                    raise RobotError(f"{j.name}: {deg:.1f}° 는 한계 [{j.min}, {j.max}] 밖입니다.")
                deg = max(j.min, min(j.max, deg))
            new[int(i)] = deg
        fast = {}
        for i, v in (speeds or {}).items():
            i, v = int(i), float(v)
            if not 0 <= i < len(self.joints) or not math.isfinite(v):
                raise RobotError("잘못된 조인트 속도")
            fast[i] = max(1.0, min(self.joints[i].max_speed or self.max_speed, v))
        with self.lock:
            self.joint_speed = fast
            for i, deg in new.items():
                self.target[i] = deg

    def state(self) -> dict:
        if self.driver is None:
            status = "disconnected"
        elif not self.powered:
            status = "waiting_power"
        elif self.enabled:
            status = "enabled"
        else:
            status = "ready"
        with self.lock:
            joints = [
                {
                    "name": j.name, "motor_id": j.motor_id, "model": j.model, "min": j.min, "max": j.max,
                    "max_speed": j.max_speed or self.max_speed,
                    "pos": self.pos[i], "target": self.target[i], "cmd": self.cmd[i],
                    "responding": self.responding[i], **self.aux[i],
                }
                for i, j in enumerate(self.joints)
            ]
            moving = self.enabled and any(abs(t - c) > 0.05 for t, c in zip(self.target, self.cmd))
        return {
            "status": status, "mode": self.mode, "connected": self.driver is not None,
            "powered": self.powered, "enabled": self.enabled, "moving": moving,
            "limits_ok": self.limits_ok, "message": self.message,
            "speed": self.speed, "max_speed": self.max_speed, "loop_hz": round(self.loop_hz, 1),
            "joints": joints,
        }

    # ---- 제어 루프 스레드 (CAN I/O 는 전부 여기서만) ----

    def _call(self, fn):
        if self._thread is None:
            raise RobotError("연결되어 있지 않습니다.")
        fut: Future = Future()
        self._q.put((fn, fut))
        return fut.result(timeout=15)

    def _do_enable(self):
        if not self.powered or any(p is None for p in self.pos):
            raise RobotError("모터가 응답하지 않습니다 (전원 공급 대기).")
        if not self.limits_ok:
            raise RobotError("현재 자세가 설정된 조인트 한계를 벗어나 있어 토크 ON 을 막았습니다. config/robot.yaml 의 한계/방향을 확인하세요.")
        self._estop.clear()
        self.driver.enable()
        deg = [math.degrees(d["pos"]) for d in self.driver.read()]
        hold = [max(j.min, min(j.max, d)) for j, d in zip(self.joints, deg)]  # 허용 오차만큼 밖이면 한계로
        with self.lock:
            self.pos = deg
            self.target, self.cmd = list(hold), list(hold)
        self.enabled = True
        self.message = "토크 ON"

    def _do_disable(self):
        self._park = False
        self.enabled = False
        self.driver.disable()
        self.message = "토크 OFF"

    def _loop(self):
        dt = 1.0 / self.hz
        next_probe, last = 0.0, time.monotonic()
        while self._run:
            t0 = time.monotonic()
            self.loop_hz = 0.9 * self.loop_hz + 0.1 / max(t0 - last, 1e-6)
            step_dt, last = min(t0 - last, 0.1), t0
            if self._estop.is_set() and self.enabled:
                self.enabled = False
                try:
                    self.driver.disable()
                except Exception as e:
                    self.message = f"비상 정지 중 토크 해제 실패: {e}"
            while True:
                try:
                    fn, fut = self._q.get_nowait()
                except queue.Empty:
                    break
                try:
                    fut.set_result(fn())
                except Exception as e:
                    fut.set_exception(e if isinstance(e, RobotError) else RobotError(str(e)))
            try:
                if not self.powered:
                    if t0 >= next_probe:
                        next_probe = t0 + 1.0
                        self.responding = self.driver.probe()
                        if all(self.responding):
                            self._on_power()
                        elif any(self.responding):
                            missing = [j.name for j, ok in zip(self.joints, self.responding) if not ok]
                            self.message = f"일부 모터 무응답: {', '.join(missing)}"
                else:
                    self._tick(step_dt)
            except Exception as e:
                was_enabled = self.enabled
                self.powered = self.enabled = False
                self.responding = [False] * len(self.joints)
                self.message = f"모터 통신 끊김: {e}"
                if was_enabled:
                    try:
                        self.driver.disable()
                    except Exception:
                        pass
            time.sleep(max(0.0, dt - (time.monotonic() - t0)))

    def _on_power(self):
        deg = [math.degrees(d["pos"]) for d in self.driver.read()]
        bad = [
            f"{j.name}={d:.1f}°" for j, d in zip(self.joints, deg)
            if not (j.min - self.limit_tol <= d <= j.max + self.limit_tol)
        ]
        with self.lock:
            self.pos = deg
            self.target, self.cmd = list(deg), list(deg)
        self.limits_ok = not bad
        self.powered = True
        self.message = ("한계 밖 조인트: " + ", ".join(bad)) if bad else "모터 응답 확인"

    def _tick(self, dt: float):
        data = self.driver.read()
        deg = [math.degrees(d["pos"]) for d in data]
        with self.lock:
            self.pos = deg
            self.aux = [{k: d.get(k) for k in ("vel", "torque", "temp")} for d in data]
            if not self.enabled:
                self.target, self.cmd = list(deg), list(deg)
                # 손으로 자세를 고치면 한계 차단이 바로 풀리도록 매 틱 다시 판정
                bad = [
                    f"{j.name}={d:.1f}°" for j, d in zip(self.joints, deg)
                    if not (j.min - self.limit_tol <= d <= j.max + self.limit_tol)
                ]
                if bad or not self.limits_ok:
                    self.message = ("한계 밖 조인트: " + ", ".join(bad)) if bad else "모터 응답 확인"
                self.limits_ok = not bad
                return
            for i, j in enumerate(self.joints):
                if abs(self.cmd[i] - deg[i]) > self.follow_error:
                    # 충돌/과부하 의심: 전 조인트를 현재 위치에서 멈춘다
                    self.target, self.cmd = list(deg), list(deg)
                    self.message = f"{j.name} 추종 오차 초과 → 현재 위치에서 정지"
                    break
                step = self.joint_speed.get(i, self.speed) * dt
                d = max(-step, min(step, self.target[i] - self.cmd[i]))
                self.cmd[i] = max(j.min, min(j.max, self.cmd[i] + d))
            cmd = [math.radians(c) for c in self.cmd]
            arrived = all(abs(t - c) < 0.05 for t, c in zip(self.target, self.cmd)) and all(
                abs(t - p) < 3.0 for t, p in zip(self.target, deg)
            )
        self.driver.send(cmd)
        if self._park and arrived:
            self._park = False
            self._do_disable()
            self.message = "기본 자세 도착 → 토크 OFF"
