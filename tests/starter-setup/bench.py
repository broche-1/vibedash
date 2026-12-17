"""Loopback-only synthetic household for isolated native starter tests. Never production."""
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
import ssl
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from control_plane import registry, portal_auth

root=Path(sys.argv[1])
database=root/'bench.sqlite3'
with patch.object(registry,'ThreadingHTTPServer') as captured:
    registry.serve(database,'127.0.0.1',8768,google_signin=portal_auth.GoogleSignIn('bench','bench','https://localhost'))
    Base=captured.call_args.args[1]
class Handler(Base):
    def portal_account(self):
        return portal_auth.PortalAccount('p1-bench','p1-bench-csrf')
    def log_message(self,*_):
        pass
server=ThreadingHTTPServer(('127.0.0.1',8768),Handler)
context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(root/'localhost.crt',root/'localhost.key')
server.socket=context.wrap_socket(server.socket,server_side=True)
server.serve_forever()
