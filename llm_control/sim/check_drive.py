"""무게 보정 전후의 처짐과 막힘 감지를 잰다(창 없음, 시뮬레이션만). .venv/bin/python sim/check_drive.py"""
import sys
from pathlib import Path

import mujoco
import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import claude_drive as C  # noqa: E402
from harness import arm_setup as A  # noqa: E402
from harness.backends import sim  # noqa: E402
from harness.gravity_b601rs import compensation_torques  # noqa: E402
from harness.pick import Kinematics  # noqa: E402
from harness.watch import Blocked, PushWatch  # noqa: E402

sim.KP[:], sim.KD[:] = A.KP, A.KD
kin, YAW, Z = Kinematics(), np.radians(180), 0.10


def down(f, s, h):
    return kin.down([-s, f, Z + h], YAW, C.TILT)


print("처짐: 손끝이 목표보다 얼마나 어긋나나 (앞, 왼쪽, 위 mm)")
m = C.scene()
for name, q in (("초기 자세", A.pose("initial")), ("앞 25cm 높이 9cm", down(.25, 0, .09)), ("앞 37cm 높이 9cm", down(.37, 0, .09)),
                ("앞 49cm 높이 9cm", down(.49, 0, .09)), ("앞 49cm 왼쪽 16cm", down(.49, .16, .09))):
    out = []
    for g in (lambda q: np.zeros(6), compensation_torques):
        a = sim.SimArm(m)
        a.gravity = g
        a.d.qpos[a.qadr[:6]] = a.q_cmd[:6] = q
        a.hold(4)
        e = (kin.fk(a.d.qpos[a.qadr[:6]])[0] - kin.fk(q)[0]) * 1000
        out.append(f"{e[1]:+6.1f} {-e[0]:+5.1f} {e[2]:+6.1f}")
    print(f"  {name:18s} 보정 없음 {out[0]}   보정 {out[1]}")

print("막힘: 앞 37cm 자리에서 (a) 책 위로 내려가기 (b) 옆으로 가다 벽에 부딪히기")
for title, box, pos, start, end in (
        ("내려가다 막힘", [.06, .06, .03], [0, .37, Z + .03], (.37, 0, .12), (.37, 0, .02)),
        ("옆으로 가다 막힘", [.01, .10, .08], [-.08, .37, Z + .08], (.37, -.03, .05), (.37, .16, .05))):
    for watching in (False, True):
        m2 = C.scene(lambda w: w.add_geom(name="block", type=mujoco.mjtGeom.mjGEOM_BOX, size=box, pos=pos))
        a = sim.SimArm(m2)
        for i, b in enumerate(("red_cube", "blue_block", "yellow_cylinder")):
            a.d.joint(b + "_freejoint").qpos[:2] = [.3, .2 + .1 * i]
        a.gravity, w, gid = compensation_torques, PushWatch(A.KP, A.KD), m2.geom("block").id
        a.d.qpos[a.qadr[:6]] = a.q_cmd[:6] = down(*start)
        a.hold(.5)
        peak, step, on = [0.0], sim.SimArm._step, [watching]

        def stepped():
            step(a)
            f = np.zeros(6)
            tot = 0.0
            for i, c in enumerate(a.d.contact[:a.d.ncon]):
                if gid in (c.geom1, c.geom2):
                    mujoco.mj_contactForce(m2, a.d, i, f)
                    tot += f[0]
            peak[0] = max(peak[0], tot)
            if on[0]:
                w.check(a.q_cmd[:6], a.d.qpos[a.qadr[:6]], a.d.qvel[a.vadr[:6]], m2.opt.timestep)

        a._step = stepped
        msg = "감지 안 함"
        try:
            a.move_joints(down(*end), duration=1.5)
            if watching:
                now = a.d.qpos[a.qadr[:6]].copy()
                w.arrived(a.q_cmd[:6], now, np.linalg.norm(kin.fk(now)[0] - kin.fk(a.q_cmd[:6])[0]))
            msg = "감지 못 함" if watching else msg
        except Blocked as e:
            on[0] = False
            a.q_cmd[:6] = a.d.qpos[a.qadr[:6]]
            msg = str(e)
        touch = peak[0]
        peak[0] = 0
        a.hold(1)
        peak[0] = 0
        a.hold(.2)
        print(f"  {title:10s} 감지 {'켬' if watching else '끔'}: 누른 힘 최대 {touch:4.0f}N, 멈춘 뒤 계속 누르는 힘 {peak[0]:4.0f}N, {msg}")

print("헛경보: 막힌 것이 없을 때 60번 옮겨 다니기")
a, w, n, step = sim.SimArm(m), PushWatch(A.KP, A.KD), 0, sim.SimArm._step
a.gravity = compensation_torques
for b, p in zip(("red_cube", "blue_block", "yellow_cylinder"), ([.3, .2], [.3, .3], [.3, .4])):
    a.d.joint(b + "_freejoint").qpos[:2] = p
a.d.qpos[a.qadr[:6]] = a.q_cmd[:6] = A.pose("initial")


def watched():
    step(a)
    w.check(a.q_cmd[:6], a.d.qpos[a.qadr[:6]], a.d.qvel[a.vadr[:6]], m.opt.timestep)


a._step = watched
rng = np.random.default_rng(0)
for _ in range(60):
    q = down(rng.uniform(.25, .5), rng.uniform(-.18, .18), rng.uniform(.08, .12))
    try:
        a.move_joints(q, duration=max(0.8, 1.5 * np.abs(q - a.q_cmd[:6]).max() / A.MAX_SPEED))
        now = a.d.qpos[a.qadr[:6]].copy()
        w.arrived(a.q_cmd[:6], now, np.linalg.norm(kin.fk(now)[0] - kin.fk(q)[0]))
    except Blocked as e:
        n += 1
        a.q_cmd[:6] = a.d.qpos[a.qadr[:6]]
        print("  ", e)
print(f"  헛경보 {n}/60")
