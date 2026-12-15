"""같은 와이파이의 휴대폰 브라우저 카메라를 받아 대시보드(127.0.0.1:8000)로 넘긴다. 설치할 앱 없음.

python3 rebot_moves/wifi_cam.py  ->  나온 주소를 폰 사파리에서 연다. 사진만 받고, 로봇 조종 주소는 와이파이에 열지 않는다.
주소 끝의 열쇠(무작위)를 아는 폰만 보낼 수 있다. 사파리가 카메라를 허락하려면 https 여야 해서 임시 인증서를 만든다.
"""
import http.client
import secrets
import ssl
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "out/phone"
PORT = 8443
KEY = secrets.token_urlsafe(6)
PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>이디스 눈</title><body style="margin:0;background:#000;color:#fff;font:20px -apple-system;text-align:center">
<video id=v autoplay playsinline muted style="width:100vw;max-height:78vh"></video>
<p id=s>아래 버튼을 누르고 카메라를 허용하세요</p><button id=b style="font-size:24px;padding:16px 32px;border-radius:12px">카메라 켜기</button>
<script>
const v=document.getElementById('v'),s=document.getElementById('s'),b=document.getElementById('b'),c=document.createElement('canvas');let n=0,busy=false;
b.onclick=async()=>{try{
 v.srcObject=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:1280},height:{ideal:720}}});
 await v.play();b.style.display='none';try{await navigator.wakeLock.request('screen')}catch(e){}
 setInterval(()=>{if(busy||!v.videoWidth)return;busy=true;const k=Math.min(1,1280/Math.max(v.videoWidth,v.videoHeight));c.width=v.videoWidth*k;c.height=v.videoHeight*k;
  c.getContext('2d').drawImage(v,0,0,c.width,c.height);c.toBlob(async j=>{try{const r=await fetch(location.pathname,{method:'POST',body:j});s.textContent=r.ok?'보내는 중 '+(++n)+'장':'맥이 받지 못함 '+r.status}catch(e){s.textContent='맥과 끊김'}busy=false},'image/jpeg',.8)},125)
}catch(e){s.textContent='카메라를 켤 수 없음: '+e.message}}
</script>"""


class Handler(BaseHTTPRequestHandler):
    timeout = 15
    seen = 0

    def log_message(self, *a): ...

    def answer(self, code, body=b"", kind="text/html; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != f"/{KEY}":
            return self.answer(404)
        print(time.strftime("%H:%M:%S"), "폰이 페이지를 열었습니다", flush=True)
        self.answer(200, PAGE.encode())

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != f"/{KEY}" or not 0 < size < 3_000_000:
            return self.answer(404)
        jpeg = self.rfile.read(size)
        if jpeg[:2] != b"\xff\xd8":
            return self.answer(400)
        try:
            c = http.client.HTTPConnection("127.0.0.1", 8000, timeout=3)
            c.request("POST", "/api/camera/overhead", jpeg)
            ok = c.getresponse().status == 200
            c.close()
        except OSError:
            ok = False
        if Handler.seen == 0:
            print(time.strftime("%H:%M:%S"), "첫 사진을 받았습니다", "" if ok else "(대시보드가 받지 못함)", flush=True)
        Handler.seen += 1
        self.answer(200 if ok else 502)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def finish_request(self, request, addr):  # 암호 맞추기를 요청마다 따로 해서, 느린 폰 하나가 전체를 막지 않게 한다
        request.settimeout(15)
        try:
            super().finish_request(TLS.wrap_socket(request, server_side=True), addr)
        except (ssl.SSLError, OSError):
            pass


if __name__ == "__main__":
    ip = next((x for x in (subprocess.run(["ipconfig", "getifaddr", d], capture_output=True, text=True).stdout.strip() for d in ("en0", "en1")) if x), None)
    if not ip:
        sys.exit("와이파이 주소를 못 찾았습니다")
    OUT.mkdir(parents=True, exist_ok=True)
    crt, key = OUT / "cert.pem", OUT / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=edith", "-addext", f"subjectAltName=IP:{ip}",
                    "-keyout", key, "-out", crt], check=True, capture_output=True)
    key.chmod(0o600)
    TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    TLS.load_cert_chain(crt, key)
    url = f"https://{ip}:{PORT}/{KEY}"
    (OUT / "url.txt").write_text(url)
    print("폰 사파리에서 여세요:", url, flush=True)
    Server((ip, PORT), Handler).serve_forever()
