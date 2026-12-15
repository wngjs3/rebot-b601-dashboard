"""사진을 본 Claude(또는 Codex, 사람)가 한 걸음씩 명령해 시뮬레이션 reBot 을 움직인다. 크레딧 없음.

창 띄우기: .venv/bin/mjpython sim/claude_drive.py serve
명령:      .venv/bin/python sim/claude_drive.py <명령> [값...]
  brief                      지시문: 이 설명과 지난 시도에서 배운 점. 처음에 한 번 읽는다
  home                       초기 자세로 간다(실물 세팅 저장소의 initial_pose)
  gesture 이름                제스처를 한다(rebot_moves 를 시뮬레이션 주소로 부른다). nod = 알아들었다는 끄덕끄덕, nod_fun = 장난스럽게
  look                       팔을 앞을 본 채 접어 올리고 사진을 찍는다 -> out/drive/view.png (눈금은 픽셀)
  see                        팔을 그대로 두고 찍는다
  calib x y x y x y x y      스티커 4개의 대략 픽셀(왼아래, 왼위, 오른아래, 오른위 순서)로 좌표를 맞춘다
  find x y 높이mm             그 픽셀의 물건을 잰다 -> 중심 픽셀, 폭, 긴 변 방향(도)
  move x y 높이mm [방향도|keep] [물건높이mm]   손끝을 그 픽셀 위 탁자에서 높이mm 로. keep 은 집을 때 방향 유지
  grip mm                    두 손가락 사이를 mm 로
  stop --learned "글"        끝내고 숨겨 둔 정답으로 채점한다. 처음에 알았으면 좋았을 것을 적으면 LEARNED.md 에 쌓인다
move, grip, home, gesture 는 끝에 --note "글" 이 꼭 있어야 한다: 사진이나 답에서 무엇을 봤고 왜 이렇게 움직이는지 한두 문장.
move 와 grip 의 답에는 목표와 실제의 차이가 나온다. 차이가 크면 다음 명령 전에 이유를 생각한다.
"막힘"이 나오면 팔은 그 자리에 멈춘 상태다. 같은 쪽으로 다시 밀지 말고 올리거나 다른 길로 간다.
정답 위치는 stop 때만 나온다. 방향은 사진 기준: 0도 = 오른쪽, 90도 = 위.
팔은 실물 세팅(harness/arm_setup.py)을 따른다: 초기 자세, 관절 한계, 속도 상한. 탁자는 초기 자세의 팔이 보는 쪽에 있다.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "sim"), str(ROOT.parent)]  # 마지막은 rebot_moves 가 있는 저장소 맨 위
D = ROOT / "out/drive"
CMD, REP, LOG = D / "cmd.json", D / "reply.json", D / "log.jsonl"
LEARNED = ROOT / "LEARNED.md"
API_PORT = 8001  # rebot_moves 로 부를 때: --url http://127.0.0.1:8001
NEED_NOTE = ("move", "grip", "home", "gesture")
TILT = np.radians(40)
ZONES = {"red_cube": (0.49, -0.16), "blue_block": (0.49, 0.0), "yellow_cylinder": (0.49, 0.16)}


def brief():
    old = LEARNED.read_text().strip()[-4000:] if LEARNED.exists() else "아직 없음"
    return f"{__doc__.strip()}\n\n지난 시도에서 배운 점(참고만 한다. 지금 사진과 다르면 사진을 믿는다)\n{old}"


def send(args):
    if args[0] == "brief":
        return print(brief())
    text = {}
    for flag in ("--note", "--learned"):
        if flag in args:
            i = args.index(flag)
            text[flag[2:]] = " ".join(args[i + 1:i + 2]).strip()
            args = args[:i] + args[i + 2:]
    if args[0] in NEED_NOTE and not text.get("note"):
        raise SystemExit('움직이지 않았습니다. --note "무엇을 봤고 왜 이렇게 움직이는지" 를 붙이세요')
    if args[0] == "stop" and not text.get("learned"):
        raise SystemExit('채점하지 않았습니다. --learned "처음에 알았으면 좋았을 것" 을 붙이세요')
    if args[0] == "gesture":
        from rebot_moves.rebot import Robot, RobotError
        send(["home", "--note", text["note"]])
        robot = Robot(f"http://127.0.0.1:{API_PORT}")
        try:
            robot.gesture(args[1] if len(args) > 1 else "")
            reply = f"{args[1]}: {robot.moves[args[1]]['meaning']}"
        except RobotError as e:
            reply = f"못 했습니다: {e}"
        with LOG.open("a") as f:
            f.write(json.dumps({"at": time.strftime("%H:%M:%S"), "cmd": args, "note": text["note"], "reply": reply}, ensure_ascii=False) + "\n")
        return print(reply)
    i = time.time()
    REP.unlink(missing_ok=True)
    tmp = D / "cmd.tmp"
    tmp.write_text(json.dumps({"id": i, "args": args, **text}))
    tmp.rename(CMD)
    end = time.time() + 60
    while time.time() < end:
        if REP.exists():
            print(json.loads(REP.read_text())["text"])
            return
        time.sleep(0.05)
    raise SystemExit("답이 없습니다. serve 창이 떠 있는지 보세요")


def turn(p):
    """앞쪽이 +x 인 예전 장면의 좌표를 실물처럼 팔이 +y 를 보는 배치로 돌린다."""
    p = np.asarray(p, float)
    return np.stack([-p[..., 1], p[..., 0]], -1)


def scene(extra=None):
    import mujoco
    import pick_trial as T
    spec, r = mujoco.MjSpec.from_file(str(T.SCENE)), [np.sqrt(0.5), 0, 0, np.sqrt(0.5)]
    w = spec.worldbody

    def spin(o):
        o.pos = [-o.pos[1], o.pos[0], o.pos[2]]

    for i, (x, y) in enumerate(T.STICKERS):
        w.add_geom(name=f"sticker{i}", type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[0.008, 0.0005, 0],
                   pos=[x, y, T.TABLE_Z + 0.0006], rgba=[0.1, 0.9, 0.2, 1], contype=0, conaffinity=0)
    for o in [*w.geoms, *[b for b in w.bodies if b.name in ("task_table", *T.OBJ, "ik_target")]]:
        if o.name != "floor":
            spin(o)
            o.quat = r
    cam = next(c for c in w.cameras if c.name == "overhead_rgb")
    spin(cam)
    cam.alt.xyaxes = [0, 1, 0, -1, 0, 0]
    if extra:  # 시험에서 장애물을 더 놓을 때만 쓴다
        extra(w)
    # 로봇이 쓰는 카메라는 위 카메라 하나뿐이다. 손목 카메라는 화면도 모양도 없앤다
    for o in [*spec.cameras, *spec.geoms]:
        if o.name.startswith("wrist_"):
            spec.delete(o)
    return spec.compile()


def serve():
    import mujoco.viewer
    from harness import arm_setup
    from harness.gravity_b601rs import compensation_torques
    from harness.robot_api import RobotApi
    from harness.watch import Blocked, PushWatch
    import pick_trial as T
    from harness.backends import sim
    from harness.backends.sim import SimArm
    from harness.pick import Kinematics, Unreachable
    from harness.topview import Table, find, segment

    D.mkdir(parents=True, exist_ok=True)
    CMD.unlink(missing_ok=True)
    if LOG.exists() and LOG.stat().st_size:  # 지난 판 기록은 지우지 않고 옮겨 둔다
        (D / "logs").mkdir(exist_ok=True)
        LOG.rename(D / "logs" / time.strftime("%m%d_%H%M%S.jsonl", time.localtime(LOG.stat().st_mtime)))
    LOG.write_text("")
    arm, rng, kin = SimArm(scene()), np.random.default_rng(), Kinematics()
    kin.lo, kin.hi = np.maximum(kin.lo, arm_setup.LO), np.minimum(kin.hi, arm_setup.HI)
    arm.q_cmd[:6] = arm.d.qpos[arm.qadr[:6]] = arm_setup.pose("initial")
    spots = []
    while len(spots) < 3:
        s = np.array([rng.uniform(0.24, 0.40), rng.uniform(-0.2, 0.2)])
        if all(np.linalg.norm(s - o) > 0.11 for o in spots) and np.linalg.norm(T.STICKERS - s, axis=1).min() > 0.05:
            spots.append(s)
    for (name, (_, h)), s in zip(T.OBJ.items(), spots):
        a = rng.uniform(-np.pi, np.pi)
        arm.d.joint(f"{name}_freejoint").qpos[:] = [*turn(s), T.TABLE_Z + h / 2 + 0.001, np.cos(a / 2), 0, 0, np.sin(a / 2)]
    v = mujoco.viewer.launch_passive(arm.m, arm.d, show_left_ui=False, show_right_ui=False)
    from harness import front
    front.bring()
    v.cam.lookat[:], v.cam.distance, v.cam.azimuth, v.cam.elevation = (0, 0.3, 0.12), 1.15, 240, -38
    eye = mujoco.Renderer(arm.m, 480, 640)
    (D / "live.jpg").unlink(missing_ok=True)
    subprocess.Popen([str(ROOT / ".venv/bin/python"), str(ROOT / "sim/cam_window.py"), str(os.getpid())])
    step, tick = SimArm._step, [0, time.monotonic()]

    def shown():
        step(arm)
        tick[0] += 1
        if st["busy"]:
            watch.check(arm.q_cmd[:6], arm.d.qpos[arm.qadr[:6]], arm.d.qvel[arm.vadr[:6]], arm.m.opt.timestep)
        if tick[0] % 100 == 0:  # 위 카메라 창에 보낼 화면, 초당 10장
            eye.update_scene(arm.d, camera="overhead_rgb")
            cv2.imwrite(str(D / "live_new.jpg"), cv2.cvtColor(eye.render(), cv2.COLOR_RGB2BGR))
            (D / "live_new.jpg").rename(D / "live.jpg")
        if tick[0] % 16 == 0:
            if not v.is_running():
                raise SystemExit("창을 닫아 끝냈습니다")
            v.sync()
            tick[1] = max(tick[1] + 0.016, time.monotonic() - 0.1)
            time.sleep(max(0, tick[1] - time.monotonic()))

    sim.KP[:], sim.KD[:] = arm_setup.KP, arm_setup.KD
    arm.gravity, watch = compensation_torques, PushWatch(arm_setup.KP, arm_setup.KD)
    arm._step = shown
    st = {"table": None, "at": None, "turn": 0.0, "busy": False}

    def snap():
        img = cv2.imread(arm.snap(D / "raw.png"))
        big = cv2.resize(img, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        for p in range(50, 640, 50):
            c = (255, 255, 255) if p % 100 == 0 else (170, 170, 170)
            cv2.line(big, (2 * p, 0), (2 * p, 960), c, 1)
            cv2.putText(big, str(p), (2 * p + 3, 14), 0, 0.5, (0, 0, 0), 1)
            if p < 480:
                cv2.line(big, (0, 2 * p), (1280, 2 * p), c, 1)
                cv2.putText(big, str(p), (3, 2 * p - 3), 0, 0.5, (0, 0, 0), 1)
        cv2.imwrite(str(D / "view.png"), big)
        return img

    def line(a, b, yaw, q):
        out = []
        for s in np.linspace(0, 1, max(2, int(np.linalg.norm(b - a) / 0.015) + 1) + 1)[1:]:
            nq = kin.down(a + (b - a) * s, yaw, TILT, q)
            if np.abs(nq - q).max() > 0.4:
                raise Unreachable("가는 길에서 관절이 크게 꺾입니다")
            out.append(nq)
            q = nq
        return out

    def do(c, *a):
        if c == "home":
            go(arm_setup.pose("initial"))
            st["at"] = None
            return "초기 자세(도) " + str(np.degrees(arm.state()["q"]).round(1).tolist())
        if c in ("look", "see"):
            if c == "look":
                go(np.array([arm_setup.pose("initial")[0], *np.radians([30, 70, -45, 0, 0])]))  # 앞을 본 채 조금 접으면 탁자를 안 가린다
                st["at"] = None
            snap()
            return "사진 out/drive/view.png"
        if c == "calib":
            img, px = cv2.imread(str(D / "raw.png")), []
            for s in np.array(a, float).reshape(4, 2):
                m = cv2.moments(segment(img, s), True)
                px.append([m["m10"] / m["m00"], m["m01"] / m["m00"]])
            st["table"] = Table.fit(px, turn(T.STICKERS[:4]), turn(T.CAM_XY), T.CAM_H)
            return "좌표 맞춤. 스티커 중심 " + str(np.round(px, 1).tolist())
        if c == "grip":
            arm.gripper(float(a[0]) / 2000)
            want, got = float(a[0]), arm.state()["gripper"] * 2000
            return f"손가락 사이 목표 {want:.0f}mm, 실제 {got:.0f}mm" + (
                ". 닫다가 멈췄으니 무언가를 물었습니다" if got - want > 3 else "")
        if st["table"] is None:
            return "먼저 calib 이 필요합니다"
        if c == "find":
            f = find(cv2.imread(str(D / "raw.png")), (float(a[0]), float(a[1])), st["table"], float(a[2]) / 1000)
            return f"중심 픽셀 {np.round(f.px, 1).tolist()} 크기 {f.size[0]*1000:.0f}x{f.size[1]*1000:.0f}mm 긴 변 방향 {(np.degrees(f.yaw) - 90 + 90) % 180 - 90:.0f}도"
        if c == "move":
            xy = st["table"].to_robot([float(a[0]), float(a[1])], float(a[4]) / 1000 if len(a) > 4 else 0.0)
            h = float(a[2]) / 1000
            if h < 0.0195:
                return "거부: 20mm 보다 낮으면 기울인 손가락 모서리가 탁자에 닿습니다"
            goal, az = np.array([*xy, T.TABLE_Z + h]), np.arctan2(xy[1], xy[0])
            here, q = st["at"], arm.q_cmd[:6].copy()
            if here is not None and np.linalg.norm(goal[:2] - here[:2]) > 0.02 and min(goal[2], here[2]) < T.TABLE_Z + 0.07:
                return "거부: 옆으로 가려면 먼저 70mm 이상으로 올리세요"
            if len(a) > 3 and a[3] == "keep":
                yaw = az + st["turn"]
            elif len(a) > 3:
                yaw = np.radians(float(a[3]) + 90)
            else:
                yaw = st["yaw"]
            if here is not None and np.linalg.norm(goal[:2] - here[:2]) <= 0.02:
                for nq in line(here, goal, yaw, q):
                    follow(nq)
            else:
                ways, why = [], None
                for y in (yaw, yaw + np.pi):
                    try:
                        ways.append(kin.down(goal, y, TILT))
                    except Unreachable as e:
                        why = e
                if not ways:
                    raise why
                best = min(ways, key=lambda n: np.abs(n - q).max())
                go(best)
                y = kin.fk(best)[1][:, 1]  # 반 바퀴 돌려 잡았으면 방향도 그렇게 적어 둔다
                yaw = yaw if y[0] * np.cos(yaw) + y[1] * np.sin(yaw) > 0 else yaw + np.pi
            arm.hold(0.3)
            now = arm.d.qpos[arm.qadr[:6]].copy()
            watch.arrived(arm.q_cmd[:6], now, np.linalg.norm(kin.fk(now)[0] - goal))
            st.update(at=goal, yaw=yaw, turn=yaw - az)
            return f"도착: {gap(goal)}, 손가락 사이 {arm.state()['gripper']*2000:.0f}mm"
        if c == "stop":
            r = []
            for n, z in ZONES.items():
                e = np.linalg.norm(np.array(arm.body_pos(n))[:2] - turn(z))
                up = arm.d.body(n).xmat[8] > 0.95
                r.append(f"{n}: 칸 중심에서 {e*1000:.0f}mm, {'안' if e < 0.025 else '밖'}, {'서 있음' if up else '넘어짐'}")
            return "채점\n" + "\n".join(r)
        return "모르는 명령\n" + __doc__

    def gap(goal):
        """목표와 실제의 차이. 앞, 왼쪽, 위가 +."""
        q = arm.d.qpos[arm.qadr[:6]]
        p = kin.fk(q)[0]
        e, j = (p - goal) * 1000, np.degrees(q - arm.q_cmd[:6])
        left = ", ".join(f"J{i + 1} {v:+.1f}도" for i, v in enumerate(j) if abs(v) >= 0.2) or "없음"
        return (f"목표 앞 {goal[1]*100:.1f}cm 왼쪽 {-goal[0]*100:.1f}cm 높이 {(goal[2]-T.TABLE_Z)*1000:.0f}mm, "
                f"실제와의 차이 앞 {e[1]:+.1f} 왼쪽 {-e[0]:+.1f} 위 {e[2]:+.1f}mm, 관절에 남은 차이 {left}")

    def go(q):  # 부드러운 출발과 도착의 가장 빠른 순간(평균의 1.5배)도 속도 상한을 넘지 않게
        arm.move_joints(q, duration=max(0.8, 1.5 * np.abs(q - arm.q_cmd[:6]).max() / arm_setup.MAX_SPEED))

    def follow(nq):
        a = arm.q_cmd[:6].copy()
        n = max(120, int(np.abs(nq - a).max() / arm_setup.MAX_SPEED * 1000))
        for i in range(n):
            arm.q_cmd[:6] = a + (nq - a) * (i + 1) / n
            arm._step()

    do("home")
    snap()
    api = RobotApi(arm, API_PORT)
    print("준비됐습니다. 명령을 기다립니다", flush=True)
    while True:
        st["busy"] = api.tick(arm.m.opt.timestep)
        try:
            arm._step()
        except Blocked as e:
            arm.q_cmd[:6] = arm.d.qpos[arm.qadr[:6]]
            api.settle(f"막힘: {e}")
            print("API 로 움직이다", e, flush=True)
        st["busy"] = False
        if tick[0] % 50 == 0 and CMD.exists():
            api.busy = True
            msg = json.loads(CMD.read_text())
            c, note = msg["args"], msg.get("note") or msg.get("learned")
            CMD.unlink()
            if note:
                print(f"[{note}]", flush=True)
            try:
                st["busy"] = True
                text = do(*c)
            except Blocked as e:
                st["busy"] = False
                q = arm.d.qpos[arm.qadr[:6]].copy()
                arm.q_cmd[:6] = q  # 밀던 힘을 빼고 그 자리에 선다
                arm.hold(0.3)
                p = kin.fk(q)[0]
                st["at"] = p if st["at"] is not None or c[0] == "move" else None
                text = (f"막힘: {e}. 그 자리에 멈췄습니다. 지금 손끝 앞 {p[1]*100:.1f}cm 왼쪽 {-p[0]*100:.1f}cm "
                        f"높이 {(p[2]-T.TABLE_Z)*1000:.0f}mm")
            except (ValueError, TypeError, IndexError, KeyError) as e:
                text = f"못 했습니다: {type(e).__name__} {e}"
            finally:
                st["busy"] = api.busy = False
                api.settle()
            if c[0] == "stop" and msg.get("learned"):
                with LEARNED.open("a") as f:
                    f.write(f"- {time.strftime('%m/%d %H:%M')} {msg['learned']} (결과: {text.splitlines()[1:]})\n")
            print(">", *c, "\n ", text, flush=True)
            with LOG.open("a") as f:
                f.write(json.dumps({"at": time.strftime("%H:%M:%S"), "cmd": c, "note": note, "reply": text}, ensure_ascii=False) + "\n")
            tmp = D / "reply.tmp"
            tmp.write_text(json.dumps({"text": text}))
            tmp.rename(REP)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    serve() if sys.argv[1] == "serve" else send(sys.argv[1:])
