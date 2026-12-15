"""Offline MCP test by default. --astra sends only illustrated fixtures to Astra."""
import base64, io, math, sys, time, uuid
import json, secrets, threading, urllib.request, urllib.error
from unittest.mock import patch
from PIL import Image, ImageDraw
import bridge
sys.path.insert(0,str(bridge.MOVES))
from test_rebot import Fake, HOME


def thumbs_up(draw, i):
    """Illustrated first-person hand, thumb held upright, slight camera drift."""
    x=199+int(3*math.sin(i))
    y=140+int(2*math.cos(i))
    skin,edge="#e8ac82","#9b5a40"
    draw.polygon([(x+23,y+47),(x+85,y+48),(412,352),(304,352)],
                 fill=skin,outline=edge,width=2)
    draw.rounded_rectangle((x-8,y-26,x+101,y+103),radius=38,fill=skin,outline=edge,width=2)
    draw.rounded_rectangle((x+3,y-112,x+34,y+14),radius=16,fill=skin,outline=edge,width=2)
    draw.rounded_rectangle((x+9,y-106,x+27,y-81),radius=8,fill="#f6caac")
    draw.polygon([(x+4,y-42),(x+32,y-59),(x+75,y+20),(x+17,y+44)],
                 fill=skin)
    for j in range(4):
        top=y-20+j*29
        left=x-55+[4,0,4,16][j]
        draw.rounded_rectangle((left,top,x+32-j*2,top+30),radius=14,fill=skin,outline=edge,width=2)
        draw.arc((left+10,top+4,left+26,top+26),-65,65,fill="#c58664",width=2)
    draw.arc((x+15,y-36,x+81,y+67),-49,80,fill="#be7d5a",width=3)


def fixtures(moving, *, thumb=False):
    frames=[]
    for i in range(9):
        img=Image.new("RGB",(416,352),"#dfe8ee")
        draw=ImageDraw.Draw(img)
        draw.rectangle((0,214,416,352),fill="#aa8255")
        draw.rectangle((30,28,110,158),fill="#bdd6e0",outline="#303640",width=3)
        draw.line((68,28,68,158),fill="white",width=4)
        draw.rectangle((290,55,406,166),fill="#393941")
        draw.rectangle((298,63,398,157),fill="#57708a")
        if thumb:
            thumbs_up(draw,i)
            buf=io.BytesIO()
            img.save(buf,"JPEG",quality=85)
            frames.append(base64.b64encode(buf.getvalue()).decode())
            continue
        a=math.radians(([0,-24,-38,-19,8,36,22,-10,-33][i] if moving else 0))
        def xy(x,y):
            return (int(208+x*math.cos(a)+y*math.sin(a)),int(276+x*math.sin(a)-y*math.cos(a)))
        color="#e2a175"
        draw.polygon([xy(-31,-130),xy(31,-130),xy(25,79),xy(-25,79)],fill=color)
        for x,y,u,v in [(-33,111,-75,155),(-32,143,-46,222),(-10,145,-12,241),(12,150,17,231),(34,134,54,196)]:
            draw.line([xy(x,y),xy(u,v)],fill=color,width=19)
            x0,y0=xy(u,v)
            draw.ellipse((x0-9,y0-9,x0+9,y0+9),fill=color)
        draw.polygon([xy(-25,54),xy(-51,115),xy(-41,164),xy(41,161),xy(46,118),xy(25,55)],fill=color)
        draw.line([xy(-34,115),xy(-12,108),xy(3,84)],fill="#ad704d",width=3)
        draw.line([xy(-25,123),xy(11,128),xy(35,122)],fill="#ad704d",width=2)
        draw.rectangle((3,3,4+i,6),fill="gray")
        buf=io.BytesIO()
        img.save(buf,"JPEG",quality=85)
        frames.append(base64.b64encode(buf.getvalue()).decode())
    return frames


def submit(server, batch, tamper=False):
    nonce=secrets.token_bytes(12)
    data=nonce+server.cipher.encrypt(nonce,json.dumps(batch).encode(),None)
    if tamper:
        data=data[:-1]+bytes([data[-1]^1])
    req=urllib.request.Request(f"http://127.0.0.1:{server.server_port}/wave",data,
                               {"Content-Type":"application/octet-stream"})
    with urllib.request.urlopen(req,timeout=22) as reply:
        body=reply.read()
    return server.cipher.decrypt(body[:12],body[12:],batch["id"].encode()).decode()


def run():
    fake=Fake()
    mcp=bridge.Team("http://127.0.0.1:"+str(fake.server.server_port))
    offset=2.04
    gate=bridge.Gate(mcp,offset=offset)
    receiver=bridge.HTTPServer(("127.0.0.1",0),bridge.Receiver)
    receiver.gate=gate
    receiver.cipher=bridge.AESGCM(bridge.AESGCM.generate_key(bit_length=256))
    thread=threading.Thread(target=receiver.serve_forever,daemon=True)
    thread.start()
    try:
        print(mcp.tool('robot_status'),flush=True)
        stale=dict(id="old",frames=fixtures(True),at=time.time()+offset-4)
        try:
            submit(receiver,stale,True)
            raise AssertionError("modified packet accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code==400
        assert "지연" in submit(receiver,stale)
        assert "지연" in submit(receiver,dict(stale,id="future",at=time.time()+offset+2))
        assert gate.calls==0 and not fake.sent
        for positive in (False,True):
            batch=dict(id=str(uuid.uuid4()),frames=fixtures(positive),at=time.time()+offset)
            result=submit(receiver,batch)
            print("moving=",positive,result,flush=True)
            assert ("테스트 로봇" if positive else "미감지") in result
            assert gate.sent==positive
            assert "중복" in submit(receiver,batch)
            if not positive:
                assert not fake.sent
        mcp.close()
        print("targets",len(fake.sent),"final",fake.target)
        assert len(fake.sent)>10 and fake.target==HOME
        assert any(abs(float(t["5"])-HOME[5])>1 or abs(float(t["4"])-HOME[4])>1 for t in fake.sent)
    finally:
        receiver.shutdown()
        thread.join()
        receiver.server_close()
        if mcp.p.poll() is None:
            mcp.close()
        fake.server.shutdown()
        fake.server.server_close()

if __name__=="__main__":
    if "--astra" in sys.argv:
        run()
    else:
        with patch.object(bridge,"classify",side_effect=["NONE","WAVE"]):
            run()
