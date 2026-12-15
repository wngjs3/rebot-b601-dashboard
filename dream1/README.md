# Dream-1로 reBot 움직이기: 어떻게 했나

Dream Labs의 **Dream-1**에게 위에서 찍은 사진과 문장을 보내고, 돌아온 동작으로 **시뮬레이션 reBot B601-RS**를 움직였다.
이 폴더만 받으면 코드, 로봇 모델, 설정, 결과가 다 들어 있다.

**결론부터:** 연결은 됐고 Dream-1이 팔을 움직였다. 하지만 손목 카메라 없이 위 카메라 한 대만 준 조건에서는 **물건을 집지 못했다.** 그래서 집기는 우리 코드가 이어받아 끝냈다. 실물 팔에서는 해 보지 않았다.

| 시작 | Dream-1에게 40초 맡긴 뒤 | 코드가 이어받은 뒤 |
|---|---|---|
| ![시작](results/1_start.jpg) | ![Dream-1 뒤](results/2_after_dream.jpg) | ![코드 뒤](results/3_after_code.jpg) |

과제는 "빨간 블록을 집어 노란 칸에 놓기"였다. 가운데 사진에서 팔은 노란 칸 쪽으로 갔지만 빨간 블록은 제자리다.

## 전체 그림

```text
위 카메라 사진 9장 + 지금 관절 각도 + 과제 문장
        |   dream_brain.py 가 보낸다 (인터넷, API 키)
     Dream-1                     손이 가야 할 위치와 방향을 답한다
        |
 Dream 라이브러리의 역기구학     팔 파일(arm/rebot-rs.json)을 보고 reBot 관절 각도 48줄로 바꾼다
        |
   run_rebot.py                  한계와 속도를 지키며 초당 20줄씩 팔에 보낸다. 다 쓰면 다시 묻는다
```

Dream-1은 내려받는 모델이 아니라 **인터넷으로 부르는 서비스**다. 그래서 이 폴더에 Dream-1 파일은 없다. `model/`에 있는 것은 로봇 팔의 모양과 무게를 적은 시뮬레이션 모델이다.

## 직접 해 보기

1. 설치한다. 맥(Apple Silicon)에서 확인했다. 리눅스에서는 해 보지 않았다.

```bash
./setup.sh
```

2. 키 없이 먼저 돌려 본다. Dream-1을 부르지 않고 이어받는 코드만 시험한다. 끝에 `성공 True`가 나오면 된다.

```bash
.venv/bin/python run_rebot.py --without-dream --headless
```

3. API 키를 저장한다. https://platform.dreamlabs.ai 에서 키를 만들고, https://docs.dreamlabs.ai 의 "Step 2: add your API key" 블록을 터미널에 붙여 넣으면 `~/.dreamlabs/credentials`에 저장된다. **키는 이 저장소에 올리지 않는다.**

4. Dream-1로 움직인다. 부를 때마다 크레딧을 쓴다(40초에 16번쯤).

```bash
.venv/bin/mjpython run_rebot.py
```

창 없이 하려면 `.venv/bin/python run_rebot.py --headless`다. 사진과 움직임 기록은 `out/`에 남는다.

## 한 일을 순서대로

### 1. 연결부터 확인했다
`dreamlabs`와 `dreamlabs-client`를 설치하고 Dream Labs가 주는 YAM 두 팔 예제로 키가 되는지 봤다. 응답은 한 번에 약 1초였다.

```bash
.venv/bin/dreamcli example yam-mujoco
```

### 2. 손목 카메라가 없으면 어떤지 쟀다
우리에게는 위 카메라 한 대뿐이다. Dream-1은 카메라 자리가 정확히 세 개(위 하나, 손목 둘)이고, 없는 카메라는 검은 화면을 보내라고 설명서에 적혀 있다. 같은 예제에서 손목 화면만 검게 바꿔 비교했다(`yam_cameras.py`, 사과를 그릇에, 90초).

| 조건 | 성공 | 사과 |
|---|---|---|
| 카메라 세 대 | 1번 중 1번 | 그릇 안 |
| 위 카메라만 | 2번 중 0번 | 1mm만 움직임 |

판 수가 적어 성공률로 읽을 수는 없다. 그래도 손목 화면이 없으면 집기가 어렵다는 쪽을 가리킨다.

### 3. reBot을 Dream-1에게 알려 줬다
YAM이 아닌 팔은 **팔 모델(URDF)과 손끝 점(TCP)**을 줘야 한다. `dreamcli tcp`를 실행하면 브라우저에 설정 화면이 열린다.

```bash
.venv/bin/dreamcli tcp --host 127.0.0.1
```

