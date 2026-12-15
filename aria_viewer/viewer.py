"""Aria Gen 2 실시간 뷰어 — RGB 영상 + 시선(gaze) + 손(hand) 오버레이를 웹으로.

글래스를 USB 로 연결한 상태에서 (Aria SDK 가 설치된 aria_gen2 의 파이썬으로 실행):

    ./aria_viewer/run.sh          →  http://127.0.0.1:8010

글래스가 이 맥의 7860 포트로 센서 데이터를 보내고(HTTP 스트리밍, USB),
여기서 프레임마다 시선 점과 손 뼈대를 그려 MJPEG 로 브라우저에 내보낸다.
Ctrl+C 로 끄면 글래스 스트리밍도 같이 멈춘다.

웹의 버튼으로 스트리밍을 켜고 끌 수 있다. 영상은 저장하지 않고 실시간으로만 보여 준다.
"""

import argparse
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import aria.sdk_gen2 as sdk
import aria.stream_receiver as receiver
from projectaria_tools.core.mps import hand_tracking as ht
from projectaria_tools.core.mps.utils import get_gaze_vector_reprojection

RGB_LABEL = "camera-rgb"
CERTS = Path.home() / ".aria/streaming-certs/persistent"
HAND_COLORS = {"left": (60, 220, 130), "right": (255, 176, 32)}
STALL_SECONDS = 10.0  # 켜져 있는데 이만큼 프레임이 없으면 다시 연결한다

lock = threading.Lock()
cond = threading.Condition(lock)
S = {
    "jpeg": None, "seq": 0, "counts": Counter(), "rates": {}, "status": "시작 중",
    "calib": None, "rgb_calib": None, "T_cam_device": None, "calib_size": None,
    "gaze": None, "gaze_info": None, "hands": None, "hands_t": 0.0, "hands_info": {},
    "connected": False, "streaming": False, "busy": False, "last_rgb": 0.0,
}
LOG = deque(maxlen=200)  # 화면에 보여 줄 최근 로그: [시각, 내용, 반복 횟수]
# 글래스 상태는 붙는 순간에만 읽는다. 스트리밍 중에 dev.status() 를 부르면 글래스가 응답이 없을 때
# 30초쯤 멈추면서 웹과 프레임 처리까지 같이 멈춘다.


def log(msg):
    """터미널에 찍고 화면용 로그에도 남긴다. 같은 내용이 연달아 오면 한 줄로 합친다."""
    now = time.strftime("%H:%M:%S")
    print(now, msg, flush=True)
    with lock:
        if LOG and LOG[-1][1] == msg:
            LOG[-1][0], LOG[-1][2] = now, LOG[-1][2] + 1
        else:
            LOG.append([now, msg, 1])


def read_status(dev):
    """글래스 상태를 읽어 S["device"] 에 넣는다."""
    st = dev.status()
    info = {f: str(getattr(st, f)) for f in dir(st) if not f.startswith("_") and not callable(getattr(st, f))}
    info["serial"] = dev.serial()
    with lock:
        S["device"], S["device_t"] = info, time.time()
    return info


def usb_diagnosis():
    """연결이 안 될 때 어디서 막혔는지 한 줄로: USB 에 보이는지, 글래스가 네트워크 링크를 올렸는지."""
    run = lambda *a: subprocess.run(a, capture_output=True, text=True, timeout=5).stdout
    try:
        ports = run("networksetup", "-listallhardwareports")
        if "Hardware Port: Aria Gen 2" not in ports:
            return "글래스가 USB 에 보이지 않습니다 — 케이블을 확인하세요"
        dev = ports.split("Hardware Port: Aria Gen 2")[1].split("Device: ")[1].split()[0]
        cfg = run("ifconfig", dev)
        if "status: active" not in cfg:
            return f"USB 에는 잡혔지만 글래스가 네트워크를 올리지 않았습니다({dev} inactive) — 글래스가 꺼졌거나 잠든 상태입니다. 전원 버튼으로 깨워 주세요"
        ip = next((l.split()[1] for l in cfg.splitlines() if l.strip().startswith("inet ")), None)
        if not ip or ip.startswith("169.254"):
            return f"링크는 올라왔지만 글래스가 IP 를 주지 않습니다({dev}) — 글래스가 부팅 중이거나 멈춘 상태입니다"
        return f"USB 네트워크는 정상입니다({dev} {ip}) — 글래스 SDK 서비스가 응답하지 않습니다"
    except Exception as e:
        return f"진단 실패: {str(e)[:60]}"


