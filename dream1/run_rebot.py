"""시뮬레이션 reBot 을 Dream-1 로 움직인다. 위 카메라만 쓴다. 못 집으면 우리 코드가 이어받는다.

  .venv/bin/mjpython run_rebot.py                  창으로 보기(맥). 크레딧 사용
  .venv/bin/python run_rebot.py --headless         창 없이
  .venv/bin/python run_rebot.py --without-dream --headless   키와 크레딧 없이, 이어받는 코드만 시험
"""
import argparse
import time
from pathlib import Path

import cv2
import mujoco
import mujoco.viewer
import numpy as np

import dream
from arm_sim import ROOT, SCENE, SimArm
from dream_brain import FRAME_S, FRAMES, ROW_HZ, DreamBrain
from gesture import Recorder
from pick import Kinematics, Picker
from topview import Table, find

TASK = "use the right arm to pick up the red cube and put it in the yellow square"
START, GOAL, SIZE = np.array([0.34, -0.05]), np.array([0.49, 0.16]), 0.045
MAX_STEP = 0.06  # 한 줄(0.05초)에 관절이 움직일 수 있는 최대 각(rad)
OUT = ROOT / "out"
TABLE_Z, CAM_H, CAM_XY = 0.10, 0.68, (0.34, 0.0)  # 탁자 높이, 탁자에서 위 카메라까지 높이, 카메라 바로 아래 지점
STICKERS = np.array([[0.20, -0.22], [0.20, 0.22], [0.56, -0.22], [0.56, 0.22]])  # 사진과 로봇 좌표를 맞출 네 점


def pixel(p):
    """로봇 좌표 -> 위 카메라 픽셀. 사람이 사진에서 점을 찍는 일을 대신하는 용도로만 쓴다."""
    k = 240 / np.tan(np.radians(24)) / (0.78 - p[2])
    return np.array([320 + (p[0] - CAM_XY[0]) * k, 240 - (p[1] - CAM_XY[1]) * k])


class NoDream:
    """--without-dream: 묻지 않고 바로 이어받는 쪽으로 넘긴다."""

    def see(self, *a): ...

    def close(self): ...


def scene():
    spec = mujoco.MjSpec.from_file(str(SCENE))
    for i, (x, y) in enumerate(STICKERS):
        spec.worldbody.add_geom(name=f"sticker{i}", type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.0005, 0],
                                pos=[x, y, TABLE_Z + 0.0006], rgba=[0.1, 0.9, 0.2, 1], contype=0, conaffinity=0)
    # Dream-1 에게 보일 탑뷰: 팔 받침이 사진 아래, 앞쪽이 위. YAM 예제 카메라와 같은 방향이다
    cam = spec.worldbody.add_camera(name="dream_top", pos=[0.30, 0, 0.95], fovy=45)
    cam.alt.type, cam.alt.xyaxes = mujoco.mjtOrientation.mjORIENTATION_XYAXES, [0, -1, 0, 1, 0, 0]
    return spec.compile()


