"""로봇 없이 하는 점검: python3 test_rebot.py   (가짜 대시보드를 띄워 거절과 손 떼기를 확인한다)"""
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from live import Live
from rebot import Robot, RobotError

HOME = [-90.6, 41.0, 49.9, -48.9, 0.8, -0.3, 0]
REST = [-88.2, 0, 0, 0.3, -2.0, 1.0, 0]
LIMITS = [(-150, 150), (0, 180), (0, 180), (-90, 90), (-90, 90), (-90, 90), (0, 345)]
QUICK = {"t": {"meaning": "시험", "steps": [{"t": 0.3, "q": [0, 0, 0, 8, 0, 0], "grip": 0.2}, {"t": 0.3, "q": [0] * 6}]},
         "far": {"meaning": "한계 밖", "steps": [{"t": 1, "q": [0, -60, 0, 0, 0, 0]}]}}


class Fake:
    """명령을 받은 즉시 그 자리로 가는 로봇."""

    def __init__(self, mode="sim"):
        self.mode, self.status, self.target, self.speed, self.sent, self.interrupt = mode, "enabled", list(HOME), 20.0, [], None
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): ...

            def reply(self, body):
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.reply({"initial": HOME, "rest": REST} if self.path == "/api/pose" else fake.state())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.speed = body.get("speed", fake.speed)
                if self.path == "/api/move":
                    fake.sent.append(body["targets"])
                    for i, v in body["targets"].items():
                        fake.target[int(i)] = v
                    if len(fake.sent) == 4 and fake.interrupt:
                        fake.interrupt()
                elif self.path in ("/api/enable", "/api/disable"):
                    fake.status = "enabled" if self.path == "/api/enable" else "ready"
                    fake.off_at = list(fake.target)
                elif self.path == "/api/hold":
                    fake.holds += 1
                self.reply(fake.state())

        self.holds = 0
        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.robot = Robot(f"http://127.0.0.1:{self.server.server_port}", QUICK)

    def state(self):
        return {"status": self.status, "mode": self.mode, "moving": False, "message": "", "speed": self.speed,
                "joints": [{"name": f"J{i + 1}", "min": lo, "max": hi, "pos": t, "target": t, "cmd": t}
                           for i, (t, (lo, hi)) in enumerate(zip(self.target, LIMITS))]}