CMDS = queue.Queue()  # 웹 버튼이 넣는 명령: connect / on / off  # 켜기/끄기 요청이 오면 스트리밍 스레드를 바로 깨운다


def bump(k):
    with lock:
        S["counts"][k] += 1


# ---------------------------------------------------------------- 콜백


def on_calib(calib):
    try:
        rgb = calib.get_camera_calib(RGB_LABEL)
        size = rgb.get_image_size()
        with lock:
            S["calib"], S["rgb_calib"] = calib, rgb
            S["T_cam_device"] = rgb.get_transform_device_camera().inverse()
            S["calib_size"] = (float(size[0]), float(size[1]))
    except Exception as e:
        with lock:
            S["status"] = f"캘리브레이션 오류: {e}"


def on_gaze(eg):
    bump("gaze")
    info = {}
    for f in ("yaw", "pitch", "depth"):
        v = getattr(eg, f, None)
        if v is not None:
            info[f] = round(float(v), 3)
    with lock:
        S["gaze"], S["gaze_info"] = eg, info


def on_hand(result, *_):
    bump("hand")
    with lock:
        S["hands"], S["hands_t"] = result, time.time()


def on_et(image, record, *_):
    """눈 카메라(아이트래킹) 영상."""
    bump("eye")
    try:
        img = Image.fromarray(image.to_numpy_array())
    except Exception:
        return
    img.thumbnail((560, 560))
    buf = BytesIO()
    img.convert("L").save(buf, "JPEG", quality=75)
    with lock:
        S["eye_jpeg"] = buf.getvalue()


def gaze_norm():
    """시선을 RGB 영상 위 (x, y) 0~1 좌표로. 착용하지 않았거나 화각 밖이면 None."""
    with lock:
        eg, cal, rgb, size = S["gaze"], S["calib"], S["rgb_calib"], S["calib_size"]
    if eg is None or rgb is None:
        return None
    if not (getattr(eg, "combined_gaze_valid", True) or getattr(eg, "spatial_gaze_point_valid", False)):
        return None
    if float(getattr(eg, "yaw", 0.0)) == 0.0 and float(getattr(eg, "pitch", 0.0)) == 0.0:
        return None  # 미착용 시 ET 가 0 을 내보낸다
    try:
        px = get_gaze_vector_reprojection(eg, RGB_LABEL, cal, rgb, getattr(eg, "depth", 0.0) or 1.0)
    except Exception:
        return None
    if px is None:
        return None
    nx, ny = float(px[0]) / size[0], float(px[1]) / size[1]
    return (nx, ny) if 0 <= nx <= 1 and 0 <= ny <= 1 else None


def hand_points():
    """손 랜드마크 21개를 RGB 영상 위 0~1 좌표로. {"left": [(x,y)|None, ...], ...}"""
    with lock:
        res, t, rgb, T, size = S["hands"], S["hands_t"], S["rgb_calib"], S["T_cam_device"], S["calib_size"]
    out, info = {}, {}
    if res is None or rgb is None or time.time() - t > 0.5:
        with lock:
            S["hands_info"] = info
        return out
    for side in ("left", "right"):
        hand = getattr(res, f"{side}_hand", None)
        if hand is None:
            continue
        pts = []
        for p in hand.landmark_positions_device:
            px = rgb.project(T @ np.asarray(p, dtype=float).reshape(3))
            pts.append(None if px is None else (float(px[0]) / size[0], float(px[1]) / size[1]))
        out[side] = pts
        wrist = hand.get_wrist_position_device()
        info[side] = {
            "confidence": round(float(hand.confidence), 2),
            "wrist_m": [round(float(v), 3) for v in wrist],
            "visible": sum(p is not None for p in pts),
        }
    with lock:
        S["hands_info"] = info
    return out


