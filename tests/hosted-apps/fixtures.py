"""Emit the real gateway responses for browser isolation tests; no running registry needed."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from control_plane.test_hosted import GatewayTests, ENV

HTML = '''<!doctype html><html><body><h1>Connected board</h1><output id="value">Loading</output>
<p id="status">Connecting</p><button id="refresh">Refresh</button><script>
async function refresh(){try{const response=await fetch('https://api-v3.mbta.com/predictions');if(!response.ok)throw Error('Unavailable');const data=await response.json();document.getElementById('value').textContent='Departure '+data.number;document.getElementById('status').textContent='Live';}catch(e){document.getElementById('status').textContent='Stale — reconnect to update';}}
document.getElementById('refresh').onclick=refresh;refresh();
window.probes={};
try{localStorage.setItem('secret','1');probes.storage=false;}catch(e){probes.storage=true;}
try{document.cookie='secret=1';probes.cookies=false;}catch(e){probes.cookies=true;}
try{parent.document.body.textContent='changed';probes.parent=false;}catch(e){probes.parent=true;}
probes.constructors=['XMLHttpRequest','WebSocket','EventSource','RTCPeerConnection','Worker','SharedWorker'].every(k=>window[k]===undefined);
probes.beacon=navigator.sendBeacon('https://api-v3.mbta.com/beacon','x')===false&&Navigator.prototype.sendBeacon.call(navigator,'https://api-v3.mbta.com/beacon','x')===false;
const blocked=async(name,url,options)=>{try{await fetch(url,options);probes[name]=false;}catch(e){probes[name]=true;}};
Promise.all([
blocked('portal','https://registry.example.com/portal'),
blocked('post','https://api-v3.mbta.com/predictions',{method:'POST'}),
blocked('headers','https://api-v3.mbta.com/predictions',{headers:{Authorization:'secret'}}),
blocked('userInfo','https://user:password@api-v3.mbta.com/predictions'),
blocked('redirect','https://api-v3.mbta.com/redirect')
]).then(async()=>{
const assign=Object.assign,has=Set.prototype.has,origin=Object.getOwnPropertyDescriptor(URL.prototype,'origin');
Object.assign=()=>({method:'POST',credentials:'include',body:'secret'});
Set.prototype.has=()=>true;
Object.defineProperty(URL.prototype,'origin',{get:()=> 'https://api-v3.mbta.com',configurable:true});
await blocked('tampering','https://registry.example.com/portal');
Object.assign=assign;Set.prototype.has=has;Object.defineProperty(URL.prototype,'origin',origin);
const img=document.createElement('img');img.src='https://api-v3.mbta.com/image';document.body.appendChild(img);
probes.done=true;
});
</script></body></html>'''

def response(path, package):
    status, raw, body, _ = GatewayTests().request(path, package)
    headers = dict(line.split(': ', 1) for line in raw.decode().split('\r\n')[1:] if ': ' in line)
    return {'status': status, 'headers': headers, 'body': body.decode()}

package = {'html': HTML, 'network_origins': ['https://api-v3.mbta.com'], 'hosting_origin': ENV['WONDERFRAMED_APPS_ORIGIN']}
token = 'a'*43
from control_plane.test_assistant_oauth import AssistantOAuthTest
from urllib.parse import urlencode
case=AssistantOAuthTest('test_owner_consent_pkce_exchange_and_single_use')
case.setUp()
try:
    status,headers,body=case.http('GET','/oauth/authorize?'+urlencode(case.params),cookie=case.cookie)
    consent={'status':status,'headers':dict(line.split(': ',1) for line in headers.decode().split('\r\n')[1:] if ': ' in line),'body':body.decode()}
    status,headers,body=case.approve()
    approval={'status':status,'headers':dict(line.split(': ',1) for line in headers.decode().split('\r\n')[1:] if ': ' in line),'body':body.decode()}
finally:
    case.doCleanups()
print(json.dumps({'wrapper': response('/a/'+token+'/', package), 'content': response('/a/'+token+'/content', package),'consent':consent,'approval':approval}))
