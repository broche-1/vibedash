"""Connected single-file apps: capability URLs, opaque rendering, public GET APIs only."""
from dataclasses import dataclass
import base64
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import ipaddress
import json
import os
import re
import secrets
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

TOKEN = r'[A-Za-z0-9_-]{43}'
CONTENT_PREFIX = '/v1/hosted-content/'
MAX_PACKAGE = 8 * 1024 * 1024
DEFAULT_APIS = 'https://api-v3.mbta.com'


def origin(value):
    if not isinstance(value, str) or not re.fullmatch(r'https://[a-z0-9.-]+', value):
        raise ValueError('Use a canonical HTTPS origin, without a path, port, or credentials.')
    host = urlsplit(value).hostname
    if '.' not in host or host.endswith(('.localhost', '.local', '.internal')):
        raise ValueError('Use a public HTTPS hostname.')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return value
    raise ValueError('IP address origins are not supported.')


@dataclass(frozen=True)
class Config:
    origin: str | None = None
    api_origins: tuple = ()


def configure(registry_origin):
    value = os.environ.get('WONDERFRAMED_APPS_ORIGIN', '')
    if not value:
        return Config()
    value = origin(value)
    if not registry_origin or value == registry_origin.rstrip('/'):
        raise ValueError('Hosted apps require a dedicated HTTPS origin, separate from the registry.')
    apis = tuple(sorted(set(origin(v.strip()) for v in os.environ.get('WONDERFRAMED_PUBLIC_API_ORIGINS', DEFAULT_APIS).split(',') if v.strip())))
    if not 1 <= len(apis) <= 8 or value in apis or registry_origin.rstrip('/') in apis:
        raise ValueError('Configure 1–8 approved public API origins, excluding Wonderframed hosts.')
    return Config(value, apis)


