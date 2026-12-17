"""Real portal and managed-preview responses for deterministic CI task checks."""
from html import unescape
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from control_plane import starter_setup
from control_plane.test_starter_setup import StarterSetupTest

fixture=StarterSetupTest()
fixture.setUp()
try:
    fixture.configure()
    _,headers,gallery=fixture.http('GET','/portal/setup?device=living',cookie=fixture.cookie)
    policy=re.search(rb'Content-Security-Policy: ([^\r\n]+)',headers).group(1).decode()
    result={'gallery':gallery.decode(),'policy':policy,'status':fixture.status(),'previews':{},'content':{}}
    for key in starter_setup.CATALOG:
        fields,page=fixture.preview(key)
        result['previews'][key]=page.decode()
        path='/portal/apps/content?device=living&id='+fields['release_id']
        status,head,body=fixture.http('GET',path,cookie=fixture.cookie)
        assert status==200
        csp=re.search(rb'Content-Security-Policy: ([^\r\n]+)',head).group(1).decode()
        result['content'][path]={'status':200,'contentType':'text/html','headers':{'Content-Security-Policy':csp},'body':body.decode()}
    print(json.dumps(result))
finally:
    fixture.doCleanups()
