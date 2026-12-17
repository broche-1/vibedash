"""Owner-facing tablet overview. Technical controls stay in explicit fallback sections."""
from datetime import datetime, timezone
from html import escape as esc
from urllib.parse import urlencode, urlsplit

import secrets

if __package__:
    from . import agent_connect, launcher, hosted, assistant_oauth
else:
    import agent_connect, launcher, hosted, assistant_oauth


def age(health):
    if not health['last_seen']:
        return 'Waiting for its first check-in'
    seconds = max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(health['last_seen'])).total_seconds())
    if seconds < 60: return 'Checked in just now'
    if seconds < 3600: return f'Checked in {int(seconds // 60)} min ago'
    if seconds < 86400: return f'Checked in {int(seconds // 3600)} hr ago'
    return f'Checked in {int(seconds // 86400)} days ago'


def describe(handler, db, device_id, release):
    if not release: return ('Your screen', 'dashboard', None)
    url = release['url']
    connected = hosted.identify(db, device_id, url)
    if connected:
        row = db.execute('SELECT title FROM app_releases WHERE device_id=? AND id=?', (device_id, connected[0])).fetchone()
        return (row[0], 'dashboard', '/portal/apps/preview?' + urlencode({'device':device_id,'id':connected[0]}))
    prefix = (handler.app_origin or '') + '/v1/device/apps/'
    if url.startswith(prefix):
        identifier = url[len(prefix):]
        row = db.execute('SELECT title FROM app_releases WHERE device_id=? AND id=?',(device_id,identifier)).fetchone()
        return (row[0] if row else 'Interactive experience', 'game', '/portal/apps/preview?' + urlencode({'device':device_id,'id':identifier}))
    media = handler.media_release(url)
    if media: return ('Living portrait' if media[2] == 'mp4' else 'Artwork', 'art', None)
    return ('Household dashboard' if handler.managed_release_id(url) else (urlsplit(url).hostname or 'Hosted screen'), 'dashboard', None)


