"""손으로 가르친 자세로 컵을 집어 들었다가 내려놓는다. 컵은 가르칠 때와 같은 자리에 있어야 한다.

가르치기(토크를 끈 채 손으로 팔을 옮긴 뒤):
    python3 cup.py save up      컵 위 10cm 쯤, 집게를 벌린 채
    python3 cup.py save down    컵을 집을 자리, 집게를 벌린 채
    python3 cup.py save grip    같은 자리에서 집게를 컵에 살짝 닿게
하기(팔을 손으로 접어 둔 뒤):  python3 cup.py run
"""
import argparse
import json
import sys
import time
from pathlib import Path

from rebot import DEFAULT_URL, Robot, RobotError

FILE = Path(__file__).with_name("cup.json")
SQUEEZE = 2.0  # 도. 컵에 닿은 자리보다 이만큼만 더 조인다. 종이컵이 찌그러지지 않게


def grip(r, goal):
    s = r.state()
    g, lo, hi = s["joints"][6]["target"], s["joints"][6]["min"], s["joints"][6]["max"]
    goal, sent = min(hi, max(lo, goal)), [j["target"] for j in s["joints"]]
    n = max(1, int(abs(goal - g) / 2))  # 초당 40도
    for k in range(1, n + 1):
        r._watch(sent)  # 정지나 다른 명령이 들어오면 손을 뗀다
        sent[6] = round(g + (goal - g) * k / n, 3)
        r._call("/api/move", {"targets": {"6": sent[6]}, "speed": 50})
        time.sleep(0.05)
    time.sleep(0.6)
    r._watch(sent)
    return r.state()["joints"][6]["pos"]


def check(p, s):
    for name in ("up", "down", "grip"):
        if name not in p:
            raise RobotError(f"'{name}' 자세를 아직 가르치지 않았습니다")
        for j, v in zip(s["joints"], p[name]):
            if not j["min"] <= v <= j["max"]:
                raise RobotError(f"{name}: {j['name']} 이 {v:.0f}도로 한계를 넘습니다")
    if max(abs(a - b) for a, b in zip(p["up"][:6], p["down"][:6])) > 45:
        raise RobotError("up 과 down 이 너무 멉니다. up 을 컵 바로 위로 다시 가르치세요")
    if max(abs(a - b) for a, b in zip(p["grip"][:6], p["down"][:6])) > 6:
        raise RobotError("grip 은 down 과 같은 팔 자세여야 합니다. 집게만 움직여 다시 가르치세요")
    if abs(p["down"][6] - p["grip"][6]) < 5:
        raise RobotError("벌린 집게와 닿은 집게의 각도가 거의 같습니다. 다시 가르치세요")


def run(r, confirmed):
    p = json.loads(FILE.read_text()) if FILE.exists() else {}
    check(p, r.state())
    wide, touch = p["down"][6], p["grip"][6]
    close = touch + (SQUEEZE if touch > wide else -SQUEEZE)
    print(r.ready(confirmed=confirmed), flush=True)
    for text, act in (("집게 벌리기", lambda: grip(r, wide)), ("컵 위로", lambda: r._travel(p["up"][:6])), ("내려가기", lambda: r._travel(p["down"][:6])),
                      ("집기", lambda: grip(r, close)), ("들어 올리기", lambda: r._travel(p["up"][:6])), ("2초 들고 있기", lambda: time.sleep(2)),
                      ("내려놓기", lambda: r._travel(p["down"][:6])), ("놓기", lambda: grip(r, wide)), ("위로 빠지기", lambda: r._travel(p["up"][:6])),
                      ("대기 자세", lambda: r._travel(r.initial()))):
        print(text, flush=True)
        act()


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("do", choices=["save", "run"])
    a.add_argument("name", nargs="?", choices=["up", "down", "grip"])
    a.add_argument("--url", default=DEFAULT_URL)
    a.add_argument("--confirmed", action="store_true", help="실물: 사람이 주변을 비우고 비상 정지를 맡은 것을 확인했다")
    a = a.parse_args()
    r = Robot(a.url)
    try:
        if a.do == "run":
            run(r, a.confirmed)
        else:
            if not a.name:
                raise RobotError("save 뒤에 up, down, grip 중 하나를 적으세요")
            s = r.state()
            if s["status"] not in ("ready", "enabled"):
                raise RobotError("로봇이 응답하지 않습니다")
            p = json.loads(FILE.read_text()) if FILE.exists() else {}
            p[a.name] = [round(j["pos"], 2) for j in s["joints"]]
            FILE.write_text(json.dumps(p))
            print(a.name, p[a.name])
    except RobotError as e:
        sys.exit(f"중단: {e}")
