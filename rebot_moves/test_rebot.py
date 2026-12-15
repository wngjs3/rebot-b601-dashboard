"""로봇 없이 하는 점검: python3 test_rebot.py   (가짜 대시보드를 띄워 거절과 손 떼기를 확인한다)"""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from rebot import Robot, RobotError

HOME = [-90.6, 41.0, 49.9, -48.9, 0.8, -0.3, 0]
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
                self.reply({"initial": HOME} if self.path == "/api/pose" else fake.state())

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.speed = body.get("speed", fake.speed)
                if self.path == "/api/move":
                    fake.sent.append(body["targets"])
                    for i, v in body["targets"].items():
                        fake.target[int(i)] = v
                    if len(fake.sent) == 4 and fake.interrupt:
                        fake.interrupt()
                self.reply(fake.state())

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
        self.refuses(f, "토크", "t")
        f = self.fake()
        f.target[1] += 10
        self.refuses(f, "초기 자세가 아닙니다", "t")

    def test_real_robot_needs_a_person_and_starts_small(self):
        f = self.fake("real")
        self.refuses(f, "실물", "t")
        f.robot.gesture("t", confirmed=True)
        self.assertAlmostEqual(max(t["3"] for t in f.sent), -44.9, places=1)  # 절반 크기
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
                self.assertEqual([round(v, 1) for v in plan[-1][:6]], HOME[:6], name)


if __name__ == "__main__":
    unittest.main()