class Gesture(unittest.TestCase):
    def fake(self, mode="sim"):
        f = Fake(mode)
        self.addCleanup(f.server.server_close)
        self.addCleanup(f.server.shutdown)
        return f

    def refuses(self, fake, text, *a, sent=0, **k):
        with self.assertRaises(RobotError) as e:
            fake.robot.gesture(*a, **k)
        self.assertIn(text, str(e.exception))
        self.assertEqual(len(fake.sent), sent)

    def test_plays_and_comes_back(self):
        f = self.fake()
        f.robot.gesture("t")
        self.assertAlmostEqual(max(t["3"] for t in f.sent), -40.9, places=1)
        self.assertEqual([round(v, 1) for v in f.target[:6]], HOME[:6])
        self.assertEqual(f.speed, 20.0)  # 속도 설정을 되돌려 놓는다

    def test_refuses_before_moving(self):
        self.refuses(self.fake(), "없습니다", "??")
        self.refuses(self.fake(), "한계", "far")
        f = self.fake()
        f.status = "ready"
        self.refuses(f, "ready 로 먼저 켜세요", "t")
        f = self.fake()
        f.target[1] += 10
        self.refuses(f, "대기 자세가 아닙니다", "t")

    def test_real_robot_needs_a_person_and_uses_real_defaults(self):
        f = self.fake("real")
        self.refuses(f, "실물", "t")
        f.robot.gesture("t", confirmed=True)
        self.assertAlmostEqual(max(t["3"] for t in f.sent), -40.9, places=1)  # 원래 크기(REAL_SIZE)
        self.assertTrue(all("6" not in t for t in f.sent))  # 집게는 그대로

    def test_lets_go_when_someone_else_takes_over(self):
        f = self.fake()
        f.interrupt = lambda: f.target.__setitem__(0, -80)
        self.refuses(f, "손을 뗍니다", "t", sent=4)
        f = self.fake()
        f.interrupt = lambda: setattr(f, "status", "ready")
        self.refuses(f, "토크가 꺼져", "t", sent=4)

    def test_every_move_in_the_file_fits_the_arm(self):
        f = self.fake()
        r = Robot(f.robot.url)
        for name in r.moves:
            for size in (0.5, 1.0):
                plan = r._plan(name, f.state(), HOME[:6], size, 1.0, True)
                fastest = max(abs(a - b) for p, q in zip(plan, plan[1:]) for a, b in zip(p[:6], q)) / 0.05
                self.assertLess(fastest, 60, name)
                if not r.moves[name].get("loop"):  # 되풀이 동작은 다음 동작이나 finish 가 끝낸다
                    self.assertEqual([round(v, 1) for v in plan[-1][:6]], HOME[:6], name)

    # ---- 켜고 끄기
    def test_ready_then_off(self):
        f = self.fake("real")
        f.status, f.target = "ready", list(REST[:6]) + [169.5]
        with self.assertRaisesRegex(RobotError, "실물"):
            f.robot.ready()
        self.assertEqual((f.status, len(f.sent)), ("ready", 0))
        f.robot.ready(confirmed=True)
        self.assertEqual([round(v, 1) for v in f.target[:6]], HOME[:6])
        f.robot.off()
        self.assertEqual(f.status, "ready")
        self.assertEqual([round(v, 1) for v in f.off_at[:6]], REST[:6])  # 접은 자세에서만 힘을 뺀다
        self.assertEqual(f.target[6], 169.5)  # 집게는 그대로

    def test_never_cuts_torque_when_not_folded(self):
        f = self.fake()
        state = f.state

        def stuck():  # 팔꿈치가 걸려 끝까지 접히지 않는다
            s = state()
            s["joints"][2]["pos"] = max(8.0, s["joints"][2]["pos"])
            return s

        f.state = stuck
        with self.assertRaisesRegex(RobotError, "끄지 않았습니다"):
            f.robot.off()
        self.assertEqual(f.status, "enabled")

    def test_stops_when_something_blocks_the_arm(self):
        f = self.fake()
        state = f.state
        f.state = lambda: {**state(), "joints": [{**j, "pos": j["pos"] if i != 2 else max(30.0, j["pos"])} for i, j in enumerate(state()["joints"])]}
        with self.assertRaisesRegex(RobotError, "뒤처져"):
            f.robot.off()
        self.assertEqual((f.status, f.holds), ("enabled", 1))

    def test_does_not_start_from_an_unknown_pose(self):
        f = self.fake()
        f.target[1] = 90
        for act in (f.robot.ready, f.robot.off):
            with self.assertRaises(RobotError):
                act()
        self.assertEqual((f.status, len(f.sent)), ("enabled", 0))

    def test_live_off_waits_for_the_gesture(self):
        f, live = self.live()
        live.gesture("think")
        time.sleep(0.4)
        live.off()
        self.assertEqual([round(v, 1) for v in f.off_at[:6]], REST[:6])
        with self.assertRaises(RobotError):
            live.gesture("ack")

    # ---- 실시간으로 끼워 넣기
    def live(self, mode="sim", **k):
        f = self.fake(mode)
        return f, Live(Robot(f.robot.url), **k)

    def test_live_returns_at_once_and_blends_into_the_next(self):
        f, live = self.live()
        t = time.monotonic()
        live.gesture("ack")
        self.assertLess(time.monotonic() - t, 0.3)
        time.sleep(0.4)
        self.assertEqual(live.playing, "ack")
        live.gesture("think")
        time.sleep(0.8)
        live.finish()
        self.assertIsNone(live.playing)
        self.assertEqual([round(v, 1) for v in f.target[:6]], HOME[:6])
        rows = [t["3"] for t in f.sent]
        v = [(b - a) / 0.05 for a, b in zip(rows, rows[1:])]
        self.assertLess(max(map(abs, v)), 60)
        self.assertLess(max(abs(b - a) for a, b in zip(v, v[1:])), 25)  # 이어 붙인 곳에서 덜컥하지 않는다

    def test_live_stop_wins_and_needs_home_to_restart(self):
        f, live = self.live()
        live.gesture("think")
        time.sleep(0.4)
        live.stop()
        n = len(f.sent)
        time.sleep(0.3)
        self.assertEqual(len(f.sent), n)
        self.assertGreaterEqual(f.holds, 1)
        with self.assertRaisesRegex(RobotError, "정지한 상태"):
            live.gesture("ack")
        live.home()
        live.gesture("ack")

    def test_stop_cuts_into_folding_and_keeps_torque(self):
        f, live = self.live()
        t = threading.Thread(target=lambda: self.assertRaises(RobotError, live.off), daemon=True)
        t.start()
        time.sleep(0.8)
        at = time.monotonic()
        live.stop()
        self.assertLess(time.monotonic() - at, 0.5)  # 접기가 끝날 때까지 기다리지 않는다
        t.join(3)
        self.assertEqual(f.status, "enabled")  # 접다 만 팔의 힘을 빼지 않는다
        self.assertNotAlmostEqual(f.target[1], REST[1], places=0)

    def test_live_refuses_while_holding_and_without_permission(self):
        f, live = self.live()
        state = f.state
        f.state = lambda: {**state(), "joints": state()["joints"][:6] + [{**state()["joints"][6], "pos": 120}]}
        with self.assertRaisesRegex(RobotError, "쥐고"):
            live.gesture("ack")
        f, live = self.live("real")
        with self.assertRaisesRegex(RobotError, "허락"):
            live.gesture("ack")
        f, live = self.live("real", real_minutes=1)
        live.gesture("ack")


if __name__ == "__main__":
    unittest.main()
