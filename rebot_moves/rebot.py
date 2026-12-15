"""reBot 에게 제스처를 시킨다. 파이썬 3.9 이상, 설치할 것 없음. 이 파일과 moves.json 만 있으면 된다.

파이썬에서:
    from rebot import Robot
    robot = Robot("http://127.0.0.1:8000")
    robot.ready()          토크를 켜고 대기 자세로
    robot.gesture("nod")
    robot.off()            접은 자세로 돌아가 확인한 뒤 토크를 끈다
터미널에서:
    python3 rebot.py                     할 수 있는 제스처와 로봇 상태
    python3 rebot.py ready               켜기: 대기 자세로
    python3 rebot.py nod                 끄덕끄덕
    python3 rebot.py off                 끄기: 접고 나서 토크를 끈다
    python3 rebot.py nod --size 0.5 --pace 0.5 --url http://127.0.0.1:8001

로봇 쪽은 rebot-b601-dashboard(github.com/wngjs3/rebot-b601-dashboard)의 HTTP API 다. 같은 API 로 답하면 시뮬레이션이든 실물이든 상관없다.
쓰는 주소: GET /api/state, GET /api/pose, POST /api/move, /api/hold, /api/speed, /api/enable, /api/disable

지키는 것
- 토크는 ready 에서만 켠다. 실물이면 사람이 확인했을 때만이다. 끄는 것은 접은 자세에 있는 것을 실측으로 확인한 뒤에만 한다.
- 대기 자세가 아니면 시작하지 않는다. 관절 한계를 넘는 제스처도 시작 전에 거절한다.
- 도중에 누가 정지를 누르거나 다른 명령을 보내면 더 보내지 않고 손을 뗀다.
- 실물(mode 가 real)이면 사람이 확인했다는 표시(confirmed=True)가 있어야 하고, 따로 정하지 않으면 원래 크기, 0.9 빠르기로 한다.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PEAK = 54.0   # 도/초. 가장 빠른 순간. 대시보드 상한(60)의 90%. 상한이 더 높은 관절(J6)은 그 비율만큼 빨라진다
TICK = 0.05   # 초당 20번 보낸다
NEAR = 6.0    # 도. 이 안이면 그 자세에 있다고 본다. 실물은 팔 무게로 2~3도 처진다
SLOW = 20.0   # 도/초. 펴고 접을 때의 가장 빠른 순간
REAL_SIZE, REAL_PACE = float(os.environ.get("REBOT_SIZE", 1.0)), float(os.environ.get("REBOT_PACE", 0.9))  # 실물 기본 크기와 빠르기. 12/15 실물 측정: 원래 크기, 0.7 에서 명령 폭을 거의 다 따라왔고 최대 차이 8.3도
LAG = 15.0    # 도. 명령과 실제가 이만큼 벌어지면 걸린 것으로 보고 멈춘다
DEFAULT_URL = os.environ.get("REBOT_URL", "http://127.0.0.1:8000")


class RobotError(Exception):
    """시작하지 않았거나 도중에 손을 뗐다. 이유가 글로 들어 있다."""


def load_moves(path=Path(__file__).with_name("moves.json")):
    """제스처를 읽고, 이름으로 적힌 조각(use)을 실제 동작으로 펼친다."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    parts = data.get("parts", {})
    for name, move in data["moves"].items():
        steps = []
        for step in move["steps"]:
            if "use" not in step:
                steps.append(step)
            elif step["use"] in parts:
                steps += parts[step["use"]] * step.get("times", 1)
            else:
                raise RobotError(f"{name}: '{step['use']}' 라는 조각이 없습니다. 있는 조각: {', '.join(parts)}")
        move["steps"] = steps
    return data["moves"]


def ratio(joints):
    """관절마다 60도/초보다 얼마나 더 빨라도 되는지. 대시보드가 알려 주지 않으면 1."""
    return [max(1.0, j.get("max_speed", 60.0) / 60.0) for j in joints[:6]]


def move_body(targets, v, r):
    """보낼 내용. v: 관절 속도(도/초). 빨라도 되는 관절의 속도만 따로 적는다."""
    fit = [min(60.0 * k, max(5.0, 1.15 * abs(x))) for x, k in zip(v, r)]
    body = {"targets": targets, "speed": round(max(f for f, k in zip(fit, r) if k == 1), 1)}
    fast = {str(i): round(f, 1) for i, (f, k) in enumerate(zip(fit, r)) if k > 1}
    return {**body, "speeds": fast} if fast else body


