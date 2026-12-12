from contextlib import closing
import json
import unittest
from unittest.mock import patch

from control_plane import feedback, registry
from control_plane import test_interactive as fixture
from control_plane import test_mcp as mcp_fixture


class FeedbackTests(unittest.TestCase):
    setUp = fixture.InteractiveTests.setUp
    http = fixture.InteractiveTests.http
    cli = fixture.InteractiveTests.cli
    request = fixture.InteractiveTests.request
    assignment = fixture.InteractiveTests.assignment
    configure = fixture.InteractiveTests.configure
    owner = fixture.InteractiveTests.owner

    def post(self, **changes):
        data = {'id':'f'*32,'kind':'feature_request','title':'Photo slideshows','details':'Allow a selected set of photos to rotate offline.','confirm_share':True}
        data.update(changes)
        status, _, body = self.http('POST','/v1/agent/feedback',f'Bearer {self.agent}',data=data)
        return status, json.loads(body)

    def test_submission_scoped_idempotent_context_and_revocation(self):
        self.configure()
        before = self.assignment(self.tablet)
        self.assertEqual(self.post()[0],201)
        self.assertEqual(self.post()[0],200)
        self.assertEqual(self.post(details='Changed content')[0],409)
        records = self.request('GET','/v1/agent/feedback',self.agent)[1]['feedback']
        self.assertEqual(len(records),1)
        self.assertEqual(records[0]['runtime']['vibedash_version'],'0.2.1')
        self.assertNotIn('token',json.dumps(records))
        self.assertEqual(self.request('GET','/v1/agent/feedback',self.other_agent)[1]['feedback'],[])
        self.assertEqual(self.assignment(self.tablet),before)
        self.assertEqual(self.http('GET','/v1/agent/feedback')[0],401)
        self.assertEqual(self.http('POST','/v1/agent/feedback',f'Bearer {self.tablet}',data={})[0],401)
        self.cli('revoke-agents','kitchen')
        self.assertEqual(self.request('GET','/v1/agent/feedback',self.agent)[0],401)

    def test_bounds_approval_context_and_daily_quota(self):
        self.configure()
        for changes in ({'confirm_share':False},{'kind':'unknown'},{'id':'bad'},{'title':''},{'details':'x'*4001},{'title':'x\x00'}, {'deployment_id':[]}, {'device_id':'other'}):
            self.assertEqual(self.post(**changes)[0],400,changes)
        self.assertEqual(self.post(deployment_id='a'*32)[0],404)
        self.assertEqual(self.post()[0],201)
        with closing(registry.connect(self.db)) as db, db:
            for i in range(1,20):
                data={'id':f'{i:032x}','kind':'bug','title':'Report','details':'Observed issue','confirm_share':True}
                self.assertEqual(feedback.submit(db,'kitchen',data)[0],201)
        self.assertEqual(self.post(id='e'*32)[0],429)
        self.assertEqual(self.post()[0],200)  # Retry of accepted submission survives quota.
        with closing(registry.connect(self.db)) as db, db:
            registry.unpair_device(db,'kitchen')
            self.assertEqual(db.execute('SELECT COUNT(*) FROM agent_feedback').fetchone()[0],0)

    def test_storage_limits_never_silently_drop_existing_reports(self):
        self.configure()
        self.assertEqual(self.post()[0],201)
        with patch.object(feedback,'MAX_DEVICE',1):
            self.assertEqual(self.post(id='e'*32)[0],429)
        with patch.object(feedback,'MAX_TOTAL',1):
            self.assertEqual(self.post(id='d'*32)[0],429)
        self.assertEqual(len(self.request('GET','/v1/agent/feedback',self.agent)[1]['feedback']),1)

    def test_portal_escaped_owner_only_csrf_triage_and_cli(self):
        self.configure()
        self.assertEqual(self.post(title='<script>alert(1)</script>',details='<img src=x onerror=alert(1)>')[0],201)
        cookie,csrf = self.owner()
        status,_,body = self.http('GET','/portal/feedback?device=kitchen',cookie=cookie)
        self.assertEqual(status,200)
        self.assertIn(b'&lt;script&gt;',body)
        self.assertNotIn(b'<script>alert',body)
        self.assertEqual(self.http('GET','/portal/feedback?device=other',cookie=cookie)[0],404)
        form={'device':'kitchen','id':'f'*32,'status':'reviewed','csrf':'bad'}
        self.assertEqual(self.http('POST','/portal/feedback',cookie=cookie,form=form)[0],403)
        self.assertEqual(self.http('POST','/portal/feedback',cookie=cookie,form={**form,'csrf':csrf})[0],303)
        entry=self.request('GET','/v1/agent/feedback',self.agent)[1]['feedback'][0]
        self.assertEqual(entry['status'],'reviewed')
        output=self.cli('feedback','--device','kitchen')
        self.assertEqual(output.returncode,0,output.stderr)
        self.assertEqual(json.loads(output.stdout)['untrusted_agent_feedback'][0]['id'],'f'*32)
        self.assertIn(b'Agent feedback',self.http('GET','/portal',cookie=cookie)[2])


class FeedbackMcpTests(unittest.TestCase):
    setUp=mcp_fixture.MCPTest.setUp
    http=mcp_fixture.MCPTest.http
    rpc=mcp_fixture.MCPTest.rpc
    connect_mcp=mcp_fixture.MCPTest.connect_mcp
    code=mcp_fixture.MCPTest.code
    approve=mcp_fixture.MCPTest.approve
    token=mcp_fixture.MCPTest.token

    def test_feedback_discovery_and_end_to_end_tool_calls(self):
        token=self.connect_mcp()
        _,_,reply=self.rpc(token,'tools/list')
        self.assertIn('submit_feedback',[t['name'] for t in reply['result']['tools']])
        payload={'id':'f'*32,'kind':'suggestion','title':'Photo slideshows','details':'Rotate a selection of photos.','confirm_share':True}
        _,_,reply=self.rpc(token,'tools/call',{'name':'submit_feedback','arguments':payload})
        self.assertFalse(reply['result']['isError'],reply)
        _,_,reply=self.rpc(token,'tools/call',{'name':'list_feedback'})
        self.assertEqual(reply['result']['structuredContent']['feedback'][0]['title'],'Photo slideshows')