def on_rgb(image, record):
    bump("rgb")
    try:
        arr = image.to_numpy_array()
    except RuntimeError:
        return  # 키프레임 전에는 디코딩이 안 된다
    img = Image.fromarray(arr)
    img.thumbnail((1008, 1008))
    w, h = img.size
    d = ImageDraw.Draw(img)

    for side, pts in hand_points().items():
        color = HAND_COLORS[side]
        for a, b in ht.kHandJointConnections:
            pa, pb = pts[int(a)], pts[int(b)]
            if pa and pb:
                d.line([pa[0] * w, pa[1] * h, pb[0] * w, pb[1] * h], fill=color, width=4)
        for p in pts:
            if p:
                d.ellipse([p[0] * w - 5, p[1] * h - 5, p[0] * w + 5, p[1] * h + 5], fill=color, outline=(0, 0, 0))

    g = gaze_norm()
    if g:
        x, y, r = g[0] * w, g[1] * h, max(8, w // 60)
        d.ellipse([x - r - 4, y - r - 4, x + r + 4, y + r + 4], fill=(255, 255, 255))
        d.ellipse([x - r, y - r, x + r, y + r], fill=(235, 20, 20))
        d.line([x - 3 * r, y, x + 3 * r, y], fill=(235, 20, 20), width=2)
        d.line([x, y - 3 * r, x, y + 3 * r], fill=(235, 20, 20), width=2)

    buf = BytesIO()
    img.save(buf, "JPEG", quality=80)
    now = time.time()
    with cond:
        S["jpeg"], S["seq"] = buf.getvalue(), S["seq"] + 1
        S["last_rgb"] = now
        S["gaze_px"] = None if g is None else [round(g[0], 3), round(g[1], 3)]
        S["status"] = "스트리밍 중"
        cond.notify_all()


# ---------------------------------------------------------------- 웹

PAGE = """<!doctype html><html lang="ko"><meta charset="utf-8"><title>Aria Gen 2 실시간 뷰어</title>
<style>body{margin:0;background:#0f1216;color:#e6eaf0;font:14px -apple-system,"Apple SD Gothic Neo",sans-serif}
header{padding:10px 16px;border-bottom:1px solid #2a323d;display:flex;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:16px;margin:0}.pill{padding:4px 10px;border-radius:999px;background:#181d24;border:1px solid #2a323d;font-size:12px}
main{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:14px;padding:14px}
@media(max-width:900px){main{grid-template-columns:1fr}}
img{width:100%;border-radius:10px;background:#000;display:block}
section{background:#181d24;border:1px solid #2a323d;border-radius:12px;padding:12px;margin-bottom:12px}
h2{font-size:12px;color:#8a96a6;margin:0 0 8px;font-weight:600}td{padding:3px 6px;font-variant-numeric:tabular-nums}
button{white-space:nowrap;padding:6px 12px;border-radius:8px;border:1px solid #2a323d;background:#232b36;color:#e6eaf0;font:inherit;cursor:pointer}button:disabled{opacity:.5;cursor:default}pre{margin:0;max-height:260px;overflow:auto;font:12px ui-monospace,Menlo,monospace;white-space:pre-wrap;color:#c5cedb}#dv{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}#dv tr{display:flex;justify-content:space-between}#dage{font-weight:400}td:first-child{color:#8a96a6}.l{color:#3cdc82}.r{color:#ffb020}.g{color:#ff5a5a}</style>
<header><h1>Aria Gen 2 실시간 뷰어</h1><span class="pill" id="st">—</span><span class="pill" id="fps">—</span><button id="bc">연결 시도</button><button id="bon">스트리밍 시작</button><button id="boff">스트리밍 중지</button></header>
<main><div><img src="/stream.mjpg" alt="Aria RGB"><section style="margin-top:12px"><h2>글래스 상태 <span id="dage"></span></h2><table id="dv"></table></section><section><h2>로그</h2><pre id="lg"></pre></section></div><div>
<section><h2>내 눈 (아이트래킹 카메라)</h2><img id="eye" alt="눈 카메라 영상 없음"></section>
<section><h2><span class="g">●</span> 시선 (GAZE)</h2><table id="gz"></table></section>
<section><h2><span class="l">●</span> 왼손</h2><table id="hl"></table></section>
<section><h2><span class="r">●</span> 오른손</h2><table id="hr"></table></section>
</div></main><script>
const row=(k,v)=>`<tr><td>${k}</td><td>${v}</td></tr>`, $=id=>document.getElementById(id);
const DL={serial:'시리얼',battery_level:'배터리 (%)',charging:'충전 중',charger_connected:'충전기 연결',skin_temp_celsius:'표면 온도 (°C)',
thermal_mitigation_triggered:'발열 제한',device_mode:'기기 모드',is_recording_allowed:'녹화 허용 (프라이버시 스위치)',logged_in:'로그인',
wifi_enabled:'Wi-Fi 켜짐',wifi_connected:'Wi-Fi 연결',wifi_ssid:'Wi-Fi 이름',wifi_ip_address:'Wi-Fi IP',developer_mode:'개발자 모드',adb_enabled:'adb'};
const esc=t=>String(t).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));let lastLog='';
function dev(d){if(!d.device){$('dv').innerHTML=row('상태','아직 읽지 못함');$('dage').textContent='';return}
$('dage').textContent='· 마지막 연결 시점 값 ('+Math.round(d.device_age)+'초 전)';const ks=Object.keys(DL).filter(k=>k in d.device).concat(Object.keys(d.device).filter(k=>!(k in DL)).sort());
$('dv').innerHTML=ks.map(k=>row(DL[k]||k,esc(d.device[k])||'—')).join('')}
function logs(d){const t=d.log.map(([t,m,n])=>t+'  '+m+(n>1?'  (×'+n+')':'')).join('\\n');if(t===lastLog)return;lastLog=t;
const e=$('lg'),end=e.scrollTop+e.clientHeight>=e.scrollHeight-8;e.textContent=t;if(end)e.scrollTop=e.scrollHeight}
const post=u=>fetch(u,{method:'POST'}).catch(()=>{});
$('bc').onclick=()=>post('/connect');$('bon').onclick=()=>post('/stream/on');$('boff').onclick=()=>post('/stream/off');
function hand(h){return h?row('신뢰도',h.confidence)+row('손목 위치 (m)',h.wrist_m.join(', '))+row('화면 안 관절',h.visible+' / 21'):row('상태','감지 안 됨')}
setInterval(async()=>{const d=await fetch('/state').then(r=>r.json()).catch(()=>null);if(!d)return;
$('st').textContent=d.status;dev(d);logs(d);$('bc').disabled=d.busy;$('bon').disabled=d.busy||!d.connected||d.streaming;$('boff').disabled=d.busy||!d.streaming;$('bc').textContent=d.connected?'다시 연결':'연결 시도';document.querySelector('main img').style.opacity=d.rates.rgb>0?1:.3;$('fps').textContent=Object.entries(d.rates).map(([k,v])=>k+' '+v+'Hz').join(' · ')||'수신 대기';
const g=d.gaze_info||{};$('gz').innerHTML=row('화면 위치',d.gaze_px?d.gaze_px.join(', '):'없음 (미착용/화각 밖)')+
row('yaw / pitch (rad)',(g.yaw??'—')+' / '+(g.pitch??'—'))+row('초점 거리 (m)',g.depth??'—');
$('eye').src='/eye.jpg?'+Date.now();$('hl').innerHTML=hand(d.hands.left);$('hr').innerHTML=hand(d.hands.right)},300);
</script></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/state":
            with lock:
                body = json.dumps({
                    "status": S["status"], "rates": S["rates"], "gaze_px": S.get("gaze_px"),
                    "gaze_info": S["gaze_info"], "hands": S["hands_info"], "connected": S["connected"], "streaming": S["streaming"], "busy": S["busy"],
                    "device": S.get("device"), "device_age": round(time.time() - S.get("device_t", 0), 1),
                    "log": [list(x) for x in list(LOG)[-80:]],
                }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith(("/frame.jpg", "/eye.jpg")):
            with lock:
                body = S["jpeg"] if self.path.startswith("/frame") else S.get("eye_jpeg")
            self.send_response(200 if body else 503)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body or b"")
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=f")
            self.end_headers()
            seq = -1
            try:
                while True:
                    with cond:
                        cond.wait_for(lambda: S["seq"] != seq, timeout=5)
                        seq, jpg = S["seq"], S["jpeg"]
                    if jpg:
                        self.wfile.write(b"--f\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(jpg) + jpg + b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error(404)

    def do_POST(self):
        code = 200
        cmd = {"/connect": "connect", "/stream/on": "on", "/stream/off": "off"}.get(self.path)
        if cmd:
            with lock:
                S["busy"] = True  # 버튼을 바로 잠근다. 실제 작업은 main 루프가 한다.
            CMDS.put(cmd)
            out = {"queued": cmd}
        else:
            return self.send_error(404)
        body = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def rate_loop():
    last = Counter()
    while True:
        time.sleep(2)
        with lock:
            now = S["counts"].copy()
            S["rates"] = {k: round((now[k] - last[k]) / 2, 1) for k in ("rgb", "gaze", "hand", "eye")}
        last = now


# ---------------------------------------------------------------- main


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--web-port", type=int, default=8010)
    ap.add_argument("--recv-port", type=int, default=7860)
    ap.add_argument("--profile", default="mp_streaming_demo")
    args = ap.parse_args()

    # 인증서가 없으면 SDK 가 프로세스를 강제 종료(abort)시키므로 먼저 확인한다.
    os.environ["PATH"] = str(Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")

    threading.Thread(target=rate_loop, daemon=True).start()
    web = ThreadingHTTPServer(("127.0.0.1", args.web_port), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    print(f"웹: http://127.0.0.1:{args.web_port}", flush=True)

    stopped = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopped.set())

    client = sdk.DeviceClient()
    # 파이썬 SDK 는 번들 adb 를 스스로 못 찾는다. 없으면 stop_streaming 이 "adb executable unavailable" 로 실패한다.
    adb = Path(sdk.__file__).parent / "tools" / "adb"
    if adb.exists():
        ccfg = sdk.DeviceClientConfig()
        ccfg.adb_path = str(adb)
        client.set_client_config(ccfg)
    device = rx = None

    def status(text):
        with lock:
            S["status"] = text

    def flags(**kw):
        with lock:
            S.update(kw)

    def connect():
        """'연결 시도' 버튼: 글래스에 한 번 붙어 보고 상태를 읽는다."""
        nonlocal device
        stop_stream()
        device = None
        flags(connected=False)
        status("글래스에 연결하는 중…")
        try:
            device = client.connect()
        except Exception as e:
            why = usb_diagnosis()
            log(f"연결 실패: {str(e)[:90]}")
            log(f"진단: {why}")
            return status(f"연결 실패 — {why}")
        log(f"연결됨: {device.serial()}")
        try:
            i = read_status(device)
            log(f"기기 상태: 배터리 {i.get('battery_level')}% · 온도 {i.get('skin_temp_celsius')}°C · 충전 {i.get('charging')} · 발열제한 {i.get('thermal_mitigation_triggered')}")
        except Exception as e:
            log(f"기기 상태 읽기 실패: {str(e)[:70]}")
        flags(connected=True)
        status("연결됨 — '스트리밍 시작'을 누르세요")

    def start_stream():
        """'스트리밍 시작' 버튼."""
        nonlocal device, rx
        if device is None:
            return status("먼저 '연결 시도'를 눌러 주세요")
        if rx is not None:
            return
        status("스트리밍을 시작하는 중…")
        try:
            if device.is_streaming():
                device.stop_streaming()
            cfg = sdk.HttpStreamingConfig()
            cfg.profile_name = args.profile
            cfg.streaming_interface = sdk.StreamingInterface.USB_NCM
            ep = sdk.Endpoint()
            ep.url = f"https://oatmeal_server.local:{args.recv_port}"
            adv = sdk.HttpStreamerConfig()
            adv.endpoint = ep
            cfg.advanced_config = adv
            device.set_streaming_config(cfg)
            # 순서 중요: start_streaming 이 인증서를 새로 쓰므로 수신 서버는 그 뒤에 띄운다.
            # (먼저 띄우면 쓰는 중인 인증서를 읽다가 SDK 가 abort 한다)
            device.start_streaming()
            rx = receiver.StreamReceiver(enable_image_decoding=True)
            srv = sdk.HttpServerConfig()
            srv.address, srv.port = "0.0.0.0", args.recv_port
            rx.set_server_config(srv)
            rx.register_rgb_callback(on_rgb)
            rx.register_eye_gaze_callback(on_gaze)
            rx.register_hand_pose_callback(on_hand)
            rx.register_et_callback(on_et)
            rx.register_device_calib_callback(on_calib)
            rx.start_server()
        except Exception as e:
            log(f"스트리밍 시작 실패: {str(e)[:90]}")
            stop_stream()
            device = None
            flags(connected=False)
            return status("스트리밍 시작 실패 — '연결 시도'부터 다시 해 주세요")
        flags(streaming=True, last_rgb=time.time())
        status("스트리밍 시작됨 — 첫 프레임 대기")
        log("스트리밍 시작")

    def stop_stream():
        """'스트리밍 중지' 버튼. 글래스가 이미 응답이 없어도 끝까지 정리한다."""
        nonlocal rx
        if rx is None:
            return
        for what, fn in (("스트리밍 중지", device and device.stop_streaming), ("수신 서버 중지", rx.stop_server)):
            if fn:
                try:
                    fn()
                except Exception as e:
                    log(f"{what} 실패: {str(e)[:70]}")
        rx = None
        flags(streaming=False)
        log("스트리밍 중지")

    status("대기 중 — '연결 시도'를 누르세요")
    stalled = False
    # SDK 호출은 전부 이 스레드에서 한다. 자동으로는 아무것도 하지 않고, 웹 버튼 명령만 처리한다.
    while not stopped.is_set():
        try:
            cmd = CMDS.get(timeout=1)
        except queue.Empty:
            with lock:
                quiet = S["streaming"] and time.time() - S["last_rgb"] > STALL_SECONDS
            if quiet and not stalled:
                status("프레임이 끊김 — 글래스가 응답하지 않습니다. '다시 연결'을 눌러 주세요")
                log(f"프레임이 {STALL_SECONDS:.0f}초간 없음")
            stalled = quiet
            continue
        try:
            if cmd == "connect":
                connect()
            elif cmd == "on":
                start_stream()
            elif cmd == "off":
                stop_stream()
                status("연결됨 — 스트리밍 꺼짐" if device is not None else "대기 중 — '연결 시도'를 누르세요")
        finally:
            flags(busy=not CMDS.empty())
    stop_stream()
    log("뷰어 종료")


if __name__ == "__main__":
    main()
