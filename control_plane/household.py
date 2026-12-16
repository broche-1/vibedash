"""Shared household memberships and single-use, explicitly accepted invitations."""
from html import escape
import hmac
import re
import secrets
import time
from urllib.parse import parse_qs, urlsplit, urlencode

TTL = 24 * 60 * 60
MAX_MEMBERS = 8


def initialize(db):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    # Preserve every existing owner while removing the one-account-per-device constraint.
    primary = [r[1] for r in db.execute('PRAGMA table_info(device_owners)') if r[5]]
    if primary == ['device_id']:
        db.execute('CREATE TABLE device_owners_shared(device_id TEXT NOT NULL, subject TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(device_id,subject))')
        db.execute('INSERT INTO device_owners_shared SELECT device_id,subject,name FROM device_owners')
        db.execute('DROP TABLE device_owners')
        db.execute('ALTER TABLE device_owners_shared RENAME TO device_owners')
    db.execute('CREATE TABLE IF NOT EXISTS household_members(device_id TEXT NOT NULL, subject TEXT NOT NULL, label TEXT NOT NULL, PRIMARY KEY(device_id,subject))')
    db.execute('CREATE TABLE IF NOT EXISTS household_invites(token_hash TEXT PRIMARY KEY, device_id TEXT NOT NULL, invited_by TEXT NOT NULL, label TEXT NOT NULL, expires_at INTEGER NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS agent_memberships(token_hash TEXT PRIMARY KEY, subject TEXT NOT NULL)')
    # Attribute legacy credentials only when the existing household member is unambiguous.
    db.execute('''INSERT OR IGNORE INTO agent_memberships SELECT a.token_hash,MIN(o.subject) FROM agent_credentials a
        JOIN device_owners o ON o.device_id=a.device_id GROUP BY a.token_hash HAVING COUNT(*)=1''')


def members(db, device_id, subject):
    return [{'id':o[0], 'name':o[1] or 'Household member who paired this tablet','you':o[0]==subject} for o in db.execute('''
        SELECT o.subject,m.label FROM device_owners o LEFT JOIN household_members m ON m.device_id=o.device_id AND m.subject=o.subject
        WHERE o.device_id=? ORDER BY o.rowid''',(device_id,))]


def rename_tablet(db, device_id, subject, current_name, new_name):
    """Called under BEGIN IMMEDIATE. Every member sees the same tablet name."""
    owner = db.execute('SELECT name FROM device_owners WHERE device_id=? AND subject=?',
                       (device_id, subject)).fetchone()
    if not owner:
        raise ValueError('Tablet not found in your account.')
    if current_name != owner[0]:
        raise ValueError('The tablet name has changed. Check the current name and try again.')
    if not isinstance(new_name, str) or not new_name.isprintable() or not 1 <= len(new_name.strip()) <= 60:
        raise ValueError('Enter a tablet name between 1 and 60 printable characters.')
    name = new_name.strip()
    db.execute('UPDATE device_owners SET name=? WHERE device_id=?', (name, device_id))
    return name


def invite(db, device_id, subject, label, hash_token, now):
    if not db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?',(device_id,subject)).fetchone():
        raise ValueError('Tablet not found in your account.')
    if not isinstance(label,str) or not 1<=len(label.strip())<=60 or not label.isprintable():
        raise ValueError('Give the household member a name, such as Alex or Sam (1–60 characters).')
    if len(members(db,device_id,subject)) >= MAX_MEMBERS: raise ValueError('This tablet already has eight household members.')
    db.execute('DELETE FROM household_invites WHERE expires_at<=?',(now,))
    # One pending invitation from each household member. A fresh link replaces their previous link.
    db.execute('DELETE FROM household_invites WHERE device_id=? AND invited_by=?',(device_id,subject))
    token=secrets.token_urlsafe(32)
    db.execute('INSERT INTO household_invites VALUES (?,?,?,?,?)',(hash_token(token),device_id,subject,label.strip(),now+TTL))
    return token


def accept(db, token, subject, hash_token, now):
    if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',token): raise ValueError('This invitation is invalid.')
    row=db.execute('''SELECT i.device_id,i.label,o.name FROM household_invites i JOIN device_owners o
        ON o.device_id=i.device_id AND o.subject=i.invited_by WHERE i.token_hash=? AND i.expires_at>?''',(hash_token(token),now)).fetchone()
    if not row: raise ValueError('This invitation expired, was cancelled, or has already been used. Ask a household member for a new link.')
    device_id,label,name=row
    if db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?',(device_id,subject)).fetchone():
        raise ValueError('This account already has access. Use a different Google account to add another household member; the invitation is still available.')
    if len(members(db,device_id,subject))>=MAX_MEMBERS: raise ValueError('This tablet already has eight household members.')
    db.execute('INSERT INTO device_owners VALUES (?,?,?)',(device_id,subject,name))
    db.execute('INSERT INTO household_members VALUES (?,?,?)',(device_id,subject,label))
    db.execute('DELETE FROM household_invites WHERE token_hash=?',(hash_token(token),))
    return device_id