class Robot:
    def __init__(self, url=DEFAULT_URL, moves=None):
        self.url, self.moves = url.rstrip("/"), moves or load_moves()
        self.halt = False  # 다른 스레드가 세우면 움직이던 것을 바로 그만둔다

    # ---- API 한 번씩 부르기
    def _call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.url + path, data, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=2) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise RobotError("로봇이 거절했습니다: " + e.read().decode("utf-8", "replace")[:300])
        except (urllib.error.URLError, OSError) as e:
            raise RobotError(f"{self.url} 에 연결되지 않습니다: {e}")

    def state(self):
        return self._call("/api/state")

    def initial(self):
        return self._pose("initial")

    def hold(self):
        return self._call("/api/hold", {})

    # ---- 켜고 끄기. 집게는 건드리지 않는다
    def _pose(self, name):
        pose = self._call("/api/pose").get(name)
        if not pose:
            raise RobotError(f"로봇에 저장된 {name} 자세가 없습니다")
        return pose[:6]

    @staticmethod
    def _near(s, pose, within=NEAR):
        return max(abs(j["pos"] - p) for j, p in zip(s["joints"], pose)) <= within

    def _travel(self, goal):
        """지금 자리에서 goal(관절 6개)까지 모든 관절이 함께 천천히 간다."""
        s = self.state()
        now = [j["target"] for j in s["joints"]]
        goal = [min(j["max"], max(j["min"], g)) for j, g in zip(s["joints"], goal)]
        n = max(1, round(1.5 * max(abs(a - b) for a, b in zip(goal, now)) / SLOW / TICK))
        plan = []
        for k in range(1, n + 1):
            x = k / n
            plan.append([a + (b - a) * (3 * x * x - 2 * x**3) for a, b in zip(now, goal)] + [now[6]])
        self._stream(plan, now, s["speed"])
        for _ in range(60):  # 명령은 다 보냈어도 팔이 늦게 따라올 수 있다. 멎은 뒤에 도착을 확인한다
            if self.halt:
                raise RobotError("정지했습니다")
            if not self.state()["moving"]:
                return
            time.sleep(0.1)

    def ready(self, confirmed=False):
        """켜기: 토크를 켜고 접은 자세에서 대기(initial) 자세로 편다. 이미 대기 자세면 그대로 둔다."""
        s, home, rest = self.state(), self._pose("initial"), self._pose("rest")
        if s["status"] not in ("ready", "enabled"):
            raise RobotError(f"로봇이 응답하지 않습니다(상태 {s['status']}). 연결과 전원을 확인하세요. {s['message']}")
        if s["status"] == "enabled" and not s["moving"] and self._near(s, home):
            return "이미 대기 자세입니다"
        if not s.get("limits_ok", True) or not (self._near(s, rest, 10) or self._near(s, home)):
            raise RobotError("접은 자세도 대기 자세도 아니어서 켜지 않습니다. 길에 무엇이 있는지 모릅니다. 토크를 끈 채 손으로 접어 주거나 대시보드에서 옮기세요")
        if s["mode"] != "sim" and not confirmed:
            raise RobotError("실물 로봇입니다. 팔이 닿는 곳과 팔 아래가 비었는지 확인한 뒤 confirmed=True 로 부르세요")
        if s["status"] == "ready":
            self._call("/api/enable", {"confirm_safe": True})
            time.sleep(0.8)
        self._travel(home)
        if not self._near(self.state(), home):
            raise RobotError("대기 자세에 다 가지 못했습니다. 토크는 켜져 있습니다. 걸린 것이 없는지 보세요")
        return "대기 자세입니다"

    def off(self, confirmed=False):
        """끄기: 대기 자세를 거쳐 접고, 접힌 것을 실측으로 확인한 뒤에만 토크를 끈다. 확인되지 않으면 힘을 유지한다."""
        s, home, rest = self.state(), self._pose("initial"), self._pose("rest")
        if s["status"] != "enabled":
            return "이미 토크가 꺼져 있습니다"
        if s["moving"]:
            raise RobotError("아직 움직이는 중입니다. 멈춘 뒤에 다시 하세요")
        if not self._near(s, rest):
            if not self._near(s, home):
                if not confirmed:
                    raise RobotError("대기 자세가 아닙니다. 대기 자세를 거쳐 접어야 하니, 가는 길이 비었는지 사람이 보고 confirmed=True 로 부르세요")
                self._travel(home)
            self._travel(rest)
        time.sleep(0.5)
        s = self.state()
        if s["status"] != "enabled" or s["moving"] or not self._near(s, rest, 6 if s["mode"] == "sim" else 4):  # 시뮬레이션 모델은 J3 이 4.3도에서 걸린다
            raise RobotError("제대로 접히지 않아 토크를 끄지 않았습니다. 힘이 들어간 채입니다. 걸린 것이 없는지 보고 다시 하세요")
        if self.halt:
            raise RobotError("정지해서 토크를 끄지 않았습니다. 힘이 들어간 채입니다")
        self._call("/api/disable", {})
        time.sleep(0.8)
        s = self.state()
        fell = max(abs(j["pos"] - r) for j, r in zip(s["joints"], rest))
        return f"접고 토크를 껐습니다(접은 자세와의 차이 {fell:.1f}도)"

    # ---- 제스처
    def gesture(self, name, size=None, pace=None, grip=None, confirmed=False):
        """제스처를 하고 끝나면 돌아온다. size, pace: 1 이 원래 크기와 빠르기.

        grip: 집게도 움직일지. 정하지 않으면 시뮬레이션에서만 움직인다(실물은 벌림과 모터 각의 관계를 아직 안 쟀다).
        """
        if name not in self.moves:
            raise RobotError(f"'{name}' 은 없습니다. 있는 제스처: {', '.join(self.moves)}")
        s, home = self.state(), self.initial()
        for _ in range(15):  # 바로 앞 동작이 막 멎는 중이면 잠깐 기다린다
            if not s["moving"]:
                break
            time.sleep(0.1)
            s = self.state()
        real = s["mode"] != "sim"
        size = size if size is not None else REAL_SIZE if real else 1.0
        pace = pace if pace is not None else REAL_PACE if real else 1.0
        grip = not real if grip is None else grip
        if not (0 < size <= 1.5 and 0 < pace <= 1.5):
            raise RobotError("size 와 pace 는 0 보다 크고 1.5 이하여야 합니다")
        plan = self._plan(name, s, home, size, pace, grip)
        self._ready(s, home)
        if real and not confirmed:
            raise RobotError("실물 로봇입니다. 팔이 닿는 곳이 비었는지, 비상 정지를 누를 사람이 있는지 확인한 뒤 confirmed=True 로 부르세요")
        return self._stream(plan, [j["target"] for j in s["joints"]], s["speed"])

    def _plan(self, name, s, home, size, pace, grip, start=None, speed=None):
        """보낼 목표를 TICK 간격으로 모두 만들어 본다. 한계를 넘으면 시작 전에 거절한다.

        start, speed: 움직이던 중에 이어 붙일 때의 자세(도)와 속도(도/초). 멈칫하지 않고 다음 동작으로 넘어간다.
        """
        joints, now, out = s["joints"], list(start or list(home) + [s["joints"][6]["target"]]), []
        for step in self.moves[name]["steps"]:
            goal = [h + size * d + b for h, d, b in zip(home, step["q"], step.get("base", [0] * 6))] + [now[6]]  # base 는 크기를 줄여도 그대로인 자세
            if grip and "grip" in step:
                g = joints[6]
                goal[6] = g["min"] + step["grip"] * (g["max"] - g["min"])
            for j, v in zip(joints, goal):
                if not j["min"] <= v <= j["max"]:
                    raise RobotError(f"{j['name']} 이 {v:.0f}도로 한계 [{j['min']}, {j['max']}] 를 넘어 시작하지 않습니다")
            sec = max(step["t"] / pace, 1.5 * max(abs(a - b) / k for a, b, k in zip(goal[:6], now, ratio(joints))) / PEAK)
            n = max(1, round(sec / TICK))
            v = speed or [0.0] * 7
            for k in range(1, n + 1):
                x = k / n
                y, w = 3 * x * x - 2 * x**3, x * (1 - x) ** 2 * n * TICK  # 부드럽게 출발하고 선다. w 는 움직이던 속도를 이어받는 몫
                out.append([a + (b - a) * y + c * w for a, b, c in zip(now, goal, v)])
            now, speed = goal, None
        return out

    @staticmethod
    def _ready(s, home):
        if s["status"] != "enabled":
            raise RobotError(f"준비가 안 됐습니다(상태 {s['status']}). 연결을 확인하고 ready 로 먼저 켜세요. {s['message']}")
        off = [f"{j['name']} {j['pos'] - h:+.1f}도" for j, h in zip(s["joints"], home)
               if abs(j["pos"] - h) > NEAR or abs(j["target"] - h) > 0.5]
        if off or s["moving"]:
            raise RobotError(f"대기 자세가 아닙니다({', '.join(off) or '움직이는 중'}). ready 로 대기 자세에 둔 뒤 다시 하세요")

    def _watch(self, sent):
        """보내기 직전마다 본다. 사람이 멈췄거나 다른 명령이 들어왔으면 그쪽이 먼저다."""
        if self.halt:
            raise RobotError("정지했습니다")
        s = self.state()
        if s["status"] != "enabled":
            raise RobotError(f"토크가 꺼져 그만둡니다({s['status']}). {s['message']}")
        if any(abs(j["target"] - t) > 0.05 for j, t in zip(s["joints"], sent)):
            raise RobotError(f"정지나 다른 명령이 들어와 손을 뗍니다. {s['message']}")
        j = max(s["joints"][:6], key=lambda j: abs(j["pos"] - j["cmd"]))
        if abs(j["pos"] - j["cmd"]) > LAG:
            self.hold()
            raise RobotError(f"{j['name']} 이 {abs(j['pos'] - j['cmd']):.0f}도 뒤처져 그 자리에 멈췄습니다. 걸린 것이 없는지 보세요. 토크는 켜져 있습니다")
        return s

    def _stream(self, plan, sent, speed_before):
        worst, start = 0.0, time.monotonic()
        try:
            for k, q in enumerate(plan, 1):
                s = self._watch(sent)
                worst = max([worst] + [abs(j["pos"] - j["cmd"]) for j in s["joints"][:6]])
                # 다음 목표까지 TICK 동안 고르게 가도록 속도를 맞춘다. 빠르게 두면 가다 서다를 되풀이해 떨린다
                v = [(a - b) / TICK for a, b in zip(q[:6], sent)]
                moved = [i for i in range(len(q)) if i < 6 or abs(q[i] - sent[i]) > 1e-6]
                self._call("/api/move", move_body({str(i): round(q[i], 3) for i in moved}, v, ratio(s["joints"])))
                sent = [round(q[i], 3) if i in moved else sent[i] for i in range(len(q))]
                time.sleep(max(0.0, start + k * TICK - time.monotonic()))
            time.sleep(0.4)
            self._watch(sent)
            return {"seconds": round(time.monotonic() - start, 1), "worst_lag_deg": round(worst, 1)}
        except KeyboardInterrupt:
            self.hold()
            raise RobotError("Ctrl+C 로 그 자리에 멈췄습니다. 토크는 켜져 있습니다. 끄려면 off 를 부르세요")
        finally:
            try:
                self._call("/api/speed", {"speed": speed_before})
            except RobotError:
                pass


