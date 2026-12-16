"""Exercise the actual Qt signal path with a synthetic transport."""
from test_link import DesktopLink,app,BASE,deepcopy
from unittest.mock import patch
from PySide6.QtWidgets import QMessageBox
from PySide6.QtTest import QTest

case=DesktopLink('test_publication_pending')
case.setUp()
try:
    w=case.w;w.show();w.go(6);link=w.link
    link.p=case.p
    case.ws.edit({'background_1':dict(price=1550)})
    server=deepcopy(BASE)
    operations=[]
    def stub(p,req):
        operations.append(req['op'])
        if req['op']=='rollout_status':return dict(guild='12',seq=0,stage='idle',busy=False)
        if req['op']=='rollout':return dict(guild='12',seq=1,stage='done',busy=False)
        if req['op']=='publish':
            server.update(req['body']['definition'])
            return {'state':'applied','revision':2}
        return case.info(deepcopy(server))
    def wait():
        for _ in range(500):
            app.processEvents()
            if not link.job:break
            QTest.qWait(10)
        assert link.job is None and w.centralWidget().isEnabled()
    with patch('studio19.call',side_effect=stub):
        link.fetch();wait()
        assert link.send.isEnabled()
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            link.send.click()
            assert operations==['read']
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            link.send.click()
            wait()
        assert operations==['read','rollout_status','rollout','publish','status','read'] and case.ws.base['revision']==2
        assert not link.send.isEnabled()
        print('PASS Qt worker, cancel, explicit approval, refresh, adoption and disabled resend. Mock transport.')
finally:case.doCleanups()

