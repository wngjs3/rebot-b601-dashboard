"""moods.json 을 만든다. 표정을 고칠 때는 이 파일을 고치고 python3 edith/make_moods.py 를 실행한다."""
import json
from pathlib import Path

S = dict  # 짧게 쓰려고
MOODS = {
    "calm": S(label="평온", when="차분히 설명하거나 특별한 감정이 없을 때", face={}),
    # 인사와 사람 좋아하기
    "hi": S(label="반가워", when="인사를 받았거나 이름을 불렸을 때", move="greet", say="안녕! 나 불렀어?",
            face=S(eyes="shock", w=150, h=210, lip="o", mw=90, mo=.6, zoom=1.15, fx=["!"]),
            beats=[[.13, S(eyes="star", lip="smile", mw=150, mc=26, mo=1.25, tongue=.5, blush=1.2, bob=1, zoom=1.1, burst="star")],
                   [.76, S(smile=1, w=140, lip="teeth", mw=170, blush=1.3, bob=.6, burst="heart")]]),
    "wave": S(label="안녕", when="가볍게 손 흔들어 인사하거나 배웅할 때", move="wave", say="안녕, 안녕!",
              face=S(smile=1, w=140, mw=140, mo=.9, blush=1, bob=.5),
              beats=[[.29, S(eyes="cross", lip="cat", mw=120, mo=.7, blush=1)], [.39, S(smile=1, w=140, mw=150, mo=1.1, blush=1)],
                     [.49, S(eyes="cross", lip="cat", mw=120, mo=.7, blush=1)], [.59, S(smile=1, w=140, mw=150, mo=1.1, blush=1)],
                     [.69, S(eyes="star", mw=150, mo=1.2, blush=1, burst="heart")], [.88, S(smile=1, w=140, mw=110, mc=28, blush=1)]]),
    "follow": S(label="어디 가", when="사람이 자리를 옮기거나 떠나려 할 때", move="follow", say="어디 가? 나도 갈래!",
                face=S(eyes="puppy", w=160, h=196, lip="o", mw=46, mo=.2, blush=.5),
                beats=[[.27, S(eyes="puppy", w=164, h=200, lip="zig", mw=70, mc=-6, zoom=1.08, fx=["?"])], [.42, S(eyes="shock", w=150, h=200, lip="o", mw=60, mo=.5, fx=["!"])],
                       [.62, S(eyes="puppy", w=176, h=218, lip="zig", mw=80, mc=-8, zoom=1.2, fx=["sweat"])], [.84, S(eyes="heart", w=150, mw=130, mo=.9, blush=1.2, burst="heart")]]),
    "highfive": S(label="하이파이브", when="사람과 함께 무언가를 해냈을 때", move="highfive", say="하이파이브! 짝!",
                  face=S(eyes="star", w=120, mw=110, mo=.6, bob=.7),
                  beats=[[.21, S(eyes="puppy", w=164, h=200, lip="smile", mw=120, mo=.5, tongue=.8, blush=.8, zoom=1.12)], [.44, S(eyes="star", w=124, lip="teeth", mw=170, blush=1, bob=.8, zoom=1.1)], [.69, S(eyes="cross", w=150, lip="o", mw=120, mo=1, shake=1.6, zoom=1.4, burst="star", n=20)],
                         [.79, S(eyes="star", w=140, lip="teeth", mw=180, blush=1.3, bob=1, fx=["star"])]]),
    # 대화
    "ack": S(label="응", when="짧게 맞장구칠 때", move="ack", say="응!",
             face=S(w=156, h=214, mw=120, mc=30, mo=.7, zoom=1.18, dy=-8, blush=.6), beats=[[.32, S(smile=1, w=150, lip="teeth", mw=170, zoom=1.2, dy=22, blush=.9, shake=.2)], [.62, S(eyes="star", w=124, lip="teeth", mw=180, blush=1, burst="star", n=6)]]),
    "nod": S(label="끄덕끄덕", when="또렷하게 알아들었다고 할 때", move="nod", say="알았어, 알았어!",
             face=S(w=152, h=214, lip="teeth", mw=130, zoom=1.12, dy=-10, blush=.5), beats=[[.27, S(smile=1, w=150, lip="teeth", mw=170, zoom=1.15, dy=26, shake=.15)], [.42, S(w=150, h=212, mw=110, mo=.8)],
                    [.54, S(smile=1, w=150, lip="teeth", mw=180, zoom=1.2, dy=26, shake=.15)], [.68, S(eyes="star", mw=140, mo=.8, blush=.8, burst="star")]]),
    "ok": S(label="접수", when="부탁을 신나게 받아들일 때", move="nod_fun", say="오케이, 접수!",
            face=S(eyes="shock", w=140, h=200, odd=.22, lip="o", mw=50, mo=.1, fx=["?"]),
            beats=[[.14, S(eyes="star", w=140, mw=150, mo=1.1, zoom=1.08, burst="star")], [.23, S(smile=1, w=146, lip="teeth", mw=160, bob=.4, blush=.8)], [.42, S(eyes="cross", w=150, lip="cat", mw=130, mo=.6, tongue=.5, blush=1.1, fx=["note"])],
                   [.79, S(w=150, h=150, lid=.3, slant=-12, mw=120, mc=8, mo=.1, zoom=1.3)], [.92, S(smile=1, w=150, lip="teeth", mw=180, blush=1)]]),
    "think": S(label="생각 중", when="오래 생각해야 할 때. 다음에 부를 때까지 이어진다", move="think", hold=25, loop=True,
               face=S(w=124, h=150, lid=.34, odd=.2, gx=.5, gy=-.7, lip="zig", mw=70, mc=-4, fx=["?"]),
               beats=[[.30, S(eyes="spiral", w=140, lip="zig", mw=90, mc=-4, fx=["sweat"])], [.58, S(w=134, h=170, lid=.3, odd=-.2, gx=-.5, gy=-.7, lip="cat", mw=80, tongue=.5, fx=["?"])], [.82, S(eyes="shock", w=150, h=206, odd=.2, gy=-.5, lip="o", mw=50, mo=.6, zoom=1.15, fx=["!"])]]),
    "listen": S(label="궁금해", when="더 듣고 싶거나 궁금해서 되물을 때", move="curious", say="응? 그게 뭐야?",
                face=S(w=150, h=200, odd=.1, tilt=-10, lip="o", mw=50, mo=.25, zoom=1.12, fx=["?"]), beats=[[.22, S(eyes="shock", w=168, h=200, odd=.14, lip="o", mw=60, mo=.35, zoom=1.28, dy=10, fx=["?"])], [.66, S(eyes="puppy", w=170, h=200, lip="cat", mw=80, zoom=1.22, dy=8, blush=.6, fx=["?"])]]),
    "dunno": S(label="몰라", when="모르거나 못 알아들었을 때", move="dunno", say="음, 그건 나도 몰라.",
               face=S(eyes="shock", w=140, h=190, lip="zig", mw=80, mc=-6, fx=["?"]),
               beats=[[.22, S(eyes="shock", w=150, h=200, cross=.95, odd=.22, lip="zig", mw=90, mc=-8, fx=["?"])], [.42, S(eyes="spiral", w=150, lip="zig", mw=110, mc=-10, fx=["?"])], [.62, S(w=130, h=120, lid=.42, slant=10, mw=90, mc=-20, dy=-22)],
                      [.75, S(w=136, h=190, lid=.2, slant=14, odd=.2, lip="zig", mw=110, mc=-12, dy=10, fx=["sweat"])]]),
    "no": S(label="싫어", when="할 수 없거나 위험한 부탁을 거절할 때", move="no", say="안 돼, 안 돼!",
            face=S(eyes="shock", w=150, h=206, lip="o", mw=70, mo=.6, fx=["!"]),
            beats=[[.18, S(w=160, h=170, lid=.36, slant=-24, lip="grit", mw=170, shake=.5, fx=["steam"])], [.50, S(w=168, h=184, lid=.34, slant=-30, lip="grit", mw=200, shake=1.1, zoom=1.2, fx=["steam"])], [.80, S(w=154, h=176, lid=.26, slant=-16, lip="zig", mw=110, mc=-26, dy=10, tilt=5)]]),
    # 감정
    "yay": S(label="신남", when="아주 기쁘거나 칭찬받았을 때", move="yay", say="우와, 해냈다!",
             face=S(w=130, h=90, lid=.1, mw=60, mc=8, dy=30, shake=.5),
             beats=[[.12, S(eyes="star", w=140, mw=180, mo=1.4, tongue=.6, zoom=1.1, bob=1, shake=.4, blush=1.2, burst="star", n=18, fx=["star"])], [.40, S(eyes="cross", w=160, mw=190, mo=1.5, tongue=.9, bob=1, blush=1.3, fx=["note", "star"])],
                    [.62, S(eyes="heart", w=160, mw=180, mo=1.3, zoom=1.15, bob=.8, blush=1.3, burst="heart", n=16)], [.80, S(smile=1, w=150, lip="teeth", mw=190, blush=1.3)]]),
    "dori": S(label="도리도리", when="도리도리 해 보라고 하거나 고개를 흔들며 놀 때", move="dori", say="도리도리!",
              face=S(smile=1, w=150, mw=150, mo=.8, blush=1, fx=["note"]), beats=[[.2, S(eyes="cross", w=156, lip="teeth", mw=170, blush=1.1, shake=.3, fx=["note"])], [.5, S(eyes="spiral", w=140, lip="cat", mw=120, tongue=.8, blush=1, fx=["note"])], [.8, S(eyes="star", w=130, lip="teeth", mw=170, blush=1, burst="star")]]),
    "dance": S(label="춤", when="춤춰 달라고 하거나 음악 이야기를 할 때", move="dance", say="둠칫, 둠칫! 신난다!",
               face=S(w=140, h=110, lid=.35, lip="cat", mw=100, fx=["note"]),
               beats=[[b, f] for b, f in zip((.10, .21, .30, .42, .51, .63), (S(eyes="cross", w=150, lip="cat", mw=130, mo=.6, bob=1, fx=["note"]), S(smile=1, w=150, lip="teeth", mw=160, bob=1, fx=["note"]), S(eyes="cross", w=150, mw=140, mo=1, tongue=1, bob=1, fx=["note"]),
                       S(w=160, h=90, lid=.4, slant=-8, lip="cat", mw=130, bob=1, fx=["note"]), S(eyes="spiral", w=150, mw=150, mo=1.2, tongue=1, bob=1, fx=["note"]), S(eyes="star", w=150, mw=160, mo=1.2, bob=1, fx=["note", "star"])))]
               + [[.80, S(eyes="star", w=140, lip="teeth", mw=200, zoom=1.15, blush=1.2, burst="star", n=20)]]),
    "giggle": S(label="킥킥", when="재미있는 이야기를 해 준다고 하거나 살짝 웃길 때. 개그가 끝나면 laugh 를 쓴다", move="giggle", say="히히히히!",
                face=S(w=130, h=40, mw=60, mc=20, blush=1, shake=.5), beats=[[.14, S(eyes="cross", w=150, lip="teeth", mw=150, blush=1.3, shake=.5, bob=.6, fx=["joy"])], [.32, S(smile=1, w=150, lip="teeth", mw=170, blush=1.3, shake=1, tilt=-10, bob=1, fx=["joy"])], [.46, S(eyes="cross", w=160, lip="teeth", mw=190, mo=.8, blush=1.3, shake=1.1, tilt=10, bob=1, fx=["joy"])],
                       [.60, S(eyes="cross", w=160, mw=180, mo=1.5, tongue=.7, blush=1.4, shake=.9, bob=1, zoom=1.12, fx=["joy"])], [.75, S(smile=1, w=150, mw=190, mo=1.6, tongue=.9, blush=1.4, shake=1.2, tilt=-8, bob=1, zoom=1.15, fx=["joy"])], [.88, S(smile=1, w=140, mw=110, mc=28, blush=1.2)]]),
    "laugh": S(label="빵 터짐", when="농담이나 썰렁한 개그의 끝을 들었을 때. 아주 크게 웃는다", move="laugh", say="푸하하하!",
               face=S(eyes="shock", w=130, h=170, lip="zig", mw=70, blush=.8, shake=.4),
               beats=[[.12, S(eyes="cross", w=164, mw=210, mo=1.8, tongue=.9, blush=1.4, shake=1.3, bob=1, zoom=1.15, fx=["joy"], burst="joy", n=14)], [.24, S(smile=1, w=156, mw=220, mo=1.8, tongue=.9, blush=1.4, shake=1.4, tilt=-10, bob=1, zoom=1.15, fx=["joy"])],
                      [.38, S(eyes="cross", w=160, lip="teeth", mw=200, blush=1.4, shake=1.2, dy=40, fx=["joy"])], [.55, S(eyes="cross", w=168, mw=220, mo=1.8, tongue=1, blush=1.5, shake=1.5, tilt=10, bob=1, zoom=1.18, fx=["joy"], burst="joy", n=14)],
                      [.72, S(smile=1, w=156, mw=210, mo=1.6, tongue=.9, blush=1.5, shake=1.1, tilt=-8, bob=1, zoom=1.12, fx=["joy"])], [.88, S(eyes="puppy", w=160, h=196, lip="teeth", mw=170, blush=1.3, fx=["joy"])]]),
    "pout": S(label="삐짐", when="바보라고 놀리거나 짓궂은 말을 들었을 때. 시무룩했다가 메롱 한다", move="pout", say="힝, 흥!",
              face=S(eyes="shock", w=150, h=210, lip="o", mw=60, mo=.5, fx=["!"]),
              beats=[[.08, S(eyes="puppy", w=180, h=200, slant=18, lid=.14, lip="zig", mw=110, mc=-30, dy=22, fx=["tear"])], [.30, S(eyes="puppy", w=176, h=206, slant=20, lid=.18, mw=120, mc=-30, mo=.6, shake=.35, dy=26, fx=["tear"])],
                     [.50, S(w=156, h=180, lid=.3, slant=-22, lip="zig", mw=110, mc=-24, fx=["steam"])], [.62, S(eyes="cross", w=156, mw=130, mo=.6, tongue=1.5, shake=.5, blush=.9, zoom=1.12)], [.88, S(smile=1, w=146, lip="cat", mw=110, blush=1)]]),
    "tease": S(label="약올리기", when="장난을 걸거나 놀릴 때", move="tease", say="줄까? 말까? 메롱!",
               face=S(w=150, h=170, lid=.36, slant=-8, gx=.5, lip="cat", mw=130), beats=[[.26, S(w=150, h=120, lid=.42, slant=-14, odd=.18, lip="teeth", mw=160, zoom=1.2)], [.31, S(eyes="cross", w=150, mw=120, mo=.5, tongue=1.5, shake=.4, blush=.8)],
                       [.54, S(eyes="puppy", w=160, h=196, mw=90, mc=24, blush=1)], [.80, S(smile=1, w=150, lip="teeth", mw=170, blush=1.2, burst="heart")]]),
    "sad": S(label="시무룩", when="실수했거나 미안할 때, 헤어질 때", move="sad", say="힝, 미안해.",
             face=S(eyes="shock", w=140, h=196, lip="zig", mw=70, mc=-12), beats=[[.10, S(eyes="puppy", w=180, h=200, slant=18, lid=.14, lip="zig", mw=110, mc=-30, dy=22, fx=["tear"])], [.40, S(eyes="puppy", w=170, h=190, slant=20, lid=.2, mw=130, mc=-30, mo=.7, shake=.35, dy=26, fx=["tear"])],
                     [.64, S(eyes="puppy", w=176, h=214, lip="cat", mw=50, zoom=1.25, blush=.7)], [.86, S(w=146, h=176, lid=.2, slant=22, mw=90, mc=-24, dy=16)]]),
    "done": S(label="다 했어", when="부탁받은 말이나 몸짓을 마쳤을 때", move="done", say="다 했어! 나 잘했지?",
              face=S(eyes="star", w=140, mw=130, mo=.8, blush=.6, burst="star"), beats=[[.20, S(smile=1, w=150, lip="teeth", mw=180, blush=.9)], [.36, S(smile=1, w=150, mw=120, mc=28, dy=30, blush=1)], [.55, S(eyes="cross", w=150, lip="teeth", mw=180, blush=1.1, bob=.8, shake=.3)],
                      [.70, S(eyes="puppy", w=182, h=216, mw=70, mc=22, zoom=1.35, dy=8, blush=1.3, fx=["heart"])]]),
    "wake": S(label="일어나", when="자다가 깨울 때. 처음 시작할 때", move="wake", say="으음, 잘 잤다!",
              face=S(w=130, h=12, lip="o", mw=46, mo=.2, dy=20, fx=["zzz"]),
              beats=[[.24, S(w=130, h=60, odd=.5, lid=.3, lip="zig", mw=70, mc=-6, dy=14)], [.40, S(eyes="cross", w=150, lip="o", mw=170, mo=1.3, shake=.3, fx=["joy"])], [.66, S(eyes="spiral", w=140, lip="zig", mw=80)], [.82, S(eyes="shock", w=156, h=212, lip="o", mw=80, mo=.5, zoom=1.2, fx=["!"])],
                     [.92, S(eyes="star", w=140, mw=150, mo=1, blush=1, burst="star")]]),
    "sleep": S(label="잘 자", face=S(w=130, h=12, lip="o", mw=36, mo=.12, dy=14, fx=["zzz"])),
}