거기에 `arm/rebot_rs_for_tcp_page.zip`을 올리고, 끝을 `gripper_end`로 확인하고, 점을 손가락 끝에서 **2cm 안쪽**(x = -20mm)에 놓아 저장했다. 그 결과가 `arm/rebot-rs.json`이다. 2cm는 Dream 라이브러리가 집게가 같은 reBot DM판에 쓴 값을 따랐다.

### 4. 팔 하나, 카메라 하나로 맞췄다 (`dream_brain.py`)
설명서의 "On another arm" 규칙을 따랐다.
- 팔은 **오른팔 자리**로 쓴다. 없는 왼팔은 고정 자세와 집게 1(열림)로 채운다.
- 과제 문장에는 오른팔만 말한다: `use the right arm to pick up the red cube and put it in the yellow square`
- 손목 화면 두 개는 검은 화면이다. 다른 카메라 화면을 대신 넣지 않는다.
- 사진은 320x176 JPEG, 0.2초 간격으로 최근 9장이 쓰인다. 팔 받침이 사진 아래쪽에 오게 찍는다.

### 5. 돌려 봤다 (`run_rebot.py`)
40초 동안 16번 묻고 768줄을 실행했다. 팔은 노란 칸 위까지 갔지만 블록에는 15.6cm보다 가까이 가지 않았다. 집지 않고 놓으러 간 셈이다.

### 6. 집기는 코드가 이어받게 했다
Dream-1이 끝내지 못하면 위 카메라 사진에서 블록을 찾고(`topview.py`), 역기구학으로 위에서 내려가 집어 옮긴다(`pick.py`). 이번 판은 성공했다.

## 걸렸던 것

- **Dream에 들어 있는 reBot은 DM판이다.** 라이브러리의 `seeed_faas`, `b601`은 모터가 다른 DM판이라 팔 길이와 관절 방향이 RS판과 다르다. RS판에 쓰면 엉뚱하게 움직이니 반드시 `arm/rebot-rs.json`을 쓴다.
- **URDF 하나만으로는 설정 화면에 안 올라간다.** 모양 파일까지 묶은 zip이어야 하고, 원본은 커서 줄여서 만들었다.
- **첫 응답이 늦거나 45초를 넘겨 실패할 때가 있다.** `run_rebot.py`는 오류가 나면 팔을 멈추고 이어받는 코드로 넘어간다.
- **키 파일에는 키만 넣으면 안 된다.** `DREAM_API_KEY=` 같은 이름표가 있어야 읽는다.

## 실물에서 쓰려면

지금 코드는 시뮬레이션만 움직인다. 실물로 옮기기 전에 이것들이 필요하다.
- **사람이 실제 집게를 자로 재서 손끝 점을 다시 확인한다.** 지금 값은 시뮬레이션용으로 모델에서 정한 것이다.
- 손목 카메라를 구할 수 있으면 먼저 단다. 위의 비교로 보면 가장 효과가 클 것 같다.
- 이 저장소의 대시보드는 팔 무게를 받쳐 주지 않아 손끝이 처진다(시뮬레이션 계산으로 2~5cm).
- Dream-1의 답은 이 팔에 안전한지 검사된 것이 아니다. 속도와 관절 한계는 우리 쪽에서 지켜야 한다.

## 파일

| 파일 | 내용 |
|---|---|
| `run_rebot.py` | 전체 실행: Dream-1에게 맡기고, 못 하면 코드가 이어받는다 |
| `dream_brain.py` | Dream-1에게 사진과 상태를 보내고 관절 목표를 받는다. 다른 곳에 쓸 때는 이 파일이 핵심이다 |
| `yam_cameras.py` | 카메라 세 대와 한 대를 비교한 시험 |
| `arm_sim.py`, `topview.py`, `pick.py`, `gesture.py` | 시뮬레이션 팔, 사진에서 위치 찾기, 위에서 집기, 움직임 기록 |
| `arm/` | 팔 파일(URDF, 손끝 점), 설정 화면에 올린 zip |
| `model/` | MuJoCo 로봇 모델과 장면 |
| `results/` | 위 사진들, YAM 비교의 마지막 장면 |

## 출처

- 로봇 모델: [Yang-Ci/ReBot_Arm_DigitalTwin_RS](https://github.com/Yang-Ci/ReBot_Arm_DigitalTwin_RS) 커밋 `f1b95a6`, 패키지에 Apache-2.0으로 표기(`model/LICENSE-Apache-2.0.txt`). 손목 카메라를 빼고 모양 파일을 성기게 줄였다. 관절, 질량, 모터 값은 그대로다. `arm/`의 URDF와 zip도 같은 저장소에서 왔다.
- Dream-1 사용법: [docs.dreamlabs.ai](https://docs.dreamlabs.ai) 1.1판. 쓴 버전은 `requirements.txt`에 있다.
