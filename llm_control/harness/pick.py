"""위에서 집기: 물건 위로 가서 곧게 내려가 집고, 들어 올려, 정한 곳에 놓는다.

reBot RS 는 손목 관절(joint4) 한계 때문에 높은 곳에서 집게를 완전히 수직으로 세우지 못한다.
그래서 집게 끝을 받침 바깥쪽으로 조금 기울이고(TILTS 가운데 되는 가장 작은 각), 이동 자체는 수직으로 한다.

팔은 state(), move_joints(q, duration), gripper(opening) 만 있으면 된다(SimArm 과 같은 이름).
관절 계산은 저장소의 rs_arm.xml 로 한다. 실물에서 처음 쓸 때는 사람이 범위 밖에 있는지 확인하고 speed 를 낮춘다.
tcp_offset: 사람이 잰 손끝 점이 모델의 tcp 와 다를 때 그 차이(tcp 좌표계, m). 짐작해서 넣지 않는다.
"""
import mujoco
import numpy as np

from harness.backends.sim import ARM, ROOT

ARM_XML = ROOT / "vendor/ReBot_Arm_DigitalTwin_RS/rebotarm_ros2_RS/src/rebotarm_mujoco_rs/models/rs_arm.xml"


TILTS = np.radians([0, 10, 20, 30, 40, 50])
FINGER_HALF = 0.021  # 손가락 폭의 절반(m). 기울이면 아래쪽 모서리가 그만큼 먼저 탁자에 닿는다


class Unreachable(ValueError):
    pass


class Kinematics:
    def __init__(self, xml=ARM_XML, tcp_offset=(0, 0, 0)):
        self.m = mujoco.MjModel.from_xml_path(str(xml))
        self.d = mujoco.MjData(self.m)
        ids = [self.m.joint(n).id for n in ARM]
        self.qa, self.va = self.m.jnt_qposadr[ids], self.m.jnt_dofadr[ids]
        self.lo, self.hi = self.m.jnt_range[ids].T
        self.sid = self.m.site("tcp").id
        self.off = np.asarray(tcp_offset, float)
        self._grid = {}

    def fk(self, q):
        self.d.qpos[self.qa] = q
        mujoco.mj_forward(self.m, self.d)
        R = self.d.site_xmat[self.sid].reshape(3, 3).copy()
        return self.d.site_xpos[self.sid] + R @ self.off, R

    def _seeds(self, r, z, tilt, n=4):
        """몸을 앞으로 향한 채(joint1=0) 그 거리, 높이, 기울기에 가장 가까운 자세 몇 개."""
        if tilt not in self._grid:
            rows = []
            for a in np.arange(self.lo[1], self.hi[1], 0.08):
                for b in np.arange(self.lo[2], self.hi[2], 0.08):
                    c = a - b - (np.pi / 2 - tilt)
                    if self.lo[3] <= c <= self.hi[3]:
                        p, _ = self.fk([0, a, b, c, 0, 0])
                        rows.append((p[0], p[2], a, b, c))
            self._grid[tilt] = np.array(rows)
        g = self._grid[tilt]
        d = np.hypot(g[:, 0] - r, g[:, 1] - z)
        return g[np.argsort(d)[:n], 2:] if d.min() < 0.06 else []

    def _solve(self, pos, R, q):
        q, jp, jr = np.array(q, float), np.zeros((3, self.m.nv)), np.zeros((3, self.m.nv))
        for _ in range(80):
            p, Rc = self.fk(q)
            ep = pos - p
            er = 0.5 * sum(np.cross(Rc[:, i], R[:, i]) for i in range(3))
            if np.linalg.norm(ep) < 3e-4 and np.linalg.norm(er) < 3e-3 and np.trace(Rc.T @ R) > 2.9:
                return q
            mujoco.mj_jac(self.m, self.d, jp, jr, p, int(self.m.site_bodyid[self.sid]))
            J, e = np.vstack([jp[:, self.va], jr[:, self.va]]), np.r_[ep, er]
            free = np.ones(6, bool)
            for _ in range(3):  # 한계에 붙은 관절이 더 밀려고 하면 빼고 다시 푼다
                Jf = J * free
                dq = Jf.T @ np.linalg.solve(Jf @ Jf.T + 1e-5 * np.eye(6), e)
                stuck = ((q <= self.lo + 1e-6) & (dq < 0)) | ((q >= self.hi - 1e-6) & (dq > 0))
                if not (stuck & free).any():
                    break
                free &= ~stuck
            q = np.clip(q + np.clip(dq, -0.2, 0.2), self.lo, self.hi)
        return None

    def down(self, xyz, yaw, tilt=0.0, seed=None):
        """손끝이 xyz 에서 아래를 보는 관절각. 안 되면 Unreachable.

        yaw: 두 손가락이 벌어지는 방향(rad). tilt: 집게를 받침 바깥쪽으로 기울인 각(rad).
        """
        xyz = np.asarray(xyz, float)
        az = np.arctan2(xyz[1], xyz[0])
        x, y = np.array([0, 0, -1.0]), np.array([np.cos(yaw), np.sin(yaw), 0])
        R = np.column_stack([x, y, np.cross(x, y)])
        axis = np.array([np.sin(az), -np.cos(az), 0])  # 아래를 보던 집게 끝을 바깥쪽으로 돌리는 축
        K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
        R = (np.eye(3) + np.sin(tilt) * K + (1 - np.cos(tilt)) * K @ K) @ R
        if seed is not None:
            q = self._solve(xyz, R, seed)
            if q is not None:
                return q
        roll = (az + np.pi / 2 - yaw + np.pi) % (2 * np.pi) - np.pi
        for a, b, c in self._seeds(np.hypot(*xyz[:2]), xyz[2], tilt):
            for r in (roll, -roll):
                q = self._solve(xyz, R, [np.clip(-az, self.lo[0], self.hi[0]), a, b, c, 0, r])
                if q is not None:
                    return q
        raise Unreachable(f"집게를 아래로 하고 닿을 수 없는 자리: xyz={np.round(xyz, 3).tolist()} "
                          f"yaw={yaw:.2f} 기울기={np.degrees(tilt):.0f}도")