def device_card(handler, db, account, info):
    device_id,url,name,current,previous,health,pending_link,has_agent,provider = info
    library = launcher.manifest(db,device_id)
    runtime = db.execute('SELECT runtime FROM device_runtimes WHERE device_id=?',(device_id,)).fetchone()
    reported = health['displayed']
    fields = f'<input type="hidden" name="csrf" value="{esc(account.csrf)}"><input type="hidden" name="device" value="{esc(device_id)}">'
    query = urlencode({'device':device_id})
    title,kind,preview_link = describe(handler,db,device_id,reported or current)
    current_title,current_kind,_ = describe(handler,db,device_id,current)
    items = library['items'] if library['enabled'] else ([{'title':current_title,'kind':current_kind,'requires_pin':False,'hidden':False,'deployment_id':current['id'],'url':current['url']}] if current else [])
    online = health['status'] == 'online'
    seen = health['last_seen'] is not None
    home = library['enabled'] and not reported and seen and health.get('surface',{}).get('mode') == 'home'
    if reported:
        state = ('Showing ' if online else 'Last showing ') + title
        detail = 'Your tablet has this experience open.' if online else 'The tablet is offline. This is its last reported screen.'
    elif home:
        state = 'On Home' if online else 'Last reported on Home'
        visible = sum(not i['hidden'] for i in items)
        detail = f'{visible} experience{"s" if visible != 1 else ""} available to choose on the tablet.'
    elif not online and seen:
        state = 'Offline'
        detail = 'Changes will reach this tablet when it reconnects.'
    elif current and current['status'] == 'failed':
        state = 'Needs attention'
        detail = 'The latest experience couldn’t open. Your assistant can help fix it.'
    elif items:
        state = 'Waiting for the tablet'
        detail = 'Your experience is ready. The tablet has not reported opening it yet.'
    else:
        state = 'Ready for your first experience' if has_agent else 'Let’s make it yours'
        detail = 'Ask your assistant to create something for this tablet.' if has_agent else 'Connect your assistant to build and update your screen.'
    status = {'online':'Online','offline':'Offline','unknown':'Not checked in yet'}[health['status']]
    body = f'''<article class="tablet-overview" data-tablet="{esc(name)}">
      <header class="tablet-heading"><div><p class="eyebrow">Your tablet</p><h1>{esc(name)}</h1></div>
      <span class="connection {health['status']}"><i aria-hidden="true"></i>{status}</span></header>
      <p class="check-in">{esc(health.get('status_message', age(health)))}</p>
      <section class="screen-summary" aria-label="Tablet screen"><div class="screen-copy"><span class="eyebrow">{'Now' if online else 'Tablet status'}</span>
      <h2>{esc(state)}</h2><p>{esc(detail)}</p></div>'''
    # Only embed previews whose existing private route authorizes the displayed release.
    if reported and account.subject is not None and (handler.media_release(reported['url']) or handler.managed_release_id(reported['url'])):
        source = '/portal/preview?' + urlencode({'device':device_id,'release':reported['id']})
        media = handler.media_release(reported['url'])
        if media and media[2] == 'mp4': visual = f'<video src="{esc(source)}" muted autoplay loop playsinline aria-label="Artwork preview"></video>'
        elif media: visual = f'<img src="{esc(source)}" alt="Artwork on {esc(name)}">'
        else: visual = f'<iframe sandbox title="Preview of {esc(name)}" src="{esc(source)}" tabindex="-1"></iframe>'
        body += f'<figure class="preview"><div class="preview-window">{visual}</div><figcaption>Preview of the last reported version · not a live screen capture</figcaption></figure>'
    else:
        icon = '⌂' if home else ('◉' if reported else '✦')
        body += f'<div class="screen-symbol {"is-home" if home else ""}" aria-hidden="true">{icon}<span>{"Home" if home else kind.title() if items else "Your next idea"}</span></div>'
    body += '</section>'
    body += '<p><a href="/portal/feedback?' + query + '">Agent feedback</a></p>'
    if current and current['status'] == 'failed':
        kept = 'Your tablet is still showing the previous experience.' if reported and reported['id'] != current['id'] else ('Your tablet is on Home.' if home else 'The tablet could not open the new version.')
        recovery_hint = ' or review recovery below' if previous else ''
        body += f'<aside class="update-notice" role="status"><strong>The latest update couldn’t open</strong><p>{kept} Ask your assistant to check the update{recovery_hint}.</p></aside>'
    elif current and current['status'] == 'pending':
        body += '<p class="update-pending">' + esc(current['status_message']) + '</p>'
    if account.subject is not None:
        if not items:
            body += '<section class="connection-card"><h2>Pick a first screen</h2><p>Try a game, a little learning, art, or a simple board. No extra accounts.</p><a class="button" href="/portal/setup?' + query + '">Choose a starter</a></section>'
        if has_agent:
            assistant = agent_connect.PROVIDERS[provider][0] if provider else 'Your assistant'
            launch = handler.assistant_launch(provider, 'Ask your assistant for a change') if provider else ''
            body += f'''<section class="agent-handoff" aria-label="Your assistant"><div class="agent-status"><span class="agent-mark" aria-hidden="true">✦</span><div><strong>{esc(assistant)} is connected</strong><p>Ask for a change. Your assistant handles the setup.</p></div></div>'''
            if launch:
                body += launch + '</section>'
            else:
                body += f'''<details class="request-composer"><summary class="button">Ask your assistant for a change <span aria-hidden="true">↗</span></summary><div class="request-content">
              <label>What would you like to change?<textarea data-change rows="3" placeholder="Add a dinner board, change a game, or protect a dashboard…"></textarea></label>
              <div class="request-examples" aria-label="Example requests"><button type="button" data-suggestion="Add a dinner board to this tablet.">Add a dinner board</button><button type="button" data-suggestion="Help me protect a dashboard with the tablet’s PIN. Ask which dashboard if needed.">Protect a dashboard</button><button type="button" data-suggestion="Help me change the experiences available on Home.">Change Home</button></div>
              <button type="button" data-copy-change>Copy request</button><p class="handoff-feedback" role="status" aria-live="polite" data-change-feedback>Copy the request, then paste it into your assistant’s chat. Nothing is sent automatically.</p>{launch}
              <details class="manual-copy"><summary>View the full request</summary><textarea data-full-request readonly rows="7" aria-label="Full request for your assistant"></textarea></details>
            </div></details></section>'''
        else:
            body += '<section class="connect-first"><h2>Start with your assistant</h2><p>Choose who will help create and look after this tablet’s experiences.</p>'
            body += assistant_picker(fields,pending_link,False) + '</section>'
    notice = assistant_oauth.connection_notice(db, account.subject, device_id)
    if notice:
        body += '<aside class="update-notice" role="status"><p>' + esc(notice) + '</p></aside>'
    body += '<section class="collection" aria-label="Your experiences"><div class="section-heading"><h2>Your experiences</h2>'
    if account.subject is not None:
        body += f'<a href="/portal/launcher?{query}">Manage on the web</a>' if library['enabled'] else f'<a href="/portal/apps?{query}">View app library</a>'
    body += '</div>'
    if items:
        body += '<div class="experience-grid">'
        for item in items:
            release = {'id':item['deployment_id'],'url':item['url']}
            _,_,link = describe(handler,db,device_id,release)
            category = {'game':'Game','dashboard':'Dashboard','art':'Artwork','other':'Experience'}.get(item['kind'],'Experience')
            symbol = {'game':'✚','dashboard':'▤','art':'◒','other':'✦'}.get(item['kind'],'✦')
            tags = ('<span class="item-tag">Tablet PIN</span>' if item['requires_pin'] else '') + ('<span class="item-tag">Hidden on tablet</span>' if item['hidden'] else '')
            body += f'<article class="experience-card"><div class="experience-art {esc(item["kind"])}" aria-hidden="true">{symbol}</div><div class="experience-copy"><p class="eyebrow">{category}</p><h3>{esc(item["title"])}</h3><div class="item-tags">{tags}</div>'
            if link and account.subject is not None: body += f'<a href="{esc(link)}">Preview experience <span aria-hidden="true">↗</span></a>'
            body += '</div></article>'
        body += '</div>'
    else:
        body += '<div class="empty-collection"><span aria-hidden="true">✦</span><p>Your first idea belongs here.</p><p class="muted">Start with a small game, a useful board, or a living portrait.</p></div>'
    body += '</section>'
    if account.subject is not None and has_agent:
        body += f'<a class="explore-link" href="/portal/starters?{query}"><div><strong>What else could this tablet be?</strong><span>Explore ideas for games, family boards, and more.</span></div><span aria-hidden="true">→</span></a>'
    body += '<section class="portal-utilities" aria-label="Settings and help"><h2>Settings &amp; help</h2><p class="muted utility-intro">Your assistant can handle most changes. These controls are here when you need them.</p>'
    body += '<details class="utility"><summary>Tablet settings</summary><div class="utility-body">'
    body += f'<p><strong>{esc(name)}</strong> · {status}</p>'
    if account.subject is not None:
        body += (f'<form action="/portal/household" method="post">{fields}'
                 f'<input type="hidden" name="action" value="rename">'
                 f'<input type="hidden" name="current_name" value="{esc(name)}">'
                 f'<label>Tablet name<input name="new_name" value="{esc(name)}" maxlength="60" required></label>'
                 '<p class="muted">Everyone in your household and their connected assistants will see this name.</p>'
                 '<button type="submit">Rename tablet</button></form>')
        body += f'<p><a href="/portal/launcher?{query}">Home tiles &amp; tablet PIN</a></p><p><a href="/portal/apps?{query}">App library &amp; versions</a></p>'
        body += assistant_picker(fields,pending_link,has_agent)
    body += '</div></details>'
    if current and previous:
        previous_id,previous_url = previous
        old_title,_,old_link = describe(handler,db,device_id,{'url':previous_url})
        wrapper = ((urlsplit(previous_url).hostname or '') == 'muse.ai' or (urlsplit(previous_url).hostname or '').endswith('.muse.ai')) and urlsplit(previous_url).path.startswith('/s/')
        body += f'<details class="utility"><summary>Recovery</summary><div class="utility-body"><h3>Review a previous version</h3><p>{esc(old_title)}</p>'
        if wrapper:
            body += '<p>This older version is an assistant share page. Ask your assistant to publish a standalone version instead of restoring it here.</p>'
        else:
            if old_link: body += f'<a href="{esc(old_link)}">Preview this version</a>'
            body += f'<p>Check this version before restoring. A successful page load does not verify that every feature works.</p><form method="post" action="/portal/rollback">{fields}<input type="hidden" name="id" value="{secrets.token_hex(16)}"><input type="hidden" name="target_id" value="{previous_id}"><input type="hidden" name="current_id" value="{current["id"]}"><button>Restore this version</button></form>'
        body += '</div></details>'
    body += '<details class="utility"><summary>Advanced publishing</summary><div class="utility-body"><p>For a standalone hosted website only. Ask your assistant to publish games and apps through the app library.</p>'
    manual_url = '' if handler.app_origin and (url or '').startswith(handler.app_origin+'/v1/device/') else (url or '')
    body += f'<form method="post" action="/portal/assign">{fields}<label>Standalone website URL<input type="url" name="url" value="{esc(manual_url)}" placeholder="https://…" required></label><button>Assign website</button></form></div></details>'
    body += f'<details class="utility"><summary>Diagnostics</summary><div class="utility-body"><p>Connection: {status}</p>'
    if health['last_seen']: body += f'<p>Last check-in: <time datetime="{health["last_seen"]}">{health["last_seen"]}</time></p>'
    if runtime:
        import json
        r=json.loads(runtime[0]);body += f'<p>Wonderframed {esc(r.get("vibedash_version","unknown"))} · Android API {r.get("android_sdk","unknown")} · WebView {esc(r.get("webview_version","unknown"))}</p>'
    body += f'<p>Tablet ID: <code>{esc(device_id)}</code></p>'
    if current: body += f'<p>Latest deployment: {esc(current["status_message"])} · <code>{esc(current["id"])}</code></p><p>Assigned source: <code>{esc(current["url"])}</code></p>'
    if reported: body += f'<p>Last reported source: <code>{esc(reported["url"])}</code></p>'
    body += '</div></details>'
    if account.subject is not None:
        body += f'''<details class="utility access-settings"><summary>Access &amp; removal</summary><div class="utility-body"><p><a href="/portal/household?{query}">Household members &amp; access</a></p><p>These controls affect who can update this tablet.</p><details><summary>Advanced agent credentials</summary><form method="post" action="/portal/grant">{fields}<button>Create agent token</button></form><form method="post" action="/portal/revoke">{fields}<button class="button-secondary">Revoke all agent tokens</button></form></details>
          <div class="danger-zone"><h3>Remove this tablet</h3><p>Unpairing removes this tablet for every household member, including its assignment history and assistant connections. To leave individually, use Household members &amp; access.</p><form method="post" action="/portal/unpair">{fields}<label class="confirmation"><input type="checkbox" name="confirm" value="yes" required> Remove this tablet, its assignment history, and its agent tokens</label><button class="button-danger">Unpair tablet</button></form></div></div></details>'''
    return body + '</section></article>'


def assistant_picker(fields,pending,has_agent):
    choices = ''.join(f'<button name="provider" value="{key}">{esc(value[0])}</button>' for key,value in agent_connect.PROVIDERS.items())
    resume = f'<a href="/portal/assistant/{pending}">Continue assistant setup</a>' if pending else ''
    return f'<form method="post" action="/portal/assistant" class="assistant-picker">{fields}<h3>{"Connect another assistant" if has_agent else "Connect your assistant"}</h3>{resume}<div class="assistant-choices">{choices}</div></form>'