def remove(db, device_id, actor, target):
    if not db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?',(device_id,actor)).fetchone(): raise ValueError('Tablet not found in your account.')
    if len(members(db,device_id,actor))<=1: raise ValueError('Keep at least one household member. To remove the tablet entirely, use Unpair tablet.')
    if not db.execute('SELECT 1 FROM device_owners WHERE device_id=? AND subject=?',(device_id,target)).fetchone(): raise ValueError('Household member not found.')
    keys=[r[0] for r in db.execute('SELECT a.token_hash FROM agent_credentials a JOIN agent_memberships m ON m.token_hash=a.token_hash WHERE a.device_id=? AND m.subject=?',(device_id,target))]
    for key in keys:
        db.execute('DELETE FROM assistant_connections WHERE device_id=? AND credential_hash=?',(device_id,key))
        db.execute('DELETE FROM agent_credentials WHERE device_id=? AND token_hash=?',(device_id,key))
        db.execute('DELETE FROM agent_memberships WHERE token_hash=?',(key,))
    db.execute('DELETE FROM assistant_oauth_codes WHERE device_id=? AND subject=?',(device_id,target))
    db.execute('DELETE FROM household_invites WHERE device_id=? AND invited_by=?',(device_id,target))
    db.execute('DELETE FROM household_members WHERE device_id=? AND subject=?',(device_id,target))
    db.execute('DELETE FROM device_owners WHERE device_id=? AND subject=?',(device_id,target))


