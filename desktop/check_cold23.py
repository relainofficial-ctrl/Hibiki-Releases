"""Qt completion of a restart-required publication with a simulated server."""
from test_link import DesktopLink,app,BASE,deepcopy
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
from PySide6.QtTest import QTest
from bot.exchange import fingerprint
case=DesktopLink("test_publication_pending")
case.setUp()
try:
    w=case.w;link=w.link;link.p=case.p
    w.go(6)
    d=deepcopy(case.ws.data);d["months"][0]="雪月"
    case.ws.replace(d)
    server=deepcopy(BASE)
    trace=[]
    def stub(p,req):
        op=req["op"]
        if op=="rollout_status":
            return dict(guild="12",seq=len(trace),busy=False,stage="idle")
        if op=="rollout":
            b=req["body"]
            trace.append(b["kind"])
            if b["kind"]=="restart":
                assert b["hash"]=="b"*64
                server.update(d)
            return dict(guild="12",seq=b["seq"],busy=False,stage="done",kind=b["kind"])
        if op=="publish":
            trace.append("publish")
            return dict(state="pending",revision=2)
        r=case.info(deepcopy(server))
        if trace==["backup","publish"]:
            r.update(pending=True,pending_hash="b"*64,pending_digest=fingerprint(d))
        return r
    def wait():
        for _ in range(800):
            app.processEvents()
            if not link.job:break
            QTest.qWait(10)
        assert not link.job
    with patch("studio19.call",side_effect=stub):
        link.fetch();wait()
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
            link.send.click();wait()
        assert trace==["backup","publish","restart"],(trace,w.home.detail.text())
        assert case.ws.base["revision"]==2 and not w.home.receipt.exists()
        print("PASS Qt approval -> backup -> cold publish -> matched pending digest -> restart -> revision and digest verified. Mock transport.")
finally:case.doCleanups()
