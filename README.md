# reBot B601-RS 웹 대시보드

Seeed reBot Arm B601-RS(RobStride 모터 7개: J1–J3 RS06, J4–J6·그리퍼 RS00, CAN 1 Mbps)를
브라우저에서 확인·제어하는 대시보드.

## 실행

```bash
./run.sh
```

브라우저에서 http://127.0.0.1:8000 을 연다. 하드웨어 없이 보려면 「시뮬레이션 연결」.

## 실제 로봇 연결 (macOS)

로봇은 USB-CAN 어댑터(`XCAN-USB`, PCAN-USB 호환 `0c72:000c`)로 연결된다. 시리얼 포트가 아니라서
macOS 에서는 PCAN 사용자 공간 드라이버 **libPCBUSB** 가 있어야 한다 (Seeed Quick Start 의 macOS 절차).

1. [PCBUSB 라이브러리](https://raw.githubusercontent.com/tianrking/motorbridge/main/third_party/pcan/macos/macOS_Library_for_PCANUSB_v0.13.tar.gz)를
   받아 `libPCBUSB.dylib` 을 `~/.local/lib/` (또는 `/usr/local/lib/`)에 두고, 같은 폴더에 `PCBUSB` 라는 심볼릭 링크를 만든다.
2. `./run.sh` (라이브러리 경로를 `DYLD_FALLBACK_LIBRARY_PATH` 로 넣어 준다) → 「실제 로봇 연결」.
3. 48V 전원이 꺼져 있으면 상태가 **전원 공급 대기**로 표시되고, 전원을 넣으면 1초 안에 **모터 응답 중**으로 바뀐다.
4. 주변 안전 확인 → 「토크 ON」 → 목표값 입력 후 「시작」, 또는 「실시간 모드」.

연결 확인만 따로 하려면:

```bash
DYLD_FALLBACK_LIBRARY_PATH=$HOME/.local/lib uv run motorbridge-cli scan --vendor robstride --channel can0 --start-id 1 --end-id 7
```

## 안전 장치

- 조인트 소프트 한계·속도 제한(기본 20°/s, 상한 60°/s): `config/robot.yaml`. SDK 자체에는 한계가 없다.
- 「비상 정지」= 즉시 토크 해제(팔이 중력으로 내려간다). 「정지(Hold)」= 그 자리에서 멈추고 토크 유지.
- 토크 ON 시 현재 실측 위치를 목표로 잡아 튀지 않는다. 연결 시 실측이 한계 밖이면 토크 ON 을 막는다(영점/방향 불일치 방지).
- 명령–실측 오차가 25° 를 넘으면 현재 위치에서 멈춘다. 브라우저 연결이 끊겨도 멈춘다. 서버 종료 시 토크 해제.
- 없는 것: 작업 공간/바닥/자기 충돌 검사. 처음엔 낮은 속도·작은 각도로.

## 제어 인터페이스

모든 경로(대시보드, 외부 API, Dream 브리지)가 `app/robot.py` 의 `RobotService` 하나를 거친다. 각도 단위 deg.

| 요청 | 설명 |
|---|---|
| `GET /api/state` | 연결/전원/토크 상태, 조인트별 현재·목표 각도, 속도·토크·온도 |
| `POST /api/connect` `{"mode":"real"\|"sim"}` | 연결 |
| `POST /api/enable` `{"confirm_safe":true}` | 토크 ON |
| `POST /api/move` `{"targets":{"0":30,"6":100},"speed":20}` | 목표 이동 (index 0–5 = J1–J6, 6 = 그리퍼). 한계 밖이면 거부, `"clamp":true` 면 잘라서 적용 |
| `POST /api/hold` · `/api/disable` · `/api/estop` | 정지 · 토크 OFF · 비상 정지 |
| `POST /api/pose/{initial\|rest}/save` · `/go` | 현재 자세를 저장(`config/*_pose.json`) · 그 자세로 이동. `rest` = 전원 없을 때의 기본 자세 |
| `POST /api/park` | 기본(rest) 자세로 이동한 뒤 도착하면 토크 OFF |
| `POST /api/zero/{index}` | 현재 위치를 그 조인트의 영점(0°)으로 설정 (토크 OFF 에서만) |
| `WS /ws` | 상태 20 Hz 수신, `{"type":"jog","joint":1,"deg":45}` 로 실시간 조그 |

## Dream API (Dream Labs)

"dreamlabs api" 를 Dream Labs 의 Dream API(`dreamlabs-client`, 카메라 영상 + 지시문 → 조인트 명령)로 보고
`app/dream_bridge.py` 에 브리지를 두었다. 정책이 내는 조인트 청크를 `RobotService.move(clamp=True)` 로 보낸다.

1. `.env.example` 을 `.env` 로 복사하고 `DREAM_API_KEY` 를 넣는다 (코드에 키를 넣지 않는다).
2. `config/dream_policy.example.json` 을 `config/dream_policy.json` 으로 복사해 [Dream 문서](https://docs.dreamlabs.ai/)대로 채운다.
3. 카메라 프레임을 `POST /api/camera/{role}` (본문 = JPEG) 로 계속 보낸다 — Aria 등 외부 프로세스 몫.
4. 토크 ON 후 대시보드의 「정책 시작」.

**미검증**: API 키와 카메라가 없어 실제 호출은 해 보지 못했다. 또한 설치된 클라이언트(1.1.22)는 한 팔 구성을
SO-101 에만 허용하고 reBot 은 B601-DM 양팔(`seeed_faas`)로만 내장하고 있어, B601-RS 한 팔은 Dream 쪽
팔 파일(URDF + 실측 TCP)과 구성 확인이 필요하다.

## 구성

- `app/robot.py` — 드라이버(시뮬/RobStride) + 제어 루프 + 안전 규칙
- `app/server.py` — FastAPI (REST + WebSocket)
- `app/dream_bridge.py` — Dream API 브리지, 카메라 프레임 입력
- `static/index.html` — 대시보드 (3D 자세는 Seeed URDF 기구학으로 계산)
- `config/robot.yaml` — CAN, 조인트 한계, kp/kd, 속도

참고: [MIT 제어 위키](https://wiki.seeedstudio.com/rebot_arm_b601_rs_mit_control/) ·
[Quick Start](https://wiki.seeedstudio.com/rebot_b601_rs_getting_started/) ·
[rebot_control](https://github.com/LAN-GER/rebot_control) ·
[reBotArm_control_py](https://github.com/Seeed-Projects/reBotArm_control_py)
