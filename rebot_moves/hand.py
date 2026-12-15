"""손끝을 앞뒤, 좌우, 위아래로 조금씩 옮기고 집게를 여닫는다. 에이전트가 사진을 보며 한 걸음씩 고쳐 갈 때 쓴다.

방향은 로봇이 보는 쪽 기준이다(앞 = 몸에서 멀어지는 쪽, 왼쪽 = 로봇의 왼쪽). 손의 기울기는 그대로 둔다.
"""
import math
import time

from rebot import NEAR, RobotError

# 출처: config/robot.yaml 의 kinematics. 단위 m, rad
LINKS = [((-0.00034283, -0.00098683, 0.075), (0, 0, 0), -1), ((0.020343, 0.027237, 0.07), (-1.5708, 0, 0), 1), ((-0.236, 0, 0), (0, 0, 0), -1),
         ((0.228, -0.072746, 0.0045), (0, 0, 0), -1), ((0.087, -0.048, -0.03075), (-1.5708, 0, 0), -1), ((0.0365, 0, 0.048), (0, 1.5708, 0), -1)]
TOOL = (0, 0, 0.16621)
STEP_MAX, LOW, FAR, HIGH = 50, 25, 430, 480  # mm. 한 걸음, 받침 바닥부터 손끝까지의 가장 낮은 높이, 가장 먼 거리, 가장 높은 높이
TURN_MAX, TOUCH, SQUEEZE, RATE = 25.0, 9.0, 3.0, 12.0  # 도, 도, 도, 도/초


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _rot(axis, t):
    c, s = math.cos(t), math.sin(t)
    return {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]], "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis]


