"""Synthetic local registry; never use with a household database or credentials."""
from contextlib import closing
from pathlib import Path
import json
import secrets
import ssl
import sys

from control_plane import registry, interactive, launcher, portal_auth

directory=Path(sys.argv[1])
directory.mkdir(parents=True,exist_ok=True)
database=directory/'registry.sqlite3'
token=secrets.token_urlsafe(32)
device='feedback-smoke'
release='a'*32
deployment='b'*32
with closing(registry.connect(database)) as db,db:
    db.execute('INSERT INTO devices(id,token_hash) VALUES (?,?)',(device,registry.token_hash(token)))
    interactive.save(db,device,release,release,'Feedback board','''<!doctype html><html><body><h1>Feedback board</h1><button id="count" onclick="localStorage.setItem('count',String(Number(localStorage.getItem('count')||0)+1));this.textContent=localStorage.getItem('count')">0</button><script>document.getElementById('count').textContent=localStorage.getItem('count')||'0'</script></body></html>''')
    launcher.bump(db,device)
    db.execute('UPDATE launcher_settings SET enabled=1 WHERE device_id=?',(device,))
    registry.assign_device(db,device,'https://localhost/v1/device/apps/'+release,deployment)
(directory/'device.json').write_text(json.dumps({'registry':'https://localhost','token':token}))
(directory/'device.json').chmod(0o600)
original=registry.ThreadingHTTPServer
def server(address,base):
    class Handler(base):
        def do_POST(self):
            if self.path=='/test/allow-reports':
                (directory/'allow-reports').touch()
                self.send_json(200,{'ok':True})
            elif self.path=='/v1/device/report' and not (directory/'allow-reports').exists():
                self.send_json(503,{'error':'Synthetic report outage'})
            else:
                super().do_POST()
        def do_GET(self):
            if self.path=='/test/status':
                with closing(registry.connect(database)) as connection:
                    self.send_json(200,{'deployment':registry.deployment(connection,device,deployment),'health':registry.device_health(connection,device,__import__('time').time())})
            else:
                super().do_GET()
        def log_message(self,*_): pass
    http=original(address,Handler)
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(directory/'cert.pem',directory/'key.pem')
    http.socket=context.wrap_socket(http.socket,server_side=True)
    return http
registry.ThreadingHTTPServer=server
registry.serve(database,'127.0.0.1',9443,google_signin=portal_auth.GoogleSignIn('test','test','https://localhost'))
