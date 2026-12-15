"""이디스에게 목소리로 말 걸기. 먼저 진행자(edith.py)를 켜 둔다.

켜기:  ./edith/listen.sh
키:    스페이스  누르고 말하고, 다시 누르면 보낸다 (이디스가 말하는 중에 눌러도 된다)
       s         바로 정지      h  대기 자세로 돌아가 다시 시작      q  끝내기

마이크 -> 맥 안에서 받아쓰기(faster-whisper) -> 아스트라(codex app-server, 계속 켜 둠) -> edith 도구
"멈춰"는 아스트라를 기다리지 않고 바로 정지로 보낸다. 실물 팔에서는 그래도 비상 정지를 누를 사람이 있어야 한다.
"""
import argparse
import json
import os
import queue
import re
import select
import subprocess
import sys
import termios
import threading
import time
import tty
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
STOP = re.compile(r"멈춰|멈처|멈추|멈줘|그만|정지|스톱|스탑|stop", re.I)
RATE = 16000


def say_line(*a):
    print(*a, end="\r\n", flush=True)


class Edith:
    def __init__(self, url):
        self.url = url

    def post(self, path, body=None, timeout=5):
        try:
            r = urllib.request.Request(self.url + path, json.dumps(body or {}).encode())
            return json.load(urllib.request.urlopen(r, timeout=timeout))
        except urllib.error.HTTPError as e:
            return json.loads(e.read() or b"{}")
        except OSError as e:
            return {"error": f"진행자에 닿지 않습니다: {e}"}


class Astra:
    """codex app-server 하나를 켜 두고 같은 대화를 이어 간다."""

    def __init__(self, url, model, effort):
        tool = {t: {"approval_mode": "approve"} for t in ("edith", "edith_stop", "edith_status")}
        self.log = open(HERE.parent / "out/listen_codex.log", "w") if (HERE.parent / "out").is_dir() else subprocess.DEVNULL
        self.p = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True, cwd=HERE)
        self.n, self.wait, self.lock = 0, {}, threading.Lock()
        self.turn, self.sent, self.idle = None, 0.0, threading.Event()
        self.idle.set()
        threading.Thread(target=self._read, daemon=True).start()
        self.call("initialize", {"clientInfo": {"name": "edith-listen", "version": "1"}})
        self._write({"method": "initialized"})
        r = self.call("thread/start", {
            "model": model, "cwd": str(HERE), "sandbox": "read-only", "approvalPolicy": "never", "ephemeral": True,
            "config": {"model_reasoning_effort": effort,
                       "mcp_servers": {"edith": {"command": sys.executable, "args": [str(HERE / "edith_mcp.py"), url], "tools": tool}}}})
        self.thread, self.effort = r["thread"]["id"], effort

    def _write(self, m):
        with self.lock:
            self.p.stdin.write(json.dumps(m, ensure_ascii=False) + "\n")
            self.p.stdin.flush()

    def call(self, method, params, timeout=40):
        with self.lock:
            self.n += 1
            n = self.n
        q = self.wait[n] = queue.Queue()
        self._write({"id": n, "method": method, "params": params})
        try:
            m = q.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeError(f"Codex 가 {method} 에 답하지 않습니다") from None
        if "error" in m:
            raise RuntimeError(f"{method}: {m['error'].get('message')}")
        return m["result"]

    def _read(self):
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if "method" not in m:
                q = self.wait.pop(m.get("id"), None)
                if q:
                    q.put(m)
            elif "id" in m:  # 허락을 묻는 요청. 여기서 대신 허락하지 않는다
                if m["method"] == "mcpServer/elicitation/request":
                    self._write({"id": m["id"], "result": {"action": "decline", "content": None}})
                else:
                    self._write({"id": m["id"], "error": {"code": -32000, "message": "허락하지 않음"}})
            else:
                self._event(m["method"], m.get("params") or {})
        self.idle.set()
        say_line("Codex 가 꺼졌습니다. 다시 켜세요")

    def _event(self, name, p):
        item, took = p.get("item") or {}, f"{time.monotonic() - self.sent:.1f}초"
        if name == "item/started" and item.get("type") == "mcpToolCall":
            a = item.get("arguments") or {}
            say_line(f"  이디스 ({took}): {a.get('mood') or item.get('tool')} {a.get('say', '')}")
        elif name == "item/completed" and item.get("type") == "mcpToolCall" and item.get("status") == "failed":
            say_line("  도구 실패:", json.dumps(item.get("error") or item.get("result"), ensure_ascii=False)[:200])
        elif name == "error":
            say_line("  Codex:", str((p.get("error") or {}).get("message"))[:200])
        elif name == "turn/completed" and (p.get("turn") or {}).get("id") == self.turn:
            self.turn = None
            self.idle.set()

    def cancel(self):
        turn, self.turn = self.turn, None
        if turn:
            try:
                self.call("turn/interrupt", {"threadId": self.thread, "turnId": turn}, 5)
            except RuntimeError:
                pass
        self.idle.set()

    def tell(self, text):
        self.cancel()  # 앞말에 답하던 중이면 새 말이 먼저다
        self.sent = time.monotonic()
        self.idle.clear()
        r = self.call("turn/start", {"threadId": self.thread, "effort": self.effort, "input": [{"type": "text", "text": text}]})
        self.turn = r["turn"]["id"]


