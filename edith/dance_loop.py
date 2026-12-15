"""더미가 계속 춤춘다. 멈추라고 하거나 이 프로그램을 끌 때까지. 진행자(8090)를 켠 뒤에 쓴다.

말을 걸면 그 반응을 먼저 하고, 끝나면 다시 춤춘다. 정지하거나 팔이 접히면 저절로 끝난다.
실물은 모터 열 때문에 몇 분이 한계다. 온도와 시간은 real_demo.py 가 보고 접는다.
"""
import json
import sys
import time
import urllib.request

E, n, quiet = "http://127.0.0.1:8090", 0, 0
SHOW = sys.argv[1:] or ["dance"]  # 차례로 되풀이할 기분. 예: dance dori
while True:
    try:
        s = json.load(urllib.request.urlopen(E + "/status", timeout=5))
    except OSError:
        raise SystemExit("진행자가 꺼져 춤을 끝냅니다")
    if s["phase"] in ("still", "sleep"):
        raise SystemExit(f"정지하거나 접어서 춤을 끝냅니다. 모두 {n}번 췄습니다")
    quiet = quiet + 1 if s["phase"] == "idle" else 0
    if quiet >= 3 and not str(s["arm"]).startswith("컵: "):
        urllib.request.urlopen(urllib.request.Request(E + "/act", json.dumps({"mood": SHOW[n % len(SHOW)]}).encode()), timeout=10).read()
        n, quiet = n + 1, 0
        print(time.strftime("%H:%M:%S"), SHOW[(n - 1) % len(SHOW)], n, flush=True)
    time.sleep(0.3)
