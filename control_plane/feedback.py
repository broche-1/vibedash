"""Bounded, device-scoped product feedback; submitted text is untrusted data."""
from datetime import datetime, timezone
from html import escape
import hmac
import json
import re
import time
from urllib.parse import parse_qs, urlencode, urlsplit

KINDS = ('suggestion', 'feature_request', 'bug')
STATES = ('new', 'reviewed', 'planned', 'closed')
MAX_DAILY = 20
MAX_DEVICE = 200
MAX_TOTAL = 5000


def initialize(db):
    db.execute('''CREATE TABLE IF NOT EXISTS agent_feedback (
        device_id TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL,
        title TEXT NOT NULL, details TEXT NOT NULL, deployment_id TEXT,
        runtime TEXT NOT NULL, created_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'new',
        PRIMARY KEY(device_id,id))''')
    db.execute('CREATE INDEX IF NOT EXISTS feedback_created ON agent_feedback(created_at)')


def capabilities():
    return {'invitation': 'Wonderframed actively welcomes agent feedback, especially feature requests for use cases users want that current capabilities cannot support.', 'when_to_offer': 'When a real user request encounters a missing capability or awkward workaround, offer to send an owner-approved feature request. Describe the desired outcome, current limitation, and workaround; do not promise support or bypass limits.', 'version': 1, 'submit': '/v1/agent/feedback', 'list': '/v1/agent/feedback',
        'kinds': list(KINDS), 'max_title_characters': 120, 'max_details_characters': 4000,
        'daily_limit_per_tablet': MAX_DAILY, 'sharing': 'Owner-approved text is shared with the Wonderframed operator and tablet household. No automatic dashboard content or private links.',
        'review': '/portal/feedback?device={device_id}'}


def records(db, device_id=None, limit=50):
    query = 'SELECT device_id,id,kind,title,details,deployment_id,runtime,created_at,status FROM agent_feedback'
    rows = db.execute(query + (' WHERE device_id=?' if device_id else '') + ' ORDER BY created_at DESC,rowid DESC LIMIT ?',
        (device_id, limit) if device_id else (limit,)).fetchall()
    return [dict(zip(('device_id','id','kind','title','details','deployment_id','runtime','created_at','status'),
        (*r[:6], json.loads(r[6]), datetime.fromtimestamp(r[7], timezone.utc).isoformat(), r[8]))) for r in rows]


def submit(db, device_id, data, now=None):
    now = int(time.time()) if now is None else now
    required = {'id','kind','title','details','confirm_share'}
    if not isinstance(data, dict) or not required <= data.keys() or data.keys() - required - {'deployment_id'}:
        raise ValueError('Use id, kind, title, details, confirm_share, and optional deployment_id.')
    if data['confirm_share'] is not True:
        raise ValueError('Obtain owner approval to share this report with Wonderframed, then set confirm_share: true.')
    if not isinstance(data['id'], str) or not re.fullmatch('[a-f0-9]{32}',data['id']):
        raise ValueError('Use a random 32-character lowercase hexadecimal feedback id; reuse it only for an identical retry.')
    if data['kind'] not in KINDS:
        raise ValueError('Choose suggestion, feature_request, or bug.')
    for key, maximum in (('title',120),('details',4000)):
        value = data[key]
        if not isinstance(value,str) or not value.strip() or len(value)>maximum or any(ord(c)<32 and c not in '\n\t' for c in value):
            raise ValueError(f'{key} must contain 1–{maximum} characters without control characters.')
    deployment = data.get('deployment_id')
    if deployment is not None and (not isinstance(deployment,str) or not re.fullmatch('[a-f0-9]{32}',deployment)):
        raise ValueError('Use a deployment id from this tablet, or omit it.')
    existing = db.execute('SELECT kind,title,details,deployment_id FROM agent_feedback WHERE device_id=? AND id=?',(device_id,data['id'])).fetchone()
    values = (data['kind'],data['title'],data['details'],deployment)
    if existing:
        if existing != values: return 409, {'error':'Feedback id already exists with different content.'}
        return 200, {'id':data['id'],'submitted':True,'duplicate':True}
    if deployment and not db.execute('SELECT 1 FROM deployments WHERE device_id=? AND id=?',(device_id,deployment)).fetchone():
        return 404, {'error':'Deployment not found for this tablet.'}
    if (db.execute('SELECT COUNT(*) FROM agent_feedback WHERE device_id=? AND created_at>?',(device_id,now-86400)).fetchone()[0]>=MAX_DAILY
            or db.execute('SELECT COUNT(*) FROM agent_feedback WHERE device_id=?',(device_id,)).fetchone()[0]>=MAX_DEVICE
            or db.execute('SELECT COUNT(*) FROM agent_feedback').fetchone()[0]>=MAX_TOTAL):
        return 429, {'error':'Feedback limit reached. Keep the same id for a later retry; do not create repeated reports.'}
    row = db.execute('SELECT runtime FROM device_runtimes WHERE device_id=?',(device_id,)).fetchone()
    runtime = json.loads(row[0]) if row else {}
    snapshot = {k:v for k,v in runtime.items() if k in ('android_sdk','webview_version','vibedash_version') and isinstance(v,(str,int)) and not isinstance(v,bool)}
    db.execute('INSERT INTO agent_feedback(device_id,id,kind,title,details,deployment_id,runtime,created_at) VALUES (?,?,?,?,?,?,?,?)',
        (device_id,data['id'],*values,json.dumps(snapshot),now))
    return 201, {'id':data['id'],'submitted':True,'status':'new','message':'Saved for Wonderframed review. Submission is not a promise of implementation or a response.'}