def fk(deg):
    """관절 6개(도) -> 손끝 위치(m)와 방향 행렬."""
    p, r = [0.0, 0.0, 0.0], [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    for (xyz, rpy, sign), q in zip(LINKS, deg):
        p = [p[i] + sum(r[i][k] * xyz[k] for k in range(3)) for i in range(3)]
        for a, t in (("z", rpy[2]), ("y", rpy[1]), ("x", rpy[0]), ("z", sign * math.radians(q))):
            r = _mul(r, _rot(a, t))
    return [p[i] + sum(r[i][k] * TOOL[k] for k in range(3)) for i in range(3)], r


def _solve(a, b):
    n, m = len(b), [row[:] + [v] for row, v in zip(a, b)]
    for c in range(n):
        k = max(range(c, n), key=lambda i: abs(m[i][c]))
        m[c], m[k] = m[k], m[c]
        for i in range(n):
            if i != c:
                f = m[i][c] / m[c][c]
                m[i] = [x - f * y for x, y in zip(m[i], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


def ik(q, goal, rot):
    """지금 관절 q 근처에서, 손끝을 goal 에, 방향을 rot 에 두는 관절."""
    q = list(q)

    def err(q):
        p, r = fk(q)
        w = [sum(r[(i + 1) % 3][k] * rot[(i + 2) % 3][k] - r[(i + 2) % 3][k] * rot[(i + 1) % 3][k] for k in range(3)) / 2 for i in range(3)]
        return [10 * (goal[i] - p[i]) for i in range(3)] + [-x for x in w]

    for _ in range(40):
        e = err(q)
        if max(map(abs, e)) < 2e-3:
            return q
        cols = []
        for i in range(6):
            d = q[:]
            d[i] += 0.01
            cols.append([(a - b) / 0.01 for a, b in zip(e, err(d))])
        jj = [[sum(cols[k][i] * cols[k][j] for k in range(6)) + (1e-7 if i == j else 0) for j in range(6)] for i in range(6)]
        y = _solve(jj, e)
        q = [v + max(-8, min(8, sum(cols[i][k] * y[k] for k in range(6)))) for i, v in enumerate(q)]
    raise RobotError("그쪽으로는 손이 닿지 않습니다. 다른 방향으로 조금만 옮기세요")


def where(q):
    p, _ = fk(q[:6])
    return f"손끝: 몸에서 앞으로 {math.hypot(p[0], p[1]) * 1000:.0f}mm, 받침 바닥에서 위로 {p[2] * 1000:.0f}mm"


class Hand:
    def __init__(self, live, table=0):
        """table: 받침 바닥보다 탁자 윗면이 얼마나 높은지(mm). 같은 탁자에 놓였으면 0."""
        self.live, self.robot, self.low = live, live.robot, table + LOW

    def _begin(self):
        if self.live.stopped:
            raise RobotError("정지한 상태입니다. 사람이 다시 하라고 하면 home 을 먼저 부르세요")
        self.live.finish()
        s = self.robot.state()
        self.live._allowed(s)
        if s["status"] != "enabled" or s["moving"]:
            raise RobotError(f"준비가 안 됐습니다({s['status']}). 켜는 일은 사람이 합니다")
        return s

    def _go(self, s, goal):
        """모든 관절이 함께 천천히. 정지가 들어오면 _watch 가 손을 뗀다."""
        sent = [j["target"] for j in s["joints"]]
        start, n = sent[:], max(4, math.ceil(1.5 * max(abs(a - b) for a, b in zip(goal, sent)) / RATE / 0.05))
        for k in range(1, n + 1):
            x = k / n
            if self.live.stopped:
                raise RobotError("정지했습니다")
            self.robot._watch(sent)
            q = [round(a + (b - a) * (3 * x * x - 2 * x**3), 3) for a, b in zip(start, goal)]
            self.robot._call("/api/move", {"targets": {str(i): v for i, v in enumerate(q[:6])}, "speed": 20})
            sent = q + [sent[6]]
            time.sleep(0.05)
        time.sleep(0.4)
        return self.robot._watch(sent)

    def step(self, forward=0, left=0, up=0, turn=0):
        with self.live.lock:
            s = self._begin()
            if max(abs(forward), abs(left), abs(up)) > STEP_MAX or abs(turn) > TURN_MAX:
                raise RobotError(f"한 번에 {STEP_MAX}mm, {TURN_MAX:.0f}도까지만 옮길 수 있습니다")
            q = [j["target"] for j in s["joints"]][:6]
            p, r = fk(q)
            d = math.hypot(p[0], p[1])
            f = (p[0] / d, p[1] / d)
            goal = [p[0] + (f[0] * forward - f[1] * left) / 1000, p[1] + (f[1] * forward + f[0] * left) / 1000, p[2] + up / 1000]
            far, high = math.hypot(goal[0], goal[1]) * 1000, goal[2] * 1000
            if high < self.low and up < 0 or far > FAR and forward > 0 or high > HIGH and up > 0 or far < 130:
                raise RobotError(f"움직이지 않았습니다. 앞 {far:.0f}mm, 높이 {high:.0f}mm 는 정해 둔 범위(앞 130~{FAR}, 높이 {self.low:.0f}~{HIGH}) 밖입니다")
            new = ik(q, goal, r)
            new[5] += turn
            for j, v in zip(s["joints"], new):
                if not j["min"] <= v <= j["max"]:
                    raise RobotError(f"움직이지 않았습니다. {j['name']} 이 한계를 넘습니다")
            if max(abs(a - b) for a, b in zip(new, q)) > 40:
                raise RobotError("움직이지 않았습니다. 관절이 크게 꺾이는 길입니다. 더 작게 옮기세요")
            s = self._go(s, new)
            return where([j["pos"] for j in s["joints"]])

    def grip(self, opening):
        """집게를 0(닫힘)~100(다 벌림)으로. 닫다가 무언가에 닿으면 조금만 더 조이고 선다."""
        with self.live.lock:
            s = self._begin()
            g = s["joints"][6]
            goal = g["min"] + max(0, min(100, opening)) / 100 * (g["max"] - g["min"])
            sent, now = [j["target"] for j in s["joints"]], g["target"]
            way = 1 if goal > now else -1
            while abs(goal - now) > 1e-6:
                if self.live.stopped:
                    raise RobotError("정지했습니다")
                s = self.robot._watch(sent)
                late = way * (s["joints"][6]["cmd"] - s["joints"][6]["pos"])
                if way < 0 and late > TOUCH:  # 닫을 때만 본다
                    hold = round(s["joints"][6]["pos"] + way * SQUEEZE, 3)
                    self.robot._call("/api/move", {"targets": {"6": max(g["min"], min(g["max"], hold))}, "speed": 30})
                    time.sleep(0.4)
                    return f"집게가 {(hold - g['min']) / (g['max'] - g['min']) * 100:.0f}% 벌어진 곳에서 무언가에 닿아 멈췄습니다. 물었는지는 사진으로 확인하세요"
                now = now + way * min(2.0, abs(goal - now))
                sent[6] = round(now, 3)
                self.robot._call("/api/move", {"targets": {"6": sent[6]}, "speed": 50})
                now = sent[6] if abs(goal - now) > 1e-3 else goal
                time.sleep(0.05)
            time.sleep(0.3)
            return f"집게를 {opening:.0f}% 로 두었습니다. 닿은 것은 없습니다"

    def back(self):
        """위로 빠진 뒤에만 쓴다. 대기 자세로 천천히 돌아간다."""
        with self.live.lock:
            s = self._begin()
            home = self.robot.initial()
            if fk([j["target"] for j in s["joints"]][:6])[0][2] * 1000 < self.low + 95 and not self.robot._near(s, home, NEAR):
                raise RobotError("손이 낮습니다. 먼저 위로 올리세요")
            self._go(s, home)
            return "대기 자세입니다"