class Ears:
    def __init__(self, size):
        from faster_whisper import WhisperModel
        import numpy
        self.np, self.model, self.p = numpy, WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=4), None
        self.write(numpy.zeros(RATE, dtype=numpy.float32))  # 첫 말이 늦지 않게 한 번 돌려 둔다

    def start(self):
        self.p = subprocess.Popen(["rec", "-q", "-t", "raw", "-r", str(RATE), "-c", "1", "-b", "16", "-e", "signed", "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.data = []
        self.t = threading.Thread(target=lambda: self.data.extend(iter(lambda: self.p.stdout.read(3200), b"")), daemon=True)
        self.t.start()

    def finish(self):
        self.p.terminate()
        self.p.wait()
        self.t.join(2)
        self.p = None
        raw = b"".join(self.data)
        return self.np.frombuffer(raw[:len(raw) // 2 * 2], dtype=self.np.int16).astype(self.np.float32) / 32768

    def write(self, sound):
        parts, _ = self.model.transcribe(sound, language="ko", beam_size=1, vad_filter=True, condition_on_previous_text=False,
                                         without_timestamps=True, hotwords="이디스 멈춰 그만 안녕 춤춰 하이파이브")
        return " ".join(s.text.strip() for s in parts if s.no_speech_prob < 0.7).strip()


class Talk:
    def __init__(self, edith, astra, ears):
        self.edith, self.astra, self.ears, self.stopped = edith, astra, ears, False

    def stop(self):
        r = self.edith.post("/stop")
        self.stopped = True
        say_line("정지:", r.get("ok") or r.get("error"))
        self.astra.cancel()
        self.edith.post("/stop")  # 끊기 직전에 나간 동작이 있었을 수 있으니 한 번 더

    def home(self):
        r = self.edith.post("/home", timeout=30)
        self.stopped = self.stopped and "ok" not in r
        say_line(r.get("ok") or r.get("error"))

    def heard(self, sound):
        if len(sound) < RATE * 0.3:
            return say_line("너무 짧습니다" if len(sound) else "마이크 소리가 없습니다. 터미널의 마이크 권한을 보세요")
        if abs(sound).max() < 0.002:
            return say_line("마이크가 무음입니다. 시스템 설정의 개인정보 보호, 마이크에서 이 터미널 앱을 켜고 입력 장치를 확인하세요")
        t = time.monotonic()
        text = self.ears.write(sound)
        if not text:
            self.edith.post("/act", {"mood": "calm", "say": "", "move": False})
            return say_line("잘 못 들었습니다")
        say_line(f"나 (받아쓰기 {time.monotonic() - t:.1f}초): {text}")
        if STOP.search(text):
            return self.stop()
        if self.stopped:
            return say_line("정지한 상태입니다. 주변을 보고 h 를 누르면 다시 시작합니다")
        self.astra.tell(text)

    def listen(self):
        self.edith.post("/act", {"mood": "listen", "say": "", "move": False})  # 말하는 동안 듣는 얼굴


def keys(talk):
    old, rec = termios.tcgetattr(sys.stdin), False
    say_line("준비됐습니다. 스페이스: 말하기 시작과 보내기, s: 정지, h: 다시 시작, q: 끝내기")
    try:
        tty.setcbreak(sys.stdin)
        busy = None
        while True:
            if not select.select([sys.stdin], [], [], 0.2)[0]:
                continue
            k = os.read(sys.stdin.fileno(), 1).decode(errors="ignore").lower()
            if k == "s":
                threading.Thread(target=talk.stop, daemon=True).start()
            elif k == "h":
                threading.Thread(target=talk.home, daemon=True).start()
            elif k == "q":
                return
            elif k == " " and not rec:
                if busy and busy.is_alive():
                    say_line("앞말을 옮기는 중입니다")
                    continue
                talk.ears.start()
                rec = True
                say_line("듣는 중... (스페이스로 보내기)")
                threading.Thread(target=talk.listen, daemon=True).start()
            elif k == " ":
                rec = False
                busy = threading.Thread(target=run, args=(talk, talk.ears.finish()), daemon=True)
                busy.start()
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        if rec:
            talk.ears.finish()


def run(talk, sound):
    try:
        talk.heard(sound)
    except Exception as e:
        talk.astra.idle.set()
        say_line("못 했습니다:", e)


def main():
    p = argparse.ArgumentParser(description="이디스에게 목소리로 말 걸기")
    p.add_argument("--edith", default="http://127.0.0.1:8090")
    p.add_argument("--model", default=os.environ.get("EDITH_MODEL", "gpt-6.3-astra"))
    p.add_argument("--effort", default="low")
    p.add_argument("--ears", default="base", help="faster-whisper 모델. small 은 더 정확하지만 세 배쯤 느리다")
    p.add_argument("--wav", nargs="*", help="시험용: 마이크 대신 소리 파일(16kHz, 한 줄기)을 차례로 듣는다")
    a = p.parse_args()
    try:
        urllib.request.urlopen(a.edith + "/status", timeout=3).read()
    except OSError:
        sys.exit("진행자가 꺼져 있습니다. 먼저: python3 edith/edith.py")
    say_line("귀와 아스트라를 깨우는 중...")
    talk = Talk(Edith(a.edith), Astra(a.edith, a.model, a.effort), Ears(a.ears))
    talk.astra.tell("(준비 신호다. 도구를 부르지 말고 '응' 한 글자만 답한다)")  # 첫 마디가 늦지 않게
    talk.astra.idle.wait(30)
    try:
        if a.wav is None:
            return keys(talk)
        import wave
        for f in a.wav:
            with wave.open(f) as w:
                sound = talk.ears.np.frombuffer(w.readframes(w.getnframes()), dtype=talk.ears.np.int16).astype("float32") / 32768
            talk.listen()
            run(talk, sound)
            talk.astra.idle.wait(60)
            time.sleep(1)
    finally:
        talk.astra.p.terminate()


if __name__ == "__main__":
    main()
