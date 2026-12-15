"""정해진 자리의 종이컵을 집어 들었다가 같은 자리에 내려놓고 접는다. 값은 12/15 실물에서 사진을 보며 맞췄다.

    python3 cup_auto.py --confirmed      사람이 주변 60cm 를 비우고 비상 정지를 맡았을 때만
컵이 다른 자리면 --far(받침 중심에서 앞으로 mm), --az(왼쪽 + 도)를 바꾼다. 자리를 스스로 찾지는 않는다. 떴는지는 사진으로 확인한다.
"""
import argparse
import math
import sys
import time

from hand import _mul, _rot, fk, ik
from rebot import DEFAULT_URL, TICK, Robot, RobotError

READY = [-90.6, 41.0, 49.9, -48.9, 0.8, -0.3]
HOT, RATE, OPEN, CLOSE = 72, 27.0, 90, 15  # 도, 도/초, %, %. 30% 이상은 헐거워 컵이 남았다


class Cup:
    def __init__(self, robot, stopped=lambda: False):
        self.r, self.at, self.stopped = robot, (0.0, 277.0, 221.0), stopped

    def send(self, goal, rate):
        s = self.r.state()
        sent = [j["target"] for j in s["joints"]]
        goal = goal if len(goal) == 7 else [*goal, sent[6]]
        for j, v in zip(s["joints"], goal):
            if not j["min"] <= v <= j["max"]:
                raise RobotError(f"{j['name']} 이 한계를 넘습니다")
        start, n = sent[:], max(1, math.ceil(max(abs(a - b) for a, b in zip(goal, sent)) / rate / TICK))
        for k in range(1, n + 1):
            if self.stopped():
                raise RobotError("정지했습니다")
            s = self.r._watch(sent)
            if max(j.get("temp") or 0 for j in s["joints"]) >= HOT:
                self.r.hold()
                raise RobotError(f"모터가 {HOT}도입니다. 접어서 식히세요")
            q = [round(a + (b - a) * k / n, 3) for a, b in zip(start, goal)]
            moved = [i for i in range(7) if i < 6 or q[6] != sent[6]]
            self.r._call("/api/move", {"targets": {str(i): q[i] for i in moved}, "speed": min(60, rate * 1.3)})
            sent = q
            time.sleep(TICK)

    def go(self, az, far, high):
        q, old, new = [j["target"] for j in self.r.state()["joints"]][:6], self.at, (az, far, high)
        n = max(1, math.ceil(max(abs(new[1] - old[1]), abs(new[2] - old[2]), 6 * abs(new[0] - old[0])) / 15))
        base = fk(READY)[1]
        for k in range(1, n + 1):
            a, f, h = (o + (w - o) * k / n for o, w in zip(old, new))
            t = math.radians(a)
            nq = ik(q, [-f * math.sin(t) / 1000, f * math.cos(t) / 1000, h / 1000], _mul(_rot("z", t), base))
            if max(abs(x - y) for x, y in zip(nq, q)) > 25:
                raise RobotError("관절이 크게 꺾이는 길입니다")
            self.send(nq, RATE)
            q = nq
        self.at = new
        time.sleep(0.4)

    def grip(self, percent):
        s = self.r.state()
        g = s["joints"][6]
        self.send([j["target"] for j in s["joints"]][:6] + [g["min"] + percent / 100 * (g["max"] - g["min"])], 45)
        time.sleep(0.5)


    def rest(self, sec):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if self.stopped():
                raise RobotError("정지했습니다")
            time.sleep(0.05)

    def pick(self, far=430, az=2, hold=2, tell=lambda text: None):
        """대기 자세에서 시작해 컵을 집어 들었다가 내려놓고 물러난다."""
        self.send(READY, RATE)  # 대기 자세가 바뀌어도 값을 맞춘 자세에서 시작한다
        for text, act in (("벌리고 내려가기", lambda: (self.grip(OPEN), self.go(az, far - 120, 160), self.go(az, far - 120, 118))),
                          ("감싸기", lambda: self.go(az, far, 118)), ("집기", lambda: self.grip(CLOSE)), ("들기", lambda: self.go(az, far, 200)),
                          ("들고 있기", lambda: self.rest(hold)), ("내려놓기", lambda: self.go(az, far, 118)), ("놓기", lambda: self.grip(OPEN)),
                          ("물러나기", lambda: (self.go(az, far - 110, 125), self.go(az, far - 130, 180)))):
            tell(text)
            act()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--far", type=float, default=430, help="명령 거리(mm). 실제 손끝은 2cm 쯤 덜 나간다")
    p.add_argument("--az", type=float, default=2)
    p.add_argument("--hold", type=float, default=2, help="들고 있는 시간(초)")
    p.add_argument("--confirmed", action="store_true")
    a = p.parse_args()
    if not (380 <= a.far <= 480 and abs(a.az) <= 15 and 0 <= a.hold <= 5):
        raise RobotError("far 는 380~480, az 는 -15~15, hold 는 0~5 안에서만 됩니다")
    r = Robot(a.url)
    print(r.ready(confirmed=a.confirmed), flush=True)
    Cup(r).pick(a.far, a.az, a.hold, lambda text: print(text, flush=True))
    print(r.off(confirmed=True))  # 시작할 때 확인한 범위 안에서 접는다


if __name__ == "__main__":
    try:
        main()
    except RobotError as e:
        sys.exit(f"중단: {e}")
