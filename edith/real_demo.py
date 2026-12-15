"""실물 데모를 시작하고 지켜본다. 사람이 주변을 비우고 비상 정지를 누를 사람이 선 뒤에만 실행한다.

진행자를 실물로 켜 둔 뒤: python3 edith/real_demo.py
팔을 대기 자세로 펴고, 듣는 동작과 하이파이브를 한 번씩 해 본 뒤(손을 대지 않는다) 음성에 넘긴다.
그다음에는 온도만 본다. 모터가 HOT 도를 넘거나 허락한 시간이 끝나 가면 접고 토크를 끈다.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rebot_moves"))
from rebot import Robot, RobotError  # noqa: E402

EDITH, HOT = "http://127.0.0.1:8090", 68
robot = Robot("http://127.0.0.1:8000")
MINUTES = float(sys.argv[1]) if len(sys.argv) > 1 else 8


def post(path, body=None):
    try:
        return json.load(urllib.request.urlopen(urllib.request.Request(EDITH + path, json.dumps(body or {}).encode()), timeout=40))
    except urllib.error.HTTPError as e:
        return json.load(e)


def hottest(s):
    j = max(s["joints"], key=lambda j: j["temp"] or 0)
    return j["temp"] or 0, j["name"]


def picking():
    """컵을 다루는 중이면 접지 않는다. 컵 동작은 72도에서 스스로 멈춘다."""
    return str(json.load(urllib.request.urlopen(EDITH + "/status", timeout=3))["arm"]).startswith("컵: ") and not str(
        json.load(urllib.request.urlopen(EDITH + "/status", timeout=3))["arm"]).startswith("컵: 멈춤")


def fold(why):
    print(f"{why}. 접고 끕니다", flush=True)
    for _ in range(4):
        r = post("/off")
        print(r, flush=True)
        if "ok" in r:
            return
        time.sleep(3)
    print("접지 못했습니다. 힘이 들어간 채입니다. 사람이 봐 주세요", flush=True)


def one(mood):
    print(mood, post("/act", {"mood": mood}), flush=True)
    time.sleep(1)
    lag, end = 0.0, time.monotonic() + 20
    while time.monotonic() < end:
        s = robot.state()
        if s["status"] != "enabled":
            raise RobotError(f"로봇 상태가 {s['status']} 입니다. {s['message']}")
        lag = max([lag] + [abs(j["pos"] - j["cmd"]) for j in s["joints"][:6]])
        if not s["moving"] and robot._near(s, robot.initial()):
            break
        time.sleep(0.1)
    else:
        raise RobotError(f"{mood}: 대기 자세로 돌아오지 못했습니다")
    arm = json.load(urllib.request.urlopen(EDITH + "/status"))["arm"]
    print(f"  팔 {arm}, 명령과 가장 큰 차이 {lag:.1f}도, 가장 뜨거운 모터 {hottest(s)}", flush=True)
    if str(arm).startswith("못 함"):
        raise RobotError(arm)


try:
    start = time.monotonic()
    if robot.state()["mode"] != "real":
        raise RobotError("실물이 아닙니다")
    print(robot.ready(confirmed=True), flush=True)
    time.sleep(1)
    heat, name = hottest(robot.state())
    print(f"가장 뜨거운 모터 {name} {heat}도", flush=True)
    if heat > HOT:
        fold("너무 뜨겁습니다")
        sys.exit(1)
    for mood in () if "--quick" in sys.argv else ("listen", "highfive"):  # --quick: 시험 동작을 건너뛴다
        one(mood)
        time.sleep(1.5)
    print("음성으로 불러도 됩니다", flush=True)
    while True:
        s = robot.state()
        if s["status"] != "enabled":
            sys.exit(f"로봇이 꺼졌습니다: {s['status']} {s['message']}")
        heat, name = hottest(s)
        if int(time.monotonic() - start) % 20 == 0:
            print(time.strftime("%H:%M:%S"), name, heat, flush=True)
        if (heat > HOT or time.monotonic() - start > MINUTES * 60 - 40) and picking():
            time.sleep(1)
            continue
        if heat > HOT:
            fold(f"{name} 이 {heat}도입니다")
            break
        if time.monotonic() - start > MINUTES * 60 - 40:
            fold("허락한 시간이 끝나 갑니다")
            break
        time.sleep(1)
except RobotError as e:
    print("중단:", e, post("/stop"), flush=True)
    sys.exit(1)
