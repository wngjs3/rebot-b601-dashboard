"""Local-only viewer. The phone LAN port accepts encrypted /wave packets only."""
import argparse
from collections import deque
import json
import mimetypes
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer

import bridge

sys.path.insert(0, str(bridge.MOVES))
from test_rebot import Fake, HOME

WEB = Path(__file__).resolve().parent / "web"
THREE = WEB / "node_modules/three"
ARM = WEB.parents[1] / "static/rebot_rs"
FILES = {"/"+name: WEB/name for name in ("app.js", "robot.js", "style.css", "glasses.svg")}
FILES.update({
    "/": WEB / "index.html",
    "/three.module.min.js": THREE / "build/three.module.min.js",
    "/three.core.min.js": THREE / "build/three.core.min.js",
    "/STLLoader.js": THREE / "examples/jsm/loaders/STLLoader.js",
    "/OrbitControls.js": THREE / "examples/jsm/controls/OrbitControls.js",
    "/arm.urdf": ARM / "rebot_rs.urdf",
})
FILES.update({"/meshes/"+p.name: p for p in (ARM/"meshes").glob("*.STL")})


def command(*args):
    try:
        return subprocess.check_output(args, text=True, timeout=4,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


class InputError(Exception):
    """A setup message suitable for display in the browser."""


def hand_overlay(batch):
    """Optional wrist and finger points stay local, indexed to the original frames."""
    hands = batch.get("hands")
    if not isinstance(hands, list) or len(hands) != 9:
        return []
    for hand in hands:
        if not isinstance(hand, list) or len(hand) not in (0, 21):
            return []
        for point in hand:
            if not isinstance(point, list) or len(point) not in (0, 2):
                return []
            if any(type(v) not in (int, float) or not 0 <= v <= 1 for v in point):
                return []
    return hands


class PhoneInput:
    def __init__(self, studio):
        self.studio = studio

    def decide(self, batch):
        return self.studio.submit("meta", batch)


class Studio:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.fake = Fake()
        self.fake.sent = deque(maxlen=300)
        self.mcp = bridge.Team(f"http://127.0.0.1:{self.fake.server.server_port}")
        self.gate = bridge.Gate(self.mcp)
        self.phone = self.receiver = None
        self.until = self.offset = 0
        self.recent = None
        self.burst_id = 0
        self.state = dict(phase="idle", source="", decision="", message="", count=0,
                          gesture="", waves=0, nods=0,
                          phone="off", available=bool(os.getenv("OPENAI_API_KEY")))
        self.running = True
        threading.Thread(target=self.monitor, daemon=True).start()

    def monitor(self):
        while self.running:
            if self.recent and time.monotonic() >= self.recent[0]:
                self.recent = None
            if self.receiver and time.monotonic() >= self.until:
                with self.lock:
                    if self.receiver and time.monotonic() >= self.until:
                        self.stop_phone()
            if self.state["phase"] == "moving" and self.lock.acquire(False):
                try:
                    status = self.mcp.tool("robot_status")
                    if f"지금: {self.state['gesture']}." not in status:
                        home = all(abs(a-b)<.05 for a,b in zip(self.fake.target, HOME))
                        if "지금: 쉬는 중." in status and home:
                            self.state.update(phase="done", message="동작을 마치고 시작 자세로 돌아왔습니다.")
                        else:
                            self.state.update(phase="error", message="시작 자세 복귀를 확인하지 못했습니다.")
                except Exception:
                    self.state.update(phase="error", message="MCP 응답을 확인하지 못했습니다.")
                finally:
                    self.lock.release()
            time.sleep(.20)

    def snapshot(self):
        now = time.monotonic()
        return dict(self.state, angles=list(self.fake.target)[:6],
                    mcp=self.mcp.p.poll() is None, burst=self.burst_id if self.recent else 0,
                    remaining=max(0, int(self.until-now)), calls=self.gate.calls,
                    cooldown=max(0, round(self.gate.cool-now, 1)))

    def submit(self, source, batch=None):
        if not self.lock.acquire(False):
            return "이전 요청 처리 중"
        try:
            if self.state["phase"] == "moving":
                return "이미 동작 중입니다"
            if source == "preview" and self.receiver:
                return "안경 연결 중에는 자동 감지 전용입니다."
            auto = source == "meta" and batch.get("automatic") is True
            self.state.update(source=source, decision="", gesture="", message="", phase="receiving")
            if source == "preview":
                name = batch.get("gesture","wave") if isinstance(batch,dict) else "wave"
                self.mcp.gesture(name)
                message = "MCP 미리보기"
            else:
                if not self.state["available"]:
                    raise InputError("Mac에서 OPENAI_API_KEY를 설정하고 다시 시작하세요.")
                if source == "meta" and (not self.receiver or time.monotonic() >= self.until):
                    raise InputError("안경 세션이 만료됐습니다.")
                if source == "webcam":
                    batch = dict(id=secrets.token_hex(12), at=time.time(), frames=batch)
                self.gate.offset = self.offset if source == "meta" else 0
                self.gate.deadline = self.until if source == "meta" else float("inf")
                if self.gate.calls >= 10:
                    raise InputError("10회 판정 한도에 도달했습니다. 서버를 다시 시작하세요.")
                def observe(event):
                    if event == "analyzing":
                        self.state.update(phase="analyzing")
                    else:
                        self.state.update(decision=event)
                        if source == "meta":
                            self.burst_id += 1
                            self.recent = (time.monotonic()+18, batch["frames"], hand_overlay(batch))
                message = self.gate.decide(batch, observe, webcam=source=="webcam")
                if auto and self.state["decision"] == "NONE":
                    self.gate.cool = time.monotonic() + 4
                if not message.startswith("테스트 로봇"):
                    self.state.update(phase="none" if self.state["decision"]=="NONE" else "held",
                                      message=message)
                    if auto and self.state["decision"] == "NONE":
                        return "NONE" if self.gate.calls < 10 else "판정 한도 도달 · 자동 감지 종료"
                    return message
                name = bridge.GESTURES[self.state["decision"]]
                self.state["count"] += 1
                self.state["nods" if name == "nod" else "waves"] += 1
            self.state.update(phase="moving", gesture=name,
                              message="끄덕이는 중" if name=="nod" else "인사 중")
            if auto:
                return self.state["decision"] if self.gate.calls < 10 else "동작 시작 · 판정 한도 도달"
            return message
        except Exception as exc:
            print("Request failed:", type(exc).__name__, flush=True)
            message = str(exc) if isinstance(exc, InputError) else "판정 또는 MCP 요청 실패 · Mac 콘솔을 확인하세요."
            self.state.update(phase="error", message=message)
            return message
        finally:
            self.lock.release()

    def connect(self):
        if not self.state["available"]:
            return "Mac에서 OPENAI_API_KEY를 설정하세요."
        if self.receiver:
            return "이미 연결을 요청했습니다."
        if self.gate.calls >= 10:
            return "판정 한도에 도달했습니다. 서버를 다시 시작하세요."
        ids = [self.args.iphone] if self.args.iphone else command("idevice_id","-l").splitlines()
        if len(ids) != 1:
            return "잠금 해제한 iPhone 한 대를 USB로 연결하세요. 자동 검색에는 idevice_id가 필요합니다."
        host = self.args.host or command("ipconfig","getifaddr","en0")
        if not host:
            return "Mac의 Wi-Fi 주소를 확인하세요. --host로 직접 지정할 수 있습니다."
        try:
            self.offset = bridge.phone_offset(ids[0])
            receiver = HTTPServer((host,18768), bridge.Receiver)
        except OSError:
            return "Mac의 주소와 18768 포트를 확인하세요. 기존 수신기가 실행 중일 수 있습니다."
        key = bridge.AESGCM.generate_key(bit_length=256)
        receiver.cipher = bridge.AESGCM(key)
        receiver.gate = PhoneInput(self)
        self.receiver = receiver
        self.until = time.monotonic()+900
        self.state.update(phone="opening")
        threading.Thread(target=receiver.serve_forever, daemon=True).start()

        def status(event):
            if self.receiver is receiver and self.state["phone"] != "launch-error":
                self.state.update(phone=event)
        try:
            self.phone = bridge.launch_phone(ids[0], host, key, True, status, automatic=True)
        except OSError:
            self.stop_phone()
            return "Xcode에서 iPhone 연결을 확인하세요."
        return ""

    def stop_phone(self):
        receiver, self.receiver = self.receiver, None
        self.state.update(phone="off")
        self.until = 0
        self.recent = None
        if receiver:
            receiver.shutdown()
            receiver.server_close()
        if self.phone and self.phone.poll() is None:
            self.phone.terminate()
        self.phone = None

    def shutdown(self):
        self.running = False
        with self.lock:
            self.stop_phone()
            self.mcp.close()
        self.fake.server.shutdown()
        self.fake.server.server_close()


class Viewer(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, *, kind="application/json", status=200):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        return self.headers.get("Host") in self.server.hosts

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        app = self.server.studio
        if self.path == "/state":
            return self.reply(app.snapshot())
        if self.path in ("/burst","/overlay"):
            burst = app.recent
            if not burst or burst[0] <= time.monotonic():
                return self.reply([])
            if self.path == "/overlay":
                return self.reply(dict(frames=burst[1], hands=burst[2]))
            return self.reply(burst[1])
        path = FILES.get(self.path)
        if not path or not path.is_file():
            return self.send_error(404)
        self.reply(path.read_bytes(), kind=mimetypes.guess_type(path)[0] or "application/octet-stream")

    def do_POST(self):
        if (not self.allowed() or self.headers.get("Origin") != "http://"+self.headers["Host"]
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        app = self.server.studio
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n < 3000000:
                raise ValueError
            self.connection.settimeout(5)
            data = json.loads(self.rfile.read(n))
        except (ValueError, TypeError, OSError):
            return self.send_error(400)
        if self.path in ("/connect","/disconnect"):
            if not app.lock.acquire(False):
                return self.reply(dict(error="이전 요청 처리 중"), status=409)
            try:
                error = app.connect() if self.path=="/connect" else app.stop_phone()
            finally:
                app.lock.release()
            return self.reply(dict(error=error), status=400 if error else 200)
        if self.path not in ("/preview","/webcam"):
            return self.send_error(404)
        result = app.submit(self.path[1:],data)
        return self.reply(dict(message=result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--iphone",help="paired iPhone UDID (default: one USB device)")
    parser.add_argument("--host",help="Mac LAN address for encrypted iPhone uploads")
    args = parser.parse_args()
    if not FILES["/three.module.min.js"].is_file():
        sys.exit("Run pnpm --dir wave_bridge/web install --frozen-lockfile")
    with ThreadingHTTPServer(("127.0.0.1",args.port), Viewer) as server:
        server.hosts = {f"{host}:{args.port}" for host in ("rebot-wave.localhost","127.0.0.1","localhost")}
        server.studio = Studio(args)
        print(f"http://rebot-wave.localhost:{args.port} · simulation only",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.studio.shutdown()


if __name__ == "__main__":
    main()