class Picker:
    def __init__(self, arm, table_z, kin=None, clear=0.05, speed=0.15, open_max=0.05):
        """table_z: 탁자 윗면 높이(로봇 좌표, m). clear: 물건 윗면 위로 띄우는 거리. speed: 손끝 속도(m/s)."""
        self.arm, self.table_z, self.kin = arm, table_z, kin or Kinematics()
        self.clear, self.speed, self.open_max = clear, speed, open_max

    def _q(self):
        return np.array(self.arm.state()["q"])

    def _joint_move(self, q):
        self.arm.move_joints(q, duration=max(1.0, float(np.abs(q - self._q()).max()) / 0.8))

    def _line(self, start, end, yaw, tilt, q):
        """곧은 선으로 이동할 관절각 목록. 먼저 전부 풀어 보고, 하나라도 안 되면 움직이기 전에 멈춘다."""
        out, n = [], max(2, int(np.ceil(np.linalg.norm(np.subtract(end, start)) / 0.02)))
        for s in np.linspace(0, 1, n + 1)[1:]:
            nq = self.kin.down(np.add(start, np.subtract(end, start) * s), yaw, tilt, q)
            if np.abs(nq - q).max() > 0.5:
                raise Unreachable("곧게 내려가는 길에서 관절이 갑자기 크게 꺾입니다")
            out.append(nq)
            q = nq
        return out

    def plan(self, xy, yaw, grip_h, top_h, tilts=TILTS):
        """탁자에서 grip_h 높이까지 내려갈 길. (위 자세, 내려가는 관절각 목록, 기울기)"""
        err, now = None, self._q()
        for tilt in tilts:
            low = max(grip_h, 0.006 + FINGER_HALF * np.sin(tilt))
            found = []
            for y in (yaw, yaw + np.pi):  # 두 손가락은 같아서 반 바퀴 돌려 잡아도 된다
                try:
                    q_hi = self.kin.down([*xy, self.table_z + top_h + self.clear], y, tilt)
                    path = self._line([*xy, self.table_z + top_h + self.clear], [*xy, self.table_z + low], y, tilt, q_hi)
                    found.append((np.abs(q_hi - now).max(), q_hi, path, tilt))
                except Unreachable as e:
                    err = e
            if found:
                return min(found, key=lambda f: f[0])[1:]
        raise err

    def _follow(self, qs, step=0.02):
        for q in qs:
            self.arm.move_joints(q, duration=step / self.speed)

    def pick(self, xy, long_yaw, width, height, goal=None, goal_height=None):
        """물건을 집어 들어 올린다. 짧은 변을 잡는다. 잡았으면 True.

        long_yaw: 긴 변 방향(rad), width: 짧은 변(m), height: 물건 높이(m).
        goal: 놓을 자리를 알면 준다. 두 자리 모두에서 되는 기울기로 집어야 놓을 때 넘어지지 않는다.
        goal_height: place 에 줄 높이(기본은 height).
        """
        opening = width / 2 + 0.012
        if opening > self.open_max:
            raise Unreachable(f"물건 폭 {width * 100:.1f}cm 는 집게에 비해 넓습니다")
        yaw, gh = long_yaw + np.pi / 2, goal_height or height
        for tilt in TILTS:
            try:
                q_hi, path, self.tilt = self.plan(xy, yaw, height * 0.4, height, [tilt])
                self.turn = yaw - np.arctan2(xy[1], xy[0])  # 받침에서 본 손가락 방향. 놓을 때도 같게 둔다
                if goal is not None:
                    self.plan(goal, np.arctan2(goal[1], goal[0]) + self.turn, gh * 0.4 + 0.01, gh, [tilt])
                break
            except Unreachable as e:
                err = e
        else:
            raise err
        self.arm.gripper(opening)
        self._joint_move(q_hi)
        self._follow(path)
        self.arm.gripper(0.0)
        self._follow([*path[-2::-1], q_hi])
        return self.holding(width)

    def holding(self, width):
        """집게가 물건 폭의 절반 가까이에서 멈췄으면 잡은 것이다. 최종 판정은 탑뷰 사진으로 한다."""
        return self.arm.state()["gripper"] > width / 2 * 0.5

    def place(self, xy, height, yaw=None, drop=0.01):
        """들고 있는 물건을 xy 에 놓는다. height: 물건 높이(그릇이면 그릇 높이까지 더한다)."""
        if yaw is None:  # 받침에서 본 방향과 기울기를 집을 때와 같게 하면 물건이 똑바로 선 채 놓인다
            yaw = np.arctan2(xy[1], xy[0]) + self.turn
        q_hi, path, _ = self.plan(xy, yaw, height * 0.4 + drop, height, [self.tilt])
        self._joint_move(q_hi)
        self._follow(path)
        self.arm.gripper(self.open_max)
        self._follow([*path[-2::-1], q_hi])