def main(seconds, window, use_dream):
    OUT.mkdir(parents=True, exist_ok=True)
    arm = SimArm(scene())
    arm.d.joint("red_cube_freejoint").qpos[:2] = START
    arm.d.joint("blue_block_freejoint").qpos[:2] = [0.28, 0.20]
    arm.q_cmd[:6] = arm.d.qpos[arm.qadr[:6]] = Kinematics().down([0.28, 0, 0.26], np.pi / 2, np.radians(50))
    v = mujoco.viewer.launch_passive(arm.m, arm.d, show_left_ui=False, show_right_ui=False) if window else None
    if v:
        v.cam.lookat[:], v.cam.distance, v.cam.azimuth, v.cam.elevation = (0.3, 0, 0.12), 1.15, 150, -38
    rec, step, tick = Recorder(ROW_HZ), SimArm._step, [0, time.monotonic()]

    def shown():
        step(arm)
        tick[0] += 1
        if tick[0] % 50 == 0:
            rec.add(arm.q_cmd)
        if v and tick[0] % 16 == 0:
            v.sync()
            tick[1] = max(tick[1] + 0.016, time.monotonic() - 0.1)
            time.sleep(max(0, tick[1] - time.monotonic()))

    arm._step = shown
    eye = mujoco.Renderer(arm.m, 360, 640)

    def look():
        eye.update_scene(arm.d, camera="dream_top")
        return cv2.cvtColor(eye.render(), cv2.COLOR_RGB2BGR)

    def done():
        return np.linalg.norm(np.array(arm.body_pos("red_cube"))[:2] - GOAL) < 0.04

    arm.gripper(0.05)
    cv2.imwrite(str(OUT / "first_view.jpg"), look())
    t, n, row_n = 0.0, 0, 0
    brain = DreamBrain(TASK) if use_dream else NoDream()

    def see():
        s = arm.state()
        brain.see(look(), s["q"], np.clip(s["gripper"] / 0.05, 0, 1), t)

    for _ in range(FRAMES):
        see()
        arm.hold(FRAME_S)
        t += FRAME_S
    rec.rows.clear()
    cube0, near, slow = np.array(arm.body_pos("red_cube")), 9.0, 0
    print(f"과제: {TASK}", flush=True)
    try:
        while use_dream and t < seconds and not done():
            t0 = time.monotonic()
            rows = brain.ask()
            n += 1
            for row in rows:
                want = np.clip(row[:6], arm.lo[:6], arm.hi[:6]) - arm.q_cmd[:6]
                slow += np.abs(want).max() > MAX_STEP
                a, b = arm.q_cmd.copy(), np.r_[arm.q_cmd[:6] + np.clip(want, -MAX_STEP, MAX_STEP), np.clip(row[6], 0, 1) * 0.05]
                for i in range(50):
                    arm.q_cmd[:] = a + (b - a) * (i + 1) / 50
                    arm._step()
                t, row_n = t + 1 / ROW_HZ, row_n + 1
                near = min(near, np.linalg.norm(arm.d.site("tcp").xpos - arm.d.body("red_cube").xpos))
                if row_n % 4 == 0:
                    see()
            moved = np.linalg.norm(np.array(arm.body_pos("red_cube")) - cube0)
            print(f"  Dream 답 {n}번 ({time.monotonic()-t0:.1f}초) 손끝 {arm.d.site('tcp').xpos.round(2).tolist()} "
                  f"집게 {arm.state()['gripper']*1000:.0f}mm 물건과 최소거리 {near*100:.1f}cm 물건 이동 {moved*100:.1f}cm", flush=True)
    except dream.DreamError as e:
        print("  Dream 오류, 팔을 멈춥니다:", type(e).__name__, str(e)[:200], flush=True)
    finally:
        brain.close()
    by_dream = bool(done())
    cv2.imwrite(str(OUT / "after_dream.jpg"), look())
    if use_dream:
        rec.save(OUT / "dream_motion.json", note=f"Dream-1: {TASK} / 성공 {by_dream}")
        print(f"RESULT Dream-1 성공 {by_dream}, 물음 {n}번, 속도 제한 걸린 줄 {slow}/{row_n}, 움직임 {len(rec.rows)}줄 저장", flush=True)
    if not by_dream:
        arm.gripper(0.05)
        arm.move_joints([2.4, 0.3, 0.5, 0, 0, 0], duration=2.5)  # 팔을 치우고 찍는다
        img = cv2.imread(arm.snap(OUT / "takeover.png"))
        table = Table.fit([pixel([*s, TABLE_Z]) for s in STICKERS], STICKERS, CAM_XY, CAM_H)
        p = np.array(arm.body_pos("red_cube"))
        f = find(img, pixel([*p[:2], TABLE_Z + SIZE]), table, SIZE, width=SIZE)
        pk = Picker(arm, TABLE_Z)
        if pk.pick(f.xy, f.yaw, SIZE, SIZE, GOAL):
            pk.place(GOAL, SIZE)
        print(f"RESULT 코드가 이어받아 성공 {bool(done())}", flush=True)
        cv2.imwrite(str(OUT / "after_code.jpg"), look())
    if v:
        time.sleep(3)
        v.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="시뮬레이션 reBot 을 Dream-1 로 움직인다")
    p.add_argument("seconds", nargs="?", type=float, default=40, help="Dream-1 에게 맡길 시간(초)")
    p.add_argument("--headless", action="store_true", help="창 없이")
    p.add_argument("--without-dream", action="store_true", help="키와 크레딧 없이 이어받는 코드만 시험")
    a = p.parse_args()
    main(a.seconds, not a.headless, not a.without_dream)