# 진행자가 아스트라를 기다리지 않고 스스로 쓰는 표정. 에이전트에게는 보이지 않는다
INNER = {
    "hear": S(hold=15, face=S(eyes="puppy", w=160, h=200, lip="o", mw=40, mo=.1, zoom=1.1, dy=10, tilt=-4, blush=.5)),
    "got": S(hold=1, face=S(eyes="shock", w=160, h=206, lip="o", mw=60, mo=.5, zoom=1.16, dy=-10), beats=[[.38, S(smile=1, w=146, lip="cat", mw=90, blush=.6, bob=.5)]]),
    "muse1": S(hold=2.5, face=S(w=130, h=160, lid=.3, odd=.2, gx=.8, gy=-.8, tilt=5, lip="zig", mw=70, mc=-4, fx=["?"])),
    "muse2": S(hold=2.5, face=S(w=130, h=160, lid=.3, odd=-.2, gx=-.8, gy=-.8, tilt=-6, lip="cat", mw=70, tongue=.5, fx=["?"])),
    "muse3": S(hold=2.5, face=S(eyes="spiral", w=140, lip="zig", mw=90, mc=-4, fx=["sweat"])),
    "muse4": S(hold=2.5, face=S(w=150, h=44, lip="zig", mw=110, mc=6, tilt=4, bob=.3)),
    "muse5": S(hold=2.5, face=S(w=140, h=190, gx=-.9, gy=.2, lip="o", mw=34, mo=.1), beats=[[.5, S(w=140, h=190, gx=.9, gy=.2, lip="o", mw=34, mo=.1)]]),
    "peek1": S(hold=2.4, face=S(w=126, h=180, gx=-1.1, tilt=-6, mw=60), beats=[[.5, S(w=126, h=180, gx=1.1, tilt=6, mw=60)]]),
    "peek2": S(hold=2.4, face=S(eyes="puppy", w=160, h=200, lip="cat", mw=80, zoom=1.22, dy=8, blush=.7)),
    "peek3": S(hold=2.4, face=S(w=140, h=150, lid=.34, slant=-8, gx=.6, lip="cat", mw=120), beats=[[.4, S(eyes="cross", w=130, lip="cat", mw=110, tongue=1, blush=.7)]]),
    "peek4": S(hold=2.4, face=S(w=130, h=60, lip="o", mw=90, mo=1.1, dy=-6, fx=["joy"]), beats=[[.6, S(w=122, h=176, mw=76)]]),
    "peek5": S(hold=2.4, face=S(smile=1, w=140, mw=100, mc=26, blush=.8, bob=.6, fx=["note"])),
    "peek6": S(hold=2.4, face=S(w=130, h=160, gy=-1.0, dy=34, lip="o", mw=40, mo=.1, fx=["?"])),
    "glow": S(hold=3, face=S(smile=.9, w=134, mw=96, mc=24, blush=.8), beats=[[.6, S()]]),
}

if __name__ == "__main__":
    out = Path(__file__).with_name("moods.json")
    rows = ",\n".join(f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in MOODS.items())
    own = ",\n".join(f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in INNER.items())
    out.write_text('{\n  "how": "make_moods.py 가 만든다. face 는 처음 모습, beats 는 동작 길이의 어느 때(0~1)에 바뀌는 모습. move 는 rebot_moves 의 제스처.",\n  "moods": {\n' + rows + '\n  },\n  "inner": {\n' + own + "\n  }\n}\n", encoding="utf-8")
    json.loads(out.read_text(encoding="utf-8"))
    print(f"기분 {len(MOODS)}개와 진행자용 표정 {len(INNER)}개를 {out.name} 에 적었습니다")