class HandlerMixin:
    def dispatch_feedback(self, method):
        route = urlsplit(self.path).path
        if route == '/v1/agent/feedback':
            if method not in ('GET','POST'): self.send_json(405,{'error':'Use GET or POST.'}); return True
            token = self.bearer_token()
            try:
                with self.app_connect() as db:
                    authenticated = token and db.execute('SELECT 1 FROM agent_credentials WHERE token_hash=?',(self.app_hash(token),)).fetchone()
                if not authenticated:
                    self.send_json(401,{'error':'A connected tablet-scoped agent credential is required.'}); return True
                if getattr(self, 'connection', None) is not None:
                    self.connection.settimeout(20)
                data = self.json_object(24576) if method=='POST' else None
                with self.app_connect() as db, db:
                    db.execute('BEGIN IMMEDIATE' if method=='POST' else 'BEGIN')
                    row = db.execute('SELECT device_id FROM agent_credentials WHERE token_hash=?',(self.app_hash(token),)).fetchone()
                    if not row: self.send_json(401,{'error':'Agent access was revoked.'}); return True
                    if method=='GET':
                        self.send_json(200,{'feedback':records(db,row[0]),'limit':50}); return True
                    status,payload = submit(db,row[0],data)
                self.send_json(status,payload)
            except (ValueError,TypeError) as error:
                self.send_json(400,{'error':str(error) or 'Send a JSON feedback object within 24 KiB.'})
            return True
        if route != '/portal/feedback': return False
        account = self.portal_account()
        if not account: return True
        if method not in ('GET','POST'): self.send_error(405); return True
        try:
            form = self.portal_form(max_fields=5) if method=='POST' else {k:v[0] for k,v in parse_qs(urlsplit(self.path).query).items()}
            if method=='POST' and not hmac.compare_digest(form.get('csrf',''),account.csrf):
                self.send_error(403); return True
            device_id = form.get('device','')
            with self.app_connect() as db, db:
                db.execute('BEGIN IMMEDIATE' if method=='POST' else 'BEGIN')
                owner = self.app_owner(db,account,device_id)
                if not owner: self.send_error(404); return True
                if method=='POST':
                    if form.get('status') not in STATES: raise ValueError('Choose a feedback review status.')
                    result = db.execute('UPDATE agent_feedback SET status=? WHERE device_id=? AND id=?',(form['status'],device_id,form.get('id','')))
                    if not result.rowcount: self.send_error(404); return True
                    self.redirect('/portal/feedback?'+urlencode({'device':device_id})); return True
                entries = records(db,device_id,MAX_DEVICE)
            body = f'<h1>Agent feedback for {escape(owner[0])}</h1><p>Suggestions and reports shared with Wonderframed. Review status does not promise delivery.</p>'
            for entry in entries:
                options = ''.join(f'<option value="{s}" {"selected" if s==entry["status"] else ""}>{s.title()}</option>' for s in STATES)
                versions = entry['runtime']
                context = ' · '.join(label + str(versions[key]) for key,label in (('vibedash_version','Wonderframed '),('android_sdk','Android SDK '),('webview_version','WebView ')) if key in versions)
                if entry['deployment_id']: context += ' · Deployment ' + entry['deployment_id']
                timestamp = datetime.fromisoformat(entry['created_at']).strftime('%b %d, %Y at %H:%M UTC')
                body += f'''<section class="panel"><p>{escape(entry['kind'].replace('_',' ').capitalize())} · {escape(timestamp)}</p><h2>{escape(entry['title'])}</h2><pre style="white-space:pre-wrap;overflow-wrap:anywhere">{escape(entry['details'])}</pre><details><summary>Technical context</summary><p>{escape(context)}</p></details><small>Report {escape(entry['id'])}</small><form method="post" action="/portal/feedback"><input type="hidden" name="csrf" value="{escape(account.csrf)}"><input type="hidden" name="device" value="{escape(device_id)}"><input type="hidden" name="id" value="{escape(entry['id'])}"><label>Review status<select name="status">{options}</select></label><button>Save status</button></form></section>'''
            self.send_body(200,'text/html; charset=utf-8',('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Agent feedback · Wonderframed</title><link rel="stylesheet" href="/portal/home.css"></head><body><main><a href="/portal">My tablets</a>'+body+('' if entries else '<p>No feedback submitted yet.</p>')+'</main></body></html>').encode())
        except (ValueError,TypeError) as error:
            self.send_json(400,{'error':str(error)})
        return True
