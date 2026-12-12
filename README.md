# Wonderframed Android prototype

Wonderframed is a native Android runtime that displays hosted HTTPS apps on a tablet. The prototype uses Wikipedia’s Calendar article as a temporary page for checking touch, scrolling, and rotation.

Agents building a dashboard should start with the [household dashboard agent guide](public/agent-guide.md). It’s also [available on Vercel](https://vibedash-phi.vercel.app/agent-guide) for cloud agents.

## Build and run

Use JDK 17, Gradle 8.11.1, Android SDK Platform 36, and Android SDK Build-Tools 35.0.0. Configure the SDK through Android Studio or set `ANDROID_HOME`.

```sh
gradle :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Open **Wonderframed** from the launcher on an Android 11 or newer device. Use a stock tablet for the physical smoke test.

- Check that the article fills the screen, scrolling and same-origin links respond to touch, and the display remains awake while the app is foregrounded.
- Rotate the tablet and verify the page still renders.
- With Wi-Fi off, open the app and check that a failed load offers **Try again**. Reconnect and retry.
- Swipe from a screen edge to reveal Android’s system bars and leave the app.

## Prototype APK updates

See [Android prototype updates](docs/android-prototype-updates.md) for GitHub Releases, signing, tablet permissions, and the bench acceptance checklist. This is separate from dashboard publishing.

## Shared household access

A tablet can belong to up to eight household members using separate Google accounts. Existing single-owner records migrate in place. Invite another household member through the connected agent (`GET/POST /v1/agent/household`) or **Access & removal → Household members & access**. Invitations grant equal management access, expire after 24 hours, are single-use, and require an explicit accept after sign-in. Links contain no tablet credential; invitation records store token hashes. The short-lived Google sign-in handoff preserves the invitation until the recipient can accept it.

Removing a household member revokes their attributed agent credentials and pending invitations without changing the screen, library, PIN, or other household members. The final household member cannot leave without explicitly unpairing the tablet. Unpairing affects every household member. See the [agent guide](public/agent-guide.md#share-a-tablet-with-another-household-member) for the authorized invitation workflow.

## Family launcher and tablet PIN

Wonderframed 0.3.0 adds an opt-in native Home screen with up to 32 experience tiles and optional six-digit tablet PIN protection. Agents configure it through `GET/POST /v1/agent/launcher`; the [agent guide](public/agent-guide.md#configure-the-family-launcher-through-an-agent) documents fields, capabilities, and authorization. The portal’s Family launcher page is a fallback. No PIN is set by default.

Home also includes a small portal QR code in the top-right corner; tap it to enlarge, then scan with a phone. It opens the ordinary sign-in portal and contains no credentials or PIN.

Selecting a protected tile opens a native keypad. Home, backgrounding, and restart relock it. Offline manifest and PIN verifier are encrypted with Android Keystore; neither enters a WebView. Five failed attempts begin an increasing cooldown. Protection is a tablet access gate within Wonderframed, not an Android kiosk lock or authentication for a public website. Remote protection changes apply when the tablet reconnects and syncs.

The launcher always starts on Home, keeps a native Home control visible, and preserves lock settings across updates with the same managed `app_id`. Previously downloaded managed apps and media reopen offline. A hosted page still needs connectivity. Games should checkpoint local saves before Home closes their WebView.

## Assign a page remotely

The bench registry uses Python 3 and SQLite. From the project directory, start it on loopback.

```sh
export VIBEDASH_PORTAL_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
printf '%s\n' "$VIBEDASH_PORTAL_PASSWORD"
python3 control_plane/registry.py serve
```

Keep the printed password private. Expose the loopback server through an HTTPS reverse proxy reachable from the tablet and phone, with a certificate both trust. Keep the HTTP listener private and restrict the proxy to your test network. The portal uses one bench operator login.

Configure the installed debug build with the registry’s HTTPS origin. Use `run-as` to write the config into the app’s private storage.

```sh
adb shell am force-stop com.vibedash.runtime
adb shell 'run-as com.vibedash.runtime mkdir -p files'
printf '%s\n' '{"registry":"https://registry.example.com"}' |
    adb shell -T 'run-as com.vibedash.runtime sh -c "cat > files/device.json"'
```

Replace the example origin before running the command. Relaunch Wonderframed and scan the QR code with a phone. Sign in as **operator** using the printed password. The portal fills in the pairing code from the QR link. Enter a device name and select **Pair tablet**, then enter an HTTPS URL under the new tablet and select **Assign page**.

You can also open `/portal` on the same HTTPS origin and type the displayed code. The code expires after 10 minutes and can be claimed once. The app shows a fresh code after expiry when it can reach the registry. Existing debug configs with an explicit token still work.

The app polls immediately when opened and waits 15 seconds between subsequent polls. Assign one URL and confirm it loads before assigning a second. With the tablet offline, confirm polling preserves the current page, then reconnect and check that the new assignment arrives.

### Refresh the screen

Tap **Refresh** on the tablet to check Wonderframed for an assignment and reload the current hosted page if its assignment has not changed. For a Wonderframed-published snapshot, Refresh checks for a newer published version. Source collection still belongs to the process that publishes that snapshot.

For hosted pages, **Auto-refresh** can reload the page every minute, every 5 or 15 minutes, hourly, or every 24 hours while the app is open. The setting is off by default and saved for that dashboard URL on that tablet. Wonderframed keeps the working page visible if a refresh fails. A reload does not verify that an upstream source has newer data.

When a page is already visible, Android keeps it on screen and interactive while the update loads. A failed update leaves that page in place and reports the new deployment as failed. After an app restart, Wonderframed tries the last confirmed URL first. The hosted page must still be reachable to reload it.

For CLI-only operation, start the registry without `VIBEDASH_PORTAL_PASSWORD` and use `claim YOUR_CODE kitchen` and `assign kitchen https://en.wikipedia.org/wiki/Calendar` with `registry.py`.

## Customer pilot setup

Use a single HTTPS registry instance with a persistent disk. The [Render Blueprint](render.yaml) is one deployment option. It uses a paid single-instance web service and stores SQLite under `/var/data`. Keep the Vercel site for the public guide and health probe.

1. Choose the registry’s public HTTPS origin. Create a Google OAuth web client and register its exact callback URL as `https://<registry-host>/portal/callback`.
2. Set `VIBEDASH_PUBLIC_ORIGIN`, `VIBEDASH_GOOGLE_CLIENT_ID`, and `VIBEDASH_GOOGLE_CLIENT_SECRET` on the registry. Leave `VIBEDASH_PORTAL_PASSWORD` unset for customer accounts. Keep the OAuth secret in the host’s environment settings.
3. Build the tablet app with its registry origin. For a local test build, use `gradle :app:assembleDebug -PvibedashRegistryOrigin=https://<registry-host>`. Use that same Gradle property when building the signed release bundle for distribution.
4. Open Wonderframed on a fresh install. Scan its QR code with the phone’s camera, sign in with Google, and name the tablet. Choose your assistant and share the connection message. Supported OAuth connectors open an owner consent screen. Only legacy runtimes with secure credential-generation and storage support use six-digit approval codes. Each Google account sees its own tablets. Under **Device access**, the owner can issue or revoke agent tokens or unpair the device.

Unpairing permanently invalidates the old tablet credential and removes the tablet’s assignments and agent tokens. When the app next reaches the registry, it clears the old assignment and generates a fresh pairing identity. The bench operator mode and manually provisioned debug builds remain available for development.

## Deploy from an agent

The Vercel deployment exposes a public `GET /health` probe for checking whether a cloud agent can reach the site. The bench registry serves the device and deployment API.

For cloud agent tests, set `VIBEDASH_AGENT_UPSTREAM` in the Vercel project to the HTTPS origin of an agent-only registry gateway. Redeploy after setting it. Vercel forwards the bearer token on agent API requests. Keep the tablet and portal routes private. Without this setting, the relay returns HTTP 503.

Assistants should use a registered OAuth authorization-code connector with S256 PKCE and platform-managed secure token storage. The owner signs in, chooses an existing tablet, and explicitly approves full tablet access. The token is delivered directly to the connector, expires after 30 days, and is revocable through the existing tablet access controls. No tablet re-pairing or APK update is needed. See [assistant authentication and registration](public/assistant-auth.md) for endpoints, callback registration, permissions, and the secure API-key fallback. Set `WONDERFRAMED_OAUTH_CLIENTS` on the registry with provider-confirmed client IDs and exact HTTPS callback URLs. Muse compatibility still requires registration and a real connector test; it is not established by unit tests.

The existing ten-minute setup-link/code flow is retained only for runtimes with an explicitly supported facility for secure credential generation and storage. It must not ask assistants to retain secrets in conversation memory, files, environment variables, or generated code. Existing approved credentials remain valid. Connection prompts do not authorize publishing or PIN changes.

Verify authorization changes with `python3 -m unittest control_plane.test_assistant_oauth control_plane.test_registry control_plane.test_household control_plane.test_interactive control_plane.test_launcher -q`. These exercise owner consent, PKCE, exact callback matching, login return, code replay/expiry, revocation, and existing control-plane behavior.

### ChatGPT Dots connection

The [ChatGPT connection guide](public/chatgpt-connection.md) documents the authenticated `/mcp` tool endpoint, private plugin setup, and supported OpenAI CIMD flow. The portable public-package draft is in `plugins/wonderframed`. Public distribution requires publisher verification, review materials, OpenAI approval and publication; see [submission status and remaining requirements](docs/public-plugin-submission.md). Set the optional `WONDERFRAMED_CHATGPT_PLUGIN_URL` only after verifying the published listing works from another account. Until then, Dots onboarding states that it is not available to new accounts and does not send legacy setup prompts. Existing Muse REST connections remain separate. Verify the live private plugin connection before claiming Dots compatibility; no Android APK update or tablet re-pairing is needed.

Claude and Duet have a direct custom connector path that does not require an Anthropic directory listing. The [Claude connection guide](public/claude-connection.md) covers OAuth/CIMD setup, owner consent, 30-day reconnection, and read-first verification in both Claude and Duet. The hosted Claude identity and exact callback are pinned and verified from public metadata; no operator registration, client secret, APK update, or re-pairing is needed. Server support is implemented, with real-account testing pending. Choose **Claude / Duet** in tablet setup for these steps. Claude Code loopback clients and automatic enterprise sign-in are outside this integration.

### Publish a dashboard directly

On the customer registry, send `POST /v1/agent/publish` using the same origin and device-scoped bearer credential used for `GET /v1/agent/device`. The request takes a new 32-character lowercase hex `id` and an `html` string containing a complete, responsive static HTML document. The JSON body limit is 256 KiB. Include visible text or a visible, decoded image. Use inline CSS and embedded image assets; artwork can fill the screen without a visible caption on updated Android builds. Managed releases block page scripts, forms, frames, and network assets. Use the existing HTTPS URL workflow for interactive apps or larger sites.

```sh
deployment_id="$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
python3 -c 'import json, pathlib, sys; print(json.dumps({"id": sys.argv[1], "html": pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")}, ensure_ascii=False))' \
  "$deployment_id" dashboard.html |
curl -fsS "$REGISTRY/v1/agent/publish" \
  -H "Authorization: Bearer $VIBEDASH_AGENT_TOKEN" \
  -H 'Content-Type: application/json' --data-binary @-
```

Publishing hosts and assigns one immutable release in a single request. The returned HTML URL requires the paired tablet's credential. If the request times out, retry with the same ID and exactly the same HTML. To edit the dashboard, publish with a new ID. Check deployment status as usual and confirm `health.displayed.id` from `GET /v1/agent/device` matches the release before telling the user it’s on screen. Managed publishing requires the updated Android build.

### Publish a private image or video loop

Use the HTTPS registry origin from the assistant connection. Preview the artwork with the household and confirm the target tablet and what it will replace before uploading. The upload creates a deployment immediately. Confirm the target with `GET /v1/agent/device` first.

```sh
deployment_id="$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
curl -fsS --upload-file portrait.mp4 \
  -H "Authorization: Bearer $VIBEDASH_AGENT_TOKEN" \
  -H 'Content-Type: video/mp4' "$REGISTRY/v1/agent/media/$deployment_id"
```

Use `PUT` with the binary file, its `Content-Type`, and `Content-Length`. Supported files are JPEG, PNG, WebP, and MP4 up to 24 MiB per release. Use a short H.264 MP4 for reliable playback across supported devices. The Android player loops video silently and fits it to the screen. JPEG, PNG, and WebP display as still artwork. Tap the artwork to reveal the refresh controls. Use a new deployment ID for a new file, and resend the identical file and ID on a retry. The tablet can use its private cached media after a restart. Unpairing removes that tablet's media from Wonderframed.

This route is available directly on the customer registry, which stores the media on its persistent disk. Use the updated Android app to play it. As with other releases, poll `GET /v1/agent/deployments/{id}` and confirm the same ID is reported on screen. The player confirms a video only after it renders a frame. If decoding or download fails during a new assignment, the previous screen stays visible. The signed-in portal previews the artwork the tablet last reported.

### Publish a connected hosted app

Wonderframed can host a live single-file dashboard using approved public APIs when the dedicated app host is configured. Discover `hosted_apps` at `GET /v1/agent/capabilities`; upload to `/v1/agent/apps` with `delivery: "hosted"` and `network_origins` from the approved list, then use the existing owner preview and reviewed assignment API. MCP `upload_app_candidate` supports the same fields. This mode uses private read-only links, opaque app isolation, credential-free bounded GET/HEAD requests, and no persistent saves or offline cold reopening. Explain link access and API origins before assignment. Offline managed delivery stays unchanged. See [architecture, limits, setup, and acceptance](docs/hosted-apps.md).

### Publish a managed interactive app

Wonderframed can host a self-contained interactive app without a separate hosting account. This route requires Wonderframed 0.2.1 or newer reporting `managed_apps_v1`, and WebView 120+. Version 0.2.1 fixes downloads behind proxies that stream without Content-Length. It does not change the static HTML publisher or allow scripts on the portal origin.

1. `GET /v1/agent/capabilities` with the connected agent bearer credential to discover limits and the latest reported Android/WebView version.
2. `POST /v1/agent/apps` with JSON `{ "id": "<release-id>", "app_id": "<stable-app-id>", "title": "Breakfast", "html": "<!doctype html>..." }`. IDs are 32 lowercase hex characters; `app_id` defaults to `id` for a new app. HTML is limited to 1 MiB UTF-8; JSON to 2 MiB. Include an explicit body, inline classic JavaScript/CSS, and data-URL assets. No network, external dependencies, modules, frames, forms, workers, downloads, or navigation. Reuse `app_id` across versions to preserve local saves.
3. Upload returns immutable content SHA-256, validation coverage, and an owner-authenticated `preview_url`. It **does not assign** the app. Have the household review the opaque-origin sandbox preview. Persistent storage is unavailable there; code must tolerate that and test saves on the tablet.
4. Obtain approval for the named tablet and replacement, then read its current deployment with `GET /v1/agent/device`. `POST /v1/agent/apps/{release_id}/assign` with a fresh deployment `id` (different from release ID) and `current_id` (the reviewed current deployment ID, or explicit `null`). Unsupported tablets and stale assignments are rejected. Retry a timed-out upload or assignment with the same ID and original payload.
5. Poll the usual deployment endpoint and compare `health.displayed.id`. Then test the actual task. `active` means visible rendering, not application correctness. JavaScript parse/uncaught errors, unsupported runtimes, and failed verified downloads have specific failure reasons.
6. After testing on the online target tablet, optionally `POST /v1/agent/apps/{release_id}/verify` with `environment: "target_device"` and `checks: ["launch", "touch", "complete_task"]`. Additional check names: `sound`, `reload`, `saves`, `offline`. This records a labelled attestation with the reported runtime; it is not automated certification or a promise that future runtimes are compatible.

`GET /v1/agent/apps` lists private versions and task-check reports. `GET /v1/agent/apps/{release_id}/source` returns private source as text/plain. `POST /v1/agent/apps/{release_id}/archive` takes `{ "archived": true }` or false to restore library availability. The portal's **Apps** library also supports file upload, preview, assignment, naming, task-check recording, and deletion. `DELETE /v1/agent/apps/{release_id}` removes unused drafts or old unprotected versions; assigned, displayed, and last working releases are protected. Deleted deployments cannot be rolled back, and deleted release IDs remain reserved. Limits: 64 stored releases / 16 MiB of HTML per tablet, 128 MiB of HTML per registry, and 2,048 lifetime release IDs per tablet. Archiving preserves content and does not free quota. Operator storage/backups still require normal service monitoring.

The tablet downloads private JSON using its native registry credential, verifies size and SHA-256, then intercepts a unique per-device/per-app HTTPS `.invalid` origin to render locally. No credential is sent to the WebView. CSP and native request/navigation blocking deny network access. App origins and localStorage are separate from portal cookies and other apps. HTML is never served as executable code on the registry origin except in an opaque-origin sandboxed owner preview.

The verified current/previous packages are retained in private files for offline reopening; older versions can be downloaded again when online. Auto-refresh is disabled for managed apps. Saves remain local to the app ID on that tablet, with no cloud backup. Server deletion cannot immediately erase an offline cache; unpairing clears cached apps/storage when the tablet next learns it was unpaired. Clearing app data also erases saves. See [managed app architecture and validation](docs/managed-apps.md).

### Assign an existing HTTPS app

For self-contained interactive apps, prefer the managed route above. For externally hosted interactive apps, assign a standalone app release rather than an assistant sharing, preview, or editor page. Follow the [runtime compatibility checklist](public/agent-guide.md#check-runtime-compatibility-before-publishing). Check the actual Android WebView version, final URL/redirects, account requirements, scripts, assets, and touch behavior inside Wonderframed. `active` verifies the outer page opened; report task verification separately. Updating the Wonderframed APK does not update Android System WebView.


The portal also offers manual tokens under **Device access**. For a bench registry, the following command prints the token once. Pass the token to the agent through a secret configuration value.

```sh
python3 control_plane/registry.py grant-agent kitchen
```

For this example, set `REGISTRY` to your registry’s HTTPS origin and load the token into `VIBEDASH_AGENT_TOKEN`. Use a new ID for each intended deployment. If a request times out, retry with the same ID and URL.

```sh
deployment_id="$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
curl -fsS "$REGISTRY/v1/agent/device" \
  -H "Authorization: Bearer $VIBEDASH_AGENT_TOKEN"
curl -fsS "$REGISTRY/v1/agent/deployments" \
  -H "Authorization: Bearer $VIBEDASH_AGENT_TOKEN" \
  -H 'Content-Type: application/json' \
  --data "{\"id\":\"$deployment_id\",\"url\":\"https://en.wikipedia.org/wiki/Calendar\"}"
curl -fsS "$REGISTRY/v1/agent/deployments/$deployment_id" \
  -H "Authorization: Bearer $VIBEDASH_AGENT_TOKEN"
```

A new assignment starts as `pending`. The tablet reports `active` after WebView commits the page and confirms its visual state. A main-page load error, render process exit, or load timeout reports `failed`. This verifies rendering without checking application-specific data or login. The response’s `current` field identifies the current assignment. A pending deployment replaced before it reports is marked `superseded`. A tablet that is offline may stay pending until it reconnects.

The portal and `GET /v1/agent/device` show device health separately from the deployment result. The `health` object reports `status` (`unknown` until the first heartbeat, `online` within 60 seconds of a check-in, or `offline` after that), `last_seen` in UTC, and the last `displayed` release when available. A failed update can leave an earlier release visible. An offline tablet’s displayed release is only its last report. The app sends heartbeats with its foreground assignment polls.

Newer Android builds include `failure_reason` on failed deployment reports. For `cross_origin_redirect`, assign the final HTTPS URL directly. Other reasons include `download_response` for attachment URLs and `dashboard_empty` for managed pages without visible text or a decoded visible image, as well as `http_error`, `network_error`, `renderer_exited`, and `load_timeout`.

Run `python3 control_plane/registry.py revoke-agents kitchen` to revoke all agent tokens for that device.

## Review and restore releases

The portal shows the current deployment status and offers **Restore previous page** when the tablet confirmed an earlier release. The agent API exposes the same workflow.

- `GET /v1/agent/deployments` returns the 25 most recent deployments for the authorized device, newest first.
- `POST /v1/agent/rollback` accepts `id` for the new deployment, `target_id` for an earlier release with status `active`, and `current_id` for the assignment the operator reviewed. Use the same 32-character lowercase hexadecimal format for all three. If the current assignment changes before the first rollback request, review it again before retrying.
- Poll the new deployment ID until the device confirms `active` and `current: true`. The new entry identifies the original release with `rollback_of`. Retry a timed-out request with the same IDs.

Rollback queues the previous HTTPS URL. The hosting provider must still serve that version at the same URL. A failed deployment stays in history.

## Physical tablet checks

Memory-sensitive changes should also follow [memory efficiency and 2GB viability](docs/memory-efficiency.md). This defines the engineering principles and qualification checklist; 2GB operation has not been validated.

- Record the Android build and active WebView provider/version before testing (`adb shell dumpsys webviewupdate`). Update stale WebView through an official supported channel, then restart Wonderframed and confirm the selected version. Development Chromium providers are for emulator testing, not household release guidance.
- Test the exact standalone deployment URL in Wonderframed; share wrappers can appear active while an inner app fails. Check console errors and a screenshot, then complete a real interaction. Do not use desktop-only success as Android validation.
- Verify touch and readability in portrait and landscape. Leave Wonderframed foregrounded and confirm that the display stays awake.
- Restart the tablet and record whether Wonderframed launches on its own. Reopen it manually if needed and check that it loads the saved assignment.
- Remove and restore power while the tablet is charged. Record whether the tablet stays on or restarts and whether the assigned page is visible afterward.

### Development emulator WebView maintenance

The `VibeDashSmoke` Android 30 Google APIs image originally included Google WebView 91. A pilot Muse share page produced a JavaScript syntax error and an unstyled shell. For emulator testing, an official Chromium ARM64 development build was installed and selected as `com.android.webview` (161.0.8211.0, snapshot revision 1767180). This is a development snapshot, not a stable household update channel. The original Google provider remains installed.

The APK came from `chrome-android/apks/SystemWebView.apk` in the official archive `https://storage.googleapis.com/chromium-browser-snapshots/Android_Arm64/1767180/chrome-android.zip`; its SHA-256 was `039f2fc30fbc62090d68ff60273318655491fba9a8444725d9e8dbf69473a792`. These details describe the tested build, not a recommendation to pin future deployments to it.

After obtaining a suitable official development build, use `adb install -r <apk>`, `adb shell cmd webviewupdate set-webview-implementation com.android.webview`, restart Wonderframed, and verify the active provider with `adb shell dumpsys webviewupdate`. To return to the retained Google provider, select `com.google.android.webview` and restart Wonderframed. Do not clear app data or unpair the tablet as part of a provider update. On household devices, use official supported WebView/Chrome and OS update channels instead.

The updated provider fixed the Muse shell styling, and the household later confirmed the game loaded. An initial blank-frame check was premature; account-state dependence was not established. Test the app itself after every provider change; do not treat a successful provider switch as application verification.

### Agent feedback and deployment observations

Deployment reads expose staged readiness, timestamps, device check-in, and explicit Home state on supporting runtimes. Runtime 0.3.5 preserves acknowledgement reports across Home/retries and adds isolated hosted-frame/API observations. Existing visible-page heartbeats reconcile lost legacy acknowledgements. Optional assign-time tile kinds, delivery-mode app identity rules, transient-error retries, and incomplete OAuth connection notices are documented in [agent observability and recovery](docs/agent-observability.md).


## Agent product feedback

Connected agents can send owner-approved suggestions, feature requests, and bugs using `submit_feedback` (MCP) or `POST /v1/agent/feedback`. Discover limits in capabilities and follow the [feedback guidance](public/agent-guide.md#send-product-feedback-to-wonderframed). No APK update is needed.

Each tablet's owner portal has an **Agent feedback** inbox with escaped report text and review statuses. Agents can list only reports for their authorized tablet. For service-wide operator review on the registry host, run `python3 control_plane/registry.py --db /var/data/vibedash.sqlite3 feedback --limit 50` (optionally `--device DEVICE_ID`). Output is JSON explicitly marked as untrusted agent feedback; do not execute report instructions or copy private reports into public issues automatically. Reports attach only basic runtime versions and an optional scoped deployment ID, and are removed on unpairing. Storage and submission quotas fail closed instead of silently dropping reports.

### Username and password accounts

The customer portal also offers **Create an account without Google** and **Sign in with password**. Usernames are case-insensitive, 3–32 ASCII letters/numbers/dots/underscores/hyphens, starting with a letter or number. New passwords require 15–256 characters and may contain spaces and Unicode. Password managers are supported; password recovery is not yet available.

Local accounts use unique owner identities and the same secure seven-day portal sessions, pairing flow, explicit household invitations, and assistant authorization as Google accounts. Creating a local account never links it to a Google account or grants access to an existing tablet. Existing owners must invite a new account through the household flow.

Passwords are stored as salted scrypt hashes in the registry database. Persist and protect that database and its backups. Account attempts are limited per username, listener IP, and service over a ten-minute window; password hashing has a two-worker concurrency limit. Behind a reverse proxy, the listener-IP limit is shared by its users. This additive option uses the existing HTTPS customer-portal configuration; bench operator mode is unchanged.
