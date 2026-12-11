import json
import os
import re
import secrets
import time
import unittest
from contextlib import closing
from unittest.mock import patch
from urllib.parse import urlencode, parse_qs, urlsplit
from control_plane import reviewer, registry, portal_auth, test_assistant_oauth


class ReviewerTest(unittest.TestCase):
    http = test_assistant_oauth.AssistantOAuthTest.http
    approve = test_assistant_oauth.AssistantOAuthTest.approve
    request = test_assistant_oauth.AssistantOAuthTest.request
    token = test_assistant_oauth.AssistantOAuthTest.token

    def setUp(self):
        test_assistant_oauth.AssistantOAuthTest.setUp(self)
        self.password = secrets.token_urlsafe(32)
        salt = secrets.token_hex(16)
        self.settings = salt + ':' + reviewer.verifier(self.password,salt)
        patch.dict(os.environ,{'WONDERFRAMED_REVIEW_PASSWORD_HASH':self.settings}).start()
        self.start()

    def start(self):
        with patch.object(registry,'ThreadingHTTPServer') as server:
            registry.serve(self.db,'127.0.0.1',0,google_signin=portal_auth.GoogleSignIn('id','secret','https://registry.example'))
            self.handler=server.call_args.args[1]

    def login(self,password=None,**changes):
        _,headers,body=self.http('GET','/review')
        nonce=re.search(rb'name="nonce" value="([^"]+)"',body).group(1).decode()
        status,headers,body=self.http('POST','/review/login',form={
            'nonce':nonce,'username':reviewer.USERNAME,'password':password or self.password,**changes},
            cookie=reviewer.COOKIE+'='+nonce)
        return status,headers,body

    def test_login_and_oauth_cannot_reach_household_tablet(self):
        status,headers,_=self.login()
        self.assertEqual(status,303)
        session=re.search(rb'Set-Cookie: __Host-vibedash-session=([^;]+)',headers).group(1).decode()
        self.cookie=portal_auth.SESSION_COOKIE+'='+session
        self.csrf=registry.token_hash('csrf:'+session)
        _,_,body=self.http('GET','/oauth/authorize?'+urlencode(self.params),cookie=self.cookie)
        self.assertIn(b'Reviewer sample tablet',body)
        self.assertNotIn(b'Kitchen',body)
        self.assertEqual(self.approve()[0],403)
        status,headers,_=self.approve(device=reviewer.DEVICE)
        self.assertEqual(status,303)
        callback=re.search(rb'Location: ([^\r\n]+)',headers).group(1).decode()
        status,result=self.token(parse_qs(urlsplit(callback).query)['code'][0])
        self.assertEqual(status,200)
        token=result['access_token']
        self.assertEqual(self.request('GET','/v1/agent/device',token)[1]['device_id'],reviewer.DEVICE)
        library=self.request('GET','/v1/agent/apps',token)[1]
        self.assertIn('Sample counter',json.dumps(library))
        for route in ('/portal/claim','/portal/join','/portal/household'):
            self.assertEqual(self.http('POST',route,form={'csrf':self.csrf},cookie=self.cookie)[0],403)
        self.assertEqual(self.http('GET','/portal/apps/source?device=tablet&id='+'a'*32,cookie=self.cookie)[0],404)
        with closing(registry.connect(self.db)) as db:
            self.assertEqual(db.execute('SELECT url FROM devices WHERE id="tablet"').fetchone()[0],'https://example.com/old')
            self.assertEqual(db.execute('SELECT device_id FROM device_owners WHERE subject=?',(reviewer.SUBJECT,)).fetchall(),[(reviewer.DEVICE,)])
            self.assertIsNone(db.execute('SELECT 1 FROM device_heartbeats WHERE device_id=?',(reviewer.DEVICE,)).fetchone())

    def test_password_csrf_redirect_and_rate_limit(self):
        _,headers,body=self.http('GET','/review')
        self.assertIn(b'Referrer-Policy: same-origin',headers)
        nonce=re.search(rb'name="nonce" value="([^"]+)"',body).group(1).decode()
        form={'nonce':nonce,'username':reviewer.USERNAME,'password':self.password,'oauth_return':''}
        for origin in ('null','https://evil.example'):
            self.assertEqual(self.http('POST','/review/login',form=form,
                cookie=reviewer.COOKIE+'='+nonce,extra='Origin: '+origin+'\r\n')[0],400)
        self.assertEqual(self.http('POST','/review/login',form=form,
            cookie=reviewer.COOKIE+'='+nonce,extra='Origin: https://registry.example\r\n')[0],303)
        self.assertEqual(self.http('POST','/review/login',form={'password':self.password})[0],400)
        self.assertEqual(self.login(oauth_return='https://evil.example')[0],400)
        for _ in range(9):  # The valid same-origin login above consumes one attempt.
            status,headers,body=self.login(password='wrong')
            self.assertEqual(status,200)
            self.assertIn(b'Sign-in failed',body)
            self.assertNotIn(b'__Host-vibedash-session=',headers)
        self.assertEqual(self.login()[0],429)

    def test_disabled_and_collision_fail_closed(self):
        _,headers,_=self.login()
        session=re.search(rb'Set-Cookie: __Host-vibedash-session=([^;]+)',headers).group(1).decode()
        with patch.dict(os.environ,{'WONDERFRAMED_REVIEW_PASSWORD_HASH':''}):
            self.start()
            self.assertEqual(self.http('GET','/review')[0],404)
            self.assertEqual(self.http('POST','/portal/join',form={'csrf':'anything'},
                cookie=portal_auth.SESSION_COOKIE+'='+session)[0],403)
        with closing(registry.connect(self.db)) as db,db:
            db.execute('INSERT INTO device_owners VALUES (?,?,?)',('tablet',reviewer.SUBJECT,'Must reject'))
        with self.assertRaises(ValueError):
            self.start()
