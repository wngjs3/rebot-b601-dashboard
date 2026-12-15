"""Exercise the real encrypted receiver, local MCP and dashboard. No phone/API usage."""
import argparse
import threading
import time
import uuid
from unittest.mock import patch

import bridge
from check import fixtures, submit
from studio import Studio, PhoneInput, HOME, hand_overlay


def run():
    app = Studio(argparse.Namespace())
    app.state["available"] = True
    receiver = bridge.HTTPServer(("127.0.0.1",0),bridge.Receiver)
    receiver.cipher = bridge.AESGCM(bridge.AESGCM.generate_key(bit_length=256))
    receiver.gate = PhoneInput(app)
    app.until = time.monotonic()+60
    app.offset = 2.04
    threading.Thread(target=receiver.serve_forever,daemon=True).start()
    try:
        with patch.object(bridge,"classify",side_effect=["NONE","NONE","WAVE","THUMBS_UP"]) as model:
            try:
                app.submit("webcam",fixtures(False))
            finally:
                app.receiver = receiver
            assert model.call_args.kwargs["webcam"]
            assert app.snapshot()["phase"]=="none" and not app.fake.sent
            def automatic(wave):
                return dict(id=str(uuid.uuid4()), frames=fixtures(wave), automatic=True,
                            at=time.time()+app.offset)
            assert submit(receiver,automatic(False)) == "NONE"
            assert app.snapshot()["cooldown"]>0 and not app.fake.sent
            assert "대기" in submit(receiver,automatic(True)) and model.call_count == 2
            app.gate.cool = 0
            batch=automatic(True)
            assert submit(receiver,batch) == "WAVE"
            assert app.snapshot()["phase"]=="moving" and app.snapshot()["burst"]==2
            assert not model.call_args.kwargs["webcam"]
            assert "이미" in submit(receiver,batch)
            end=time.monotonic()+22
            excursion=0
            while time.monotonic()<end and app.snapshot()["phase"]=="moving":
                excursion=max(excursion,abs(app.snapshot()["angles"][4]-HOME[4]))
                time.sleep(.06)
            final=app.snapshot()
            assert final["phase"]=="done" and final["count"]==1 and final["angles"]==HOME[:6]
            assert excursion>20 and model.call_count==3
            print("PASS",len(app.fake.sent),"targets, J5 excursion",excursion,"degrees, returned home")
            batch = automatic(False)
            batch["frames"] = fixtures(False, thumb=True)
            batch["hands"] = [[[0.3, 0.7]] * 21 for _ in range(9)]
            assert hand_overlay({"hands":[[[1.1,0]]*21]*9}) == []
            app.gate.cool = 0
            assert submit(receiver,batch) == "THUMBS_UP"
            assert app.snapshot()["gesture"] == "nod"
            assert app.recent[2] == batch["hands"] and app.recent[1] == batch["frames"]
            end = time.monotonic()+16
            pitch = []
            while time.monotonic()<end and app.snapshot()["phase"]=="moving":
                pitch.append(app.snapshot()["angles"][3])
                time.sleep(.05)
            final = app.snapshot()
            assert final["phase"]=="done" and final["angles"]==HOME[:6]
            assert final["nods"]==1 and final["waves"]==1 and max(pitch)-min(pitch)>25
            assert model.call_count==4
            print("PASS nod, J4 excursion",max(pitch)-min(pitch),"degrees, returned home")
        app.gate.cool = 0
        with patch.object(bridge,"classify",side_effect=[("POINT_CUP",{"frame":5,"box":[200,220,500,800]}),"THUMBS_UP"]*3):
            for case in ("expired", "wrong", "confirmed"):
                token=submit(receiver,automatic(False))
                assert token.startswith("ASK:") and app.snapshot()["phase"]=="asking"
                if case=="expired":
                    app.ask_until=time.monotonic()-1
                batch=automatic(False)
                batch["confirmation"]="invalid" if case=="wrong" else token[4:]
                reply=submit(receiver,batch)
                if case!="confirmed":
                    assert reply=="EXPIRED" and app.snapshot()["count"]==2
                    continue
                assert reply=="HANDOFF" and not app.pending
                assert submit(receiver,dict(batch,statusOnly=True))=="MOVING"
                end=time.monotonic()+15
                while time.monotonic()<end and app.snapshot()["phase"]=="moving":
                    time.sleep(.1)
                assert submit(receiver,dict(batch,statusOnly=True))=="DONE"
                assert app.snapshot()["deliveries"]==1 and app.snapshot()["angles"]==HOME[:6]
            print("PASS cup timeout, wrong token, confirmed handoff, return")
    finally:
        app.shutdown()


if __name__=="__main__":
    run()