class HandlerMixin:
    def dispatch_household(self, method):
        route=urlsplit(self.path).path
        if route not in ('/portal/household','/portal/join','/v1/agent/household'): return False
        if route=='/v1/agent/household': self.household_agent(method); return True
        account=self.portal_account()
        if account is None: return True
        if account.subject is None: self.send_error(404); return True
        if method=='GET' and route=='/portal/join':
            self.household_page('<h1>Join a household tablet</h1><p>Use the Google account you want to add. Joining gives you the same access as the other household members: experiences, settings, PIN changes, assistant connections, and household access.</p>'
                f'<form action="/portal/join" method="post"><input type="hidden" name="csrf" value="{escape(account.csrf)}"><input name="invite" type="hidden" data-invite><p>The tablet and its existing content stay in place.</p><button data-join disabled>Join tablet with this account</button><p data-invite-help>Open the invitation link a household member shared with you.</p></form>')
            return True
        if method=='GET' and route=='/portal/household':
            device_id=parse_qs(urlsplit(self.path).query).get('device',[''])[0]
            with self.app_connect() as db:
                if not self.app_owner(db,account,device_id): self.send_error(404); return True
                self.household_manage(db,account,device_id)
            return True
        if method!='POST': self.send_error(405); return True
        try:
            form=self.portal_form(max_fields=8)
            if not hmac.compare_digest(form.get('csrf',''),account.csrf): self.send_error(403); return True
            with self.app_connect() as db,db:
                db.execute('BEGIN IMMEDIATE')
                if route=='/portal/join':
                    accept(db,form.get('invite'),account.subject,self.app_hash,int(time.time()))
                    self.redirect('/portal'); return True
                device_id=form.get('device','')
                if not self.app_owner(db,account,device_id): self.send_error(404); return True
                action=form.get('action')
                if action=='rename':
                    rename_tablet(db, device_id, account.subject, form.get('current_name'), form.get('new_name'))
                    self.redirect('/portal')
                    return True
                if action=='invite':
                    if form.get('confirm')!='yes': raise ValueError('Confirm that this household member should have full access.')
                    token=invite(db,device_id,account.subject,form.get('label'),self.app_hash,int(time.time()))
                    self.household_manage(db,account,device_id,self.app_origin+'/portal/join#invite='+token)
                elif action=='cancel':
                    db.execute('DELETE FROM household_invites WHERE device_id=? AND token_hash=?',(device_id,form.get('invitation')))
                    self.redirect('/portal/household?'+urlencode({'device':device_id}))
                elif action=='remove':
                    if form.get('confirm')!='yes': raise ValueError('Confirm removal of this household member and their assistant access.')
                    remove(db,device_id,account.subject,form.get('member'))
                    self.redirect('/portal' if form.get('member')==account.subject else '/portal/household?'+urlencode({'device':device_id}))
                else: raise ValueError('Unknown household action.')
        except (ValueError,TypeError) as error:
            self.household_page('<h1>Household access wasn’t changed</h1><p>'+escape(str(error))+'</p><p><a href="/portal">Back to your tablets</a></p>',400)
        return True

    def household_page(self, body, status=200, *, form_redirect=None):
        self.send_body(status,'text/html; charset=utf-8',('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Household access · Wonderframed</title><link rel="stylesheet" href="/portal/home.css"><script src="/portal/household.js" defer></script><link rel="icon" type="image/png" sizes="32x32" href="/icons/portal-32.png"><link rel="icon" href="/icons/favicon.ico" sizes="any"><link rel="apple-touch-icon" sizes="180x180" href="/icons/portal-180.png"><link rel="manifest" href="/site.webmanifest"><meta name="apple-mobile-web-app-title" content="Wonderframed"><meta name="theme-color" content="#21182f"></head><body><main><header class="topbar"><a href="/portal">My tablets</a></header>'+body+'</main></body></html>').encode(), form_redirect=form_redirect)

    def household_manage(self,db,account,device_id,link=None):
        name=self.app_owner(db,account,device_id)[0]
        fields=f'<input type="hidden" name="csrf" value="{escape(account.csrf)}"><input type="hidden" name="device" value="{escape(device_id)}">'
        body=f'<h1>Household members for {escape(name)}</h1><p>Separate Google accounts. One shared tablet. Every household member can manage experiences, settings, the tablet PIN, assistants, and household access.</p>'
        if link:
            body+=f'<section class="panel"><h2>Invitation ready</h2><p>Share this link privately with the household member you’re adding. It can be used once and expires in 24 hours. Creating a new invitation replaces your previous link.</p><label>Invitation link<input readonly data-invite-link value="{escape(link)}"></label><button type="button" data-copy-invite>Copy invitation</button><p role="status" data-invite-feedback>Nothing has been sent automatically.</p></section>'
        parents=members(db,device_id,account.subject)
        for parent in parents:
            body+=f'<section class="panel"><h2>{escape(parent["name"])}{" · You" if parent["you"] else ""}</h2><p>Full tablet access</p>'
            if len(parents)>1:
                body+=f'<details><summary>{"Leave this tablet" if parent["you"] else "Remove access"}</summary><form action="/portal/household" method="post">{fields}<input type="hidden" name="action" value="remove"><input type="hidden" name="member" value="{escape(parent["id"])}"><label class="confirmation"><input type="checkbox" name="confirm" value="yes" required>Remove this household member’s access and their connected assistants. Other household members and the tablet’s content stay in place.</label><button class="button-danger">{"Leave tablet" if parent["you"] else "Remove household member"}</button></form></details>'
            body+='</section>'
        body+=f'<form action="/portal/household" method="post">{fields}<input type="hidden" name="action" value="invite"><h2>Invite another household member</h2><label>Household member’s name<input name="label" placeholder="Alex or Sam" maxlength="60" required></label><label class="confirmation"><input type="checkbox" name="confirm" value="yes" required>This household member should have full access to this tablet.</label><button>Create invitation link</button></form>'
        pending=db.execute('SELECT token_hash,label FROM household_invites WHERE device_id=? AND expires_at>?',(device_id,int(time.time()))).fetchall()
        for key,label in pending:
            body+=f'<form action="/portal/household" method="post">{fields}<input type="hidden" name="action" value="cancel"><input type="hidden" name="invitation" value="{key}"><p>Pending invitation for {escape(label)}</p><button class="button-secondary">Cancel invitation</button></form>'
        self.household_page(body)

    def household_agent(self,method):
        if method not in ('GET','POST'): self.send_error(405); return
        token=self.bearer_token()
        try:
            data=self.json_object() if method=='POST' else {}
            with self.app_connect() as db,db:
                db.execute('BEGIN IMMEDIATE' if method=='POST' else 'BEGIN')
                row=db.execute('SELECT a.device_id,m.subject FROM agent_credentials a LEFT JOIN agent_memberships m ON m.token_hash=a.token_hash WHERE a.token_hash=?',(self.app_hash(token or ''),)).fetchone()
                if not token or not row: self.send_json(401,{'error':'A connected device-scoped agent credential is required.'}); return
                device_id,subject=row
                if method=='GET':
                    self.send_json(200,{'members':members(db,device_id,subject),'invitation_ttl_seconds':TTL,'permissions':'full_tablet_management'}); return
                if data.get('action') == 'rename':
                    if data.get('device_id') != device_id:
                        raise ValueError('Check the connected tablet ID before renaming.')
                    name = rename_tablet(db, device_id, subject, data.get('current_name'), data.get('new_name'))
                    self.send_json(200, {'device_id': device_id, 'device_name': name})
                    return
                if data.get('action')!='invite' or data.get('confirm_full_access') is not True: raise ValueError('Obtain household approval for full tablet access, then use action invite and confirm_full_access: true.')
                secret=invite(db,device_id,subject,data.get('member_name'),self.app_hash,int(time.time()))
                self.send_json(201,{'invite_url':self.app_origin+'/portal/join#invite='+secret,'expires_in':TTL,'single_use':True,'permissions':'full_tablet_management'})
        except (ValueError,TypeError) as error:
            self.send_json(400,{'error':str(error)})
