# 이디스 (부르는 이름은 "더미")

장난스럽고 사람을 좋아해서 잘 따르는 로봇팔 친구다. 말은 하지 않고 "뜌듀" 하는 기계 소리를 낸다. 아이폰에 띄운 얼굴, 소리, reBot 팔이 한 번에 같이 움직인다.

```
사람 말 -> 아스트라(Codex, 계획) -> edith 도구(기분) -> 진행자 edith.py -> 얼굴(아이폰) + 기계 소리 + 팔
```

아스트라는 기분만 고른다. 표정, 입 모양, 관절 각도는 진행자가 맞춘다.

## 켜는 순서

맥에서 쓴다. 파이썬은 표준 라이브러리만 쓴다.

1. 로봇을 켠다. 대시보드(8000) 또는 같은 API를 여는 시뮬레이션(8001).
2. 진행자를 켠다.
   ```bash
   python3 edith/edith.py
   ```
   기본은 시뮬레이션(`http://127.0.0.1:8001`)이다.
3. 아이폰을 맥과 같은 와이파이에 두고 사파리로 `http://<맥 주소>:8090/` 을 연다. 공유에서 "홈 화면에 추가"를 하고 그 아이콘으로 열면 주소창이 없다. **화면을 한 번 눌러야 소리가 켜진다.**
4. 말을 건다.
   ```bash
   ./edith/talk.sh "이디스, 안녕!"
   ```
   말 없이 부르면 계속 대화한다. Codex CLI에 로그인되어 있어야 한다.

### 목소리로 부르기

```bash
./edith/listen.sh
```

"헤이 더미, 춤춰 줘"처럼 부른다. 이름만 부르면 듣는 동작을 하고 8초 동안 이어지는 말을 기다린다. "멈춰"는 부르지 않아도 바로 정지로 간다. 키는 `s` 정지, `h` 다시 시작, `q` 끝내기.

- 받아쓰기는 맥 안에서 한다(faster-whisper). 부르지 않은 말은 버리고, 부른 말만 글로 바꿔 두뇌(AI)에 보낸다.
- 두뇌는 둘 중 하나를 고른다. 기본은 Codex의 아스트라이고, `./edith/listen.sh --brain claude` 로 켜면 Claude를 쓴다. 고른 쪽의 CLI(`codex` 또는 `claude`)를 설치하고 로그인해 두어야 한다. 모델은 `--model` 로 바꾼다.
- 필요한 것: `pip install faster-whisper`, `brew install sox`, 터미널의 마이크 권한
- 두뇌를 기다리는 동안의 얼굴과 소리는 진행자가 스스로 낸다(`POST /phase`: listen, level, think, idle). 팔은 듣는 동작과 진짜 반응에만 움직인다.

에이전트 없이 눌러 보려면 맥에서 `http://127.0.0.1:8090/control` 을 연다.

### 부른 사람 쳐다보기

휴대폰 카메라 사진이 대시보드에 들어오게 한 뒤(`rebot_moves/README.md` 의 "카메라를 보고 반응하기") 켠다.

```bash
./edith/look.sh
```

부르면 가장 크게 보이는 얼굴 쪽으로 눈을 돌리고, 반응이 끝나고 4초 뒤까지 따라본다. 눈만 움직이고 팔에는 명령하지 않는다. 누구인지 알아보지 않고, 사진을 저장하거나 밖으로 보내지 않는다(맥의 Vision).
카메라는 더미 뒤에서 더미와 같은 쪽을 보게 둔다. 시선이 빗나가면 더미 얼굴이 사진 어디쯤 있는지 `--cx`, `--cy`(0~1)로 맞춘다.

## 실물 팔

팔이 닿는 곳을 비우고 비상 정지를 누를 사람이 선 뒤에만 켠다. 허락한 시간(분)이 지나면 새 동작을 받지 않는다.

```bash
python3 rebot_moves/rebot.py ready
python3 edith/edith.py --robot http://127.0.0.1:8000 --real-minutes 5
```

- 멈춤: "멈춰"라고 하거나 조종판의 정지. 그래도 이상하면 비상 정지를 누른다.
- 끝낼 때: 조종판의 끄기. 접힌 것을 확인한 뒤에만 토크를 끈다. 대시보드를 먼저 닫으면 힘이 바로 풀려 팔이 떨어진다.
- 손이 닿는 동작(highfive)은 실물에서 아직 확인하지 않았다.

## MCP로 직접 붙이기

`~/.codex/config.toml` 에 넣는다. `approval_mode` 가 없으면 `codex exec` 에서 호출이 취소된다.

```toml
[mcp_servers.edith]
command = "python3"
args = ["/저장소 경로/edith/edith_mcp.py"]
[mcp_servers.edith.tools.edith]
approval_mode = "approve"
[mcp_servers.edith.tools.edith_stop]
approval_mode = "approve"
[mcp_servers.edith.tools.edith_status]
approval_mode = "approve"
```

도구: `edith(mood, say)`, `edith_stop`, `edith_resume`, `edith_off`, `edith_status`. 성격과 말투는 `AGENTS.md` 에 있다.

## 파일

| 파일 | 하는 일 |
| --- | --- |
| `edith.py` | 진행자. 얼굴, 목소리, 팔의 박자를 맞춘다 |
| `face.html` | 얼굴. 팔 움직임을 따라 눈과 고개가 움직인다 |
| `make_moods.py` | 표정 20개의 원본. 고친 뒤 실행하면 `moods.json` 이 바뀐다 |
| `make_sfx.py` | 기계 소리 19개의 원본. 실행하면 `sfx/` 가 바뀐다 |
| `real_tour.py` | 실물에서 제스처를 하나씩 해 본다(highfive 제외) |
| `edith_mcp.py` | 에이전트가 부르는 도구 |
| `listen.sh`, `listen.py` | 목소리로 부르기 |
| `look.sh`, `look.swift` | 카메라에서 얼굴 방향 찾기 |
| `real_demo.py` | 실물 데모를 켜고 온도를 지켜보다 접는다 |
| `start_real.sh` | 실물 데모를 한 번에 켠다. 팔 주변을 비우고 비상 정지를 누를 사람이 선 뒤에만 |
| `dance_loop.py`, `dance_speaker.sh` | 멈추라고 할 때까지 춤추기, 춤 노래를 맥 스피커로도 내기 |
| `talk.sh` | 아스트라와 대화하기 |

## 확인한 것

- 시뮬레이션 팔로 얼굴, 목소리, 팔이 함께 움직이고 정지, 다시 시작, 끄기가 된다. 실물 팔에서도 highfive 를 뺀 제스처 17개를 얼굴과 함께 오류 없이 마쳤다(온도 최고 44도).
- 아스트라가 인사, 칭찬, 춤, "멈춰"에 맞는 도구를 불렀고, 못 하는 집기는 못 한다고 말했다. 말을 건 뒤 움직이기까지 12~20초쯤 걸린다.
- 아이폰 11에서 초당 60장으로 움직인다.