def main():
    p = argparse.ArgumentParser(description="reBot 에게 제스처를 시킨다")
    p.add_argument("name", nargs="?", help="ready(켜기), off(끄기) 또는 제스처 이름. 안 적으면 목록과 상태를 보여 준다")
    p.add_argument("--url", default=DEFAULT_URL, help=f"로봇 API 주소(지금 {DEFAULT_URL}, 환경 변수 REBOT_URL 로도 바꾼다)")
    p.add_argument("--size", type=float, help="크기(1 이 원래, 실물 기본 1)")
    p.add_argument("--pace", type=float, help="빠르기(1 이 원래, 실물 기본 0.9)")
    a = p.parse_args()
    robot = Robot(a.url)
    if not a.name:
        for k, v in robot.moves.items():
            print(f"{k:10s} {v['meaning']}")
        s = robot.state()
        return print(f"로봇: {robot.url}, {s['mode']}, {s['status']}. {s['message']}")
    ok = False
    if robot.state()["mode"] == "real" and not (a.name == "off" and robot._near(robot.state(), robot.initial())):
        print("실물 로봇입니다. 팔이 앞과 위로, 제스처에 따라 좌우로도 움직입니다.\n  1. 팔이 닿는 곳과 팔 아래에 사람과 물건이 없다\n"
              "  2. 한 사람이 대시보드의 비상 정지를 누를 수 있다 (누르면 힘이 풀려 팔이 내려앉는다)")
        ok = input("둘 다 맞으면 yes: ").strip().lower() == "yes"
    if a.name in ("ready", "off"):
        return print(getattr(robot, a.name)(confirmed=ok))
    r = robot.gesture(a.name, size=a.size, pace=a.pace, confirmed=ok)
    print(f"{a.name}: {robot.moves[a.name]['meaning']} ({r['seconds']}초, 명령과 실제의 가장 큰 차이 {r['worst_lag_deg']}도)")


if __name__ == "__main__":
    try:
        main()
    except RobotError as e:
        sys.exit(f"중단: {e}")