def initialize(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS hosted_releases (
        device_id TEXT NOT NULL, release_id TEXT NOT NULL,
        access_token TEXT NOT NULL UNIQUE, network_origins TEXT NOT NULL, hosting_origin TEXT NOT NULL,
        PRIMARY KEY(device_id, release_id));''')


def details(db, device_id, release_id):
    row = db.execute('SELECT network_origins FROM hosted_releases WHERE device_id=? AND release_id=?', (device_id, release_id)).fetchone()
    return {'delivery': 'hosted', 'network': 'approved_public_apis', 'network_origins': json.loads(row[0]),
            'storage': 'none', 'offline': False} if row else {'delivery': 'managed'}


def release_url(db, config, device_id, release_id):
    row = db.execute('SELECT access_token,hosting_origin FROM hosted_releases WHERE device_id=? AND release_id=?', (device_id, release_id)).fetchone()
    if not row:
        return None
    return row[1] + '/a/' + row[0] + '/'


def identify(db, device_id, url):
    match = re.search(r'/a/(' + TOKEN + r')/$', url)
    if not match:
        return None
    row = db.execute('SELECT release_id,hosting_origin FROM hosted_releases WHERE device_id=? AND access_token=?', (device_id, match[1])).fetchone()
    return (row[0],) if row and url == row[1] + '/a/' + match[1] + '/' else None


def validate_request(db, config, device_id, release_id, app_id, data):
    delivery = data.get('delivery', 'managed')
    if delivery not in ('managed', 'hosted'):
        raise ValueError('Choose managed or hosted delivery.')
    requested = data.get('network_origins', [])
    if not isinstance(requested, list) or any(not isinstance(v, str) for v in requested):
        raise ValueError('network_origins must be a list of approved public HTTPS origins.')
    if delivery == 'hosted':
        if not config.origin:
            raise ValueError('Connected app hosting is not configured; discover capabilities before building.')
        if not 1 <= len(requested) <= 8 or len(set(requested)) != len(requested):
            raise ValueError('Choose 1–8 distinct approved public API origins.')
        if any(v not in config.api_origins for v in requested):
            raise ValueError('An API origin was not approved by the hosting operator. See capabilities.')
    elif requested:
        raise ValueError('Offline managed apps do not have network access.')
    old = db.execute('SELECT app_id FROM app_releases WHERE device_id=? AND id=?', (device_id, release_id)).fetchone()
    normalized = sorted(requested)
    if old:
        previous = details(db, device_id, release_id)
        if previous['delivery'] != delivery or previous.get('network_origins', []) != normalized:
            raise FileExistsError('A release ID cannot change its delivery or API permissions. Upload a new version for review.')
    for row in db.execute('SELECT id FROM app_releases WHERE device_id=? AND app_id=?', (device_id, app_id)):
        if details(db, device_id, row[0])['delivery'] != delivery:
            raise ValueError('Use a new app_id when changing delivery modes; offline saves cannot migrate to a connected app.')
    return delivery, normalized


def save(db, config, device_id, release_id, delivery, api_origins):
    if delivery == 'hosted':
        db.execute('INSERT OR IGNORE INTO hosted_releases VALUES (?,?,?,?,?)',
                   (device_id, release_id, secrets.token_urlsafe(32), json.dumps(api_origins), config.origin))


def capabilities(config):
    return {'available': bool(config.origin), 'format': 'single_html', 'upload': 'POST /v1/agent/apps',
            'delivery': 'hosted', 'approved_public_api_origins': list(config.api_origins),
            'network': 'public_https_get_fetch_only', 'credentials': 'omitted', 'redirects': 'blocked', 'max_response_bytes': 1048576, 'max_concurrent_requests': 4,
            'privacy': 'Private read-only capability links; anyone with the link can open this app. Do not include secrets.',
            'storage': 'none', 'offline': False,
            'minimum_webview_major': 120,
            'preview': 'Owner-authenticated preview; review API origins and link access before assignment.',
            'limitations': ['No API keys, cloud saves, localStorage, external assets, modules, or arbitrary backends.',
                            'API must allow CORS from an opaque (null) origin. Show last-updated and stale/error states.']}


def dispatch(handler, method):
    route = urlsplit(handler.path).path
    if not route.startswith(CONTENT_PREFIX):
        return False
    if method != 'GET':
        handler.send_error(405)
        return True
    token = route[len(CONTENT_PREFIX):]
    if not handler.hosted_config.origin or not re.fullmatch(TOKEN, token) or urlsplit(handler.path).query:
        handler.send_error(404)
        return True
    with handler.app_connect() as db:
        row = db.execute('''SELECT a.html,h.network_origins,h.hosting_origin FROM hosted_releases h JOIN app_releases a
            ON a.device_id=h.device_id AND a.id=h.release_id JOIN devices d ON d.id=a.device_id
            WHERE h.access_token=?''', (token,)).fetchone()
        if not row:
            handler.send_error(404)
        elif row[2] != handler.hosted_config.origin or any(v not in handler.hosted_config.api_origins for v in json.loads(row[1])):
            handler.send_error(403)
        else:
            # JSON only; generated JavaScript must never execute on the registry origin.
            handler.send_json(200, {'html': row[0], 'network_origins': json.loads(row[1]),
                                   'hosting_origin': handler.hosted_config.origin})
    return True


def bootstrap(allowed):
    # Capture fetch before user code; no other network/realm constructor is exposed.
    # CSP independently restricts destinations; the sandbox makes app origins opaque.
    return r'''(function(){'use strict';
const nativeFetch=window.fetch.bind(window), URLClass=window.URL, create=Object.create;
const allowed=Set.prototype.has.bind(new Set(ALLOWED));
const getter=function(name){return Function.prototype.call.bind(Object.getOwnPropertyDescriptor(URLClass.prototype,name).get);};
const getOrigin=getter('origin'), getHref=getter('href'), getUser=getter('username'), getPassword=getter('password'), getHash=getter('hash');
const reject=Promise.reject.bind(Promise), ResponseClass=Response, BlobClass=Blob;
const parentOrigin=getOrigin(new URLClass(location.href)), now=Date.now.bind(Date);
const publicOrigins=ALLOWED, define=Object.defineProperty.bind(Object);
const bodyOf=Function.prototype.call.bind(Object.getOwnPropertyDescriptor(Response.prototype,'body').get);
const readerOf=Function.prototype.call.bind(ReadableStream.prototype.getReader);
const readNext=Function.prototype.call.bind(ReadableStreamDefaultReader.prototype.read);
const cancelReader=Function.prototype.call.bind(ReadableStreamDefaultReader.prototype.cancel);
const bodyElement=Function.prototype.call.bind(Object.getOwnPropertyDescriptor(Document.prototype,'body').get);
const rectOf=Function.prototype.call.bind(Element.prototype.getBoundingClientRect);
const textOf=Function.prototype.call.bind(Object.getOwnPropertyDescriptor(HTMLElement.prototype,'innerText').get);
const trimText=Function.prototype.call.bind(String.prototype.trim);
const queryNodes=Function.prototype.call.bind(Element.prototype.querySelectorAll);
const eventGetter=function(name){return Function.prototype.call.bind(Object.getOwnPropertyDescriptor(MessageEvent.prototype,name).get);};
const eventSource=eventGetter('source'),eventOrigin=eventGetter('origin'),eventPorts=eventGetter('ports');
const stopEvent=Function.prototype.call.bind(Event.prototype.stopImmediatePropagation);
const postPort=Function.prototype.call.bind(MessagePort.prototype.postMessage);
const responseOK=Function.prototype.call.bind(Object.getOwnPropertyDescriptor(Response.prototype,'ok').get);
const schedule=window.setTimeout.bind(window), draw=window.requestAnimationFrame.bind(window);
let probePort=null, innerRendered=false, pendingProbe=false;
const apiObservations=create(null);
function emitProbe(){if(pendingProbe)return;pendingProbe=true;schedule(function(){
 pendingProbe=false;if(!probePort)return;
 const entries=[];
 for(let i=0;i<publicOrigins.length;i++){const origin=publicOrigins[i],at=apiObservations[origin];if(at!==undefined)define(entries,entries.length,{value:{origin:origin,at:at},enumerable:true,configurable:true,writable:true});}
 postPort(probePort,{version:1,inner_rendered:innerRendered,api_fetches:entries});
},250);}
function markFetch(origin){apiObservations[origin]=now();emitProbe();}
window.addEventListener('message',function(event){
 if(!event.isTrusted||eventSource(event)!==parent||eventOrigin(event)!==parentOrigin||eventPorts(event).length!==1)return;
 stopEvent(event);
 if(!probePort){probePort=eventPorts(event)[0];emitProbe();}
},true);
function hasVisibleGraphic(body){const nodes=queryNodes(body,'img,canvas,svg');for(let i=0;i<nodes.length;i++){const r=rectOf(nodes[i]);if(r.width>0&&r.height>0)return true;}return false;}
function checkRendered(){
 const body=bodyElement(document);
 if(body){const rect=rectOf(body);if(rect.width>0&&rect.height>0&&(trimText(textOf(body)).length>0||hasVisibleGraphic(body))){innerRendered=true;emitProbe();return;}}
 schedule(checkRendered,500);
}
document.addEventListener('DOMContentLoaded',function(){draw(function(){draw(checkRendered);});},{once:true});

let active=0;
async function publicFetch(input,init){
  let counted=false;
  try {
    if(typeof input!=='string') throw new Error('Use an absolute public API URL.');
    const url=new URLClass(input), source=init||create(null), method=source.method;
    if(!allowed(getOrigin(url))||getUser(url)||getPassword(url)||getHash(url)||(method!==undefined&&method!=='GET'&&method!=='HEAD')) throw new Error('Public API request blocked.');
    if(source.body!=null||source.headers!=null) throw new Error('API keys, custom headers, and request bodies are unsupported.');
    const options=create(null);
    options.method=method==='HEAD'?'HEAD':'GET'; options.credentials='omit'; options.redirect='error'; options.mode='cors';
    options.referrerPolicy='no-referrer'; options.cache='no-store';
    if(source.signal!==undefined) options.signal=source.signal;
    if(active>=4) throw new Error('Too many concurrent API requests.');
    active++; counted=true;
    const response=await nativeFetch(getHref(url),options);
    const stream=bodyOf(response), reader=stream&&readerOf(stream);
    if(!reader){if(responseOK(response))markFetch(getOrigin(url));return response;}
    let total=0; const chunks=[];
    try {
      while(true){const part=await readNext(reader);if(part.done)break;total+=part.value.byteLength;if(total>1048576)throw new Error('API response exceeds 1 MiB.');chunks.push(part.value);}
    } finally { await cancelReader(reader).catch(function(){}); }
    if(responseOK(response))markFetch(getOrigin(url));
    return new ResponseClass(new BlobClass(chunks),{status:response.status,statusText:response.statusText,headers:response.headers});
  } catch(error) { return reject(error); }
  finally { if(counted) active--; }
}
Object.defineProperty(window,'fetch',{value:publicFetch,writable:false,configurable:false});
['XMLHttpRequest','WebSocket','EventSource','RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','RTCIceGatherer','RTCIceTransport','RTCDtlsTransport','WebTransport','ShadowRealm','Worker','SharedWorker'].forEach(function(name){Object.defineProperty(window,name,{value:undefined,writable:false,configurable:false});});
[navigator,Navigator.prototype].forEach(function(target){Object.defineProperty(target,'sendBeacon',{value:function(){return false;},writable:false,configurable:false});});
})();'''.replace('ALLOWED', json.dumps(allowed))


def wrapper_script(allowed):
    return "(function(){'use strict';\nconst frame=document.querySelector('iframe');\nlet oldPort=null;\nlet state={version:1,inner_rendered:false,api_fetches:[]};\nObject.defineProperty(window,'wonderframedProbe',{value:function(){return JSON.stringify(state);},writable:false,configurable:false});\nframe.addEventListener('load',function(){\n  if(oldPort)oldPort.close();\n  state={version:1,inner_rendered:false,api_fetches:[]};\n  const channel=new MessageChannel();\n  channel.port1.onmessage=function(event){\n    const value=event.data;\n    if(!value||value.version!==1||typeof value.inner_rendered!=='boolean'||!Array.isArray(value.api_fetches)||value.api_fetches.length>8)return;\n    const clean=value.api_fetches.filter(function(item){return item&&ALLOWED.includes(item.origin)&&Number.isSafeInteger(item.at)&&item.at>0&&item.at<=Date.now()+300000;}).map(function(item){return {origin:item.origin,at:item.at};});\n    state={version:1,inner_rendered:value.inner_rendered,api_fetches:clean};\n  };\n  oldPort=channel.port1;\n  channel.port1.start();\n  frame.contentWindow.postMessage({type:'wonderframed-probe-v1'},'*',[channel.port2]);\n});\n})();\n".replace("ALLOWED", json.dumps(allowed))


def content_policy(allowed, registry_origin, hosting_origin):
    return ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "img-src data: blob:; media-src data: blob:; font-src data:; connect-src " + ' '.join(allowed) + "; "
            "worker-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; "
            "sandbox allow-scripts; frame-ancestors " + hosting_origin + ' ' + registry_origin)


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


class Gateway(BaseHTTPRequestHandler):
    """Dedicated stateless host. No portal routes, sessions, tokens, or arbitrary proxying."""
    def reply(self, code, body, policy, content_type='text/html; charset=utf-8'):
        self.send_response(code)
        for key, value in {'Content-Type': content_type, 'Content-Length': str(len(body)), 'Cache-Control': 'no-store',
                           'Content-Security-Policy': policy, 'Referrer-Policy': 'no-referrer',
                           'X-Content-Type-Options': 'nosniff', 'X-DNS-Prefetch-Control': 'off',
                           'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=(), usb=()'}.items():
            self.send_header(key, value)
        if code in (429,502,503,504):
            self.send_header("Retry-After", "2")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        locked = "default-src 'none'; frame-ancestors 'none'; sandbox"
        try:
            registry_origin = origin(os.environ.get('WONDERFRAMED_REGISTRY_ORIGIN'))
            hosting_origin = origin(os.environ.get('WONDERFRAMED_APPS_ORIGIN'))
            if registry_origin == hosting_origin:
                raise ValueError('Separate app hosting origin required.')
            route = urlsplit(self.path)
            if route.path == '/health' and not route.query:
                self.reply(200, b'{"status":"ok","service":"wonderframed-apps"}', locked, 'application/json')
                return
            match = re.fullmatch('/a/(' + TOKEN + r')/(content)?', route.path)
            if not match or route.query:
                self.reply(404, b'Not found', locked)
                return
            token, content = match.groups()
            request = Request(registry_origin + CONTENT_PREFIX + token, headers={'Accept': 'application/json', 'Accept-Encoding': 'identity'})
            with build_opener(NoRedirects()).open(request, timeout=15) as response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json':
                    raise ValueError('Invalid package response.')
                raw = response.read(MAX_PACKAGE + 1)
            if not raw or len(raw) > MAX_PACKAGE:
                raise ValueError('Invalid package size.')
            package = json.loads(raw)
            if package.get('hosting_origin') != hosting_origin:
                raise ValueError('Package belongs to another hosting origin.')
            allowed = package['network_origins']
            if not isinstance(allowed, list) or not 1 <= len(allowed) <= 8:
                raise ValueError('Invalid API permissions.')
            allowed = [origin(value) for value in allowed]
            if registry_origin in allowed or hosting_origin in allowed:
                raise ValueError('Account origins cannot be APIs.')
            html = package['html']
            if not isinstance(html, str) or not 1 <= len(html.encode()) <= 1024 * 1024:
                raise ValueError('Invalid HTML size.')
            if not content:
                # Preflight content first so HTTP failure preserves the tablet last-good page.
                # Only the fixed hash-authorized observer runs here; the app stays opaque.
                observer = wrapper_script(allowed)
                script_hash = base64.b64encode(sha256(observer.encode()).digest()).decode()
                body = ('<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">'
                        '<title>Wonderframed app</title><style>html,body,iframe{width:100%;height:100%;margin:0;border:0;display:block;overflow:hidden}</style></head>'
                        '<body><iframe sandbox="allow-scripts" referrerpolicy="no-referrer" title="Connected app" src="content"></iframe><script>' + observer + '</script></body></html>').encode()
                policy = "default-src 'none'; script-src 'sha256-" + script_hash + "'; style-src 'unsafe-inline'; frame-src " + hosting_origin + "; base-uri 'none'; form-action 'none'; frame-ancestors " + registry_origin
                self.reply(200, body, policy)
                return
            body = ('<!doctype html><script>' + bootstrap(allowed) + '</script>\n' + html).encode()
            self.reply(200, body, content_policy(allowed, registry_origin, hosting_origin))
        except HTTPError as error:
            self.reply(error.code if error.code in (403, 404) else 502, b'This connected app is unavailable.', locked)
        except (ValueError, TypeError, KeyError, URLError, TimeoutError, OSError):
            self.reply(503, b'Unable to load this connected app. Check your connection and try again.', locked)

    def do_POST(self):
        self.reply(405, b'Method not allowed', "default-src 'none'; sandbox")

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_POST

    def log_request(self, code='-', size='-'):
        # Capability links and query parameters must never appear in our request logs.
        route = re.sub(TOKEN, '[private-app]', urlsplit(self.path).path)
        self.log_message('%s %s %s', self.command, route, code)
