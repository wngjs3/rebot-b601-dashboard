"""제스처가 탁자나 자기 몸에 닿는지 시뮬레이션에서 검사한다(창 없음). .venv/bin/python sim/check_moves.py [이름...]

실물 대시보드는 팔 무게를 받쳐 주지 않아 처진다. 그래서 받쳐 줄 때와 처질 때를 둘 다 돌려 더 나쁜 쪽으로 판정한다.
탁자 윗면은 받침 바닥보다 10cm 높은 이 장면 기준이다. 받침과 탁자가 같은 높이면 실제 여유는 이보다 크다.
"""
import sys
from pathlib import Path

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "sim"), str(ROOT.parent)]  # 마지막은 rebot_moves 가 있는 저장소 맨 위
import claude_drive as C  # noqa: E402
from harness import arm_setup as A  # noqa: E402
from harness.backends import sim  # noqa: E402
from harness.gravity_b601rs import compensation_torques  # noqa: E402
from rebot_moves.rebot import TICK, Robot  # noqa: E402

TABLE_MIN, SELF_MIN = 70, 20  # mm. 블록 높이(52mm)보다 높게, 몸끼리는 2cm 이상
sim.KP[:], sim.KD[:] = A.KP, A.KD
m = C.scene()
shapes = {m.body(b).name: [g for g in range(m.ngeom) if m.geom_bodyid[g] == b and m.geom_contype[g]] for b in range(m.nbody)}
HAND, BODY = ("link5", "link6", "gripper_end", "gripper_left", "gripper_right"), ("base_link", "link1", "link2")
HOME = [*np.degrees(A.pose("initial")), 0.0]
LO, HI = [*np.degrees(A.LO), 0], [*np.degrees(A.HI), 345]
STATE = {"joints": [{"name": f"J{i + 1}", "min": lo, "max": hi, "target": t, "max_speed": 110 if i == 5 else 60} for i, (lo, hi, t) in enumerate(zip(LO, HI, HOME))]}


def gap(d, a, b, far=0.5):
    return min(mujoco.mj_geomDistance(m, d, i, j, far, None) for x in a for i in shapes[x] for y in b for j in shapes[y]) * 1000


def run(robot, name, gravity):
    arm = sim.SimArm(m)
    for i, b in enumerate(("red_cube", "blue_block", "yellow_cylinder")):  # 물건은 멀리 치우고 탁자까지의 거리만 본다
        arm.d.joint(b + "_freejoint").qpos[:2] = [-0.4 + 0.1 * i, 0.6]
    arm.gravity = gravity
    arm.q_cmd[:6] = arm.d.qpos[arm.qadr[:6]] = np.radians(HOME[:6])
    arm.hold(2)
    table, body, fast, last = 999, 999, 0, arm.q_cmd.copy()
    start = gap(arm.d, HAND, ("task_table",))
    for q in robot._plan(name, STATE, HOME[:6], 1.0, 1.0, True):
        goal = np.r_[np.radians(q[:6]), q[6] / 345 * 0.05]
        n = round(TICK * 1000)
        for k in range(n):
            arm.q_cmd[:] = last + (goal - last) * (k + 1) / n
            arm._step()
        last = goal
        fast = max(fast, np.degrees(np.abs(arm.d.qvel[arm.vadr[:6]]).max()))
        table = min(table, gap(arm.d, HAND, ("task_table",)))
        body = min(body, gap(arm.d, HAND, BODY))
    return table, body, fast, start


if __name__ == "__main__":
    robot, bad = Robot("http://unused"), 0
    for name in sys.argv[1:] or robot.moves:
        a, b = run(robot, name, compensation_torques), run(robot, name, lambda q: np.zeros(6))
        table, body, fast = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2])
        why = [w for w, x in (("탁자에 너무 가깝습니다", table < TABLE_MIN), ("자기 몸에 너무 가깝습니다", body < SELF_MIN)) if x]
        bad += bool(why)
        sec = len(robot._plan(name, STATE, HOME[:6], 1.0, 1.0, True)) * TICK
        print(f"{'걸림' if why else '통과'} {name:8s} {sec:4.1f}초, 탁자까지 {table:4.0f}mm (처지지 않으면 {a[0]:.0f}), 몸까지 {body:4.0f}mm, "
              f"최고 {fast:.0f}도/s {' / '.join(why)}")
    print(f"초기 자세에서 탁자까지 {a[3]:.0f}mm, 처지면 {b[3]:.0f}mm")
    print(f"걸린 제스처 {bad}개")
    sys.exit(bool(bad))
