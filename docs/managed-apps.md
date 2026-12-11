# Managed interactive apps v1

## Scope

A private single HTML document with inline classic JavaScript and embedded assets, supplied by a connected device-scoped agent or owner. Upload, package validation, owner preview, assignment, visible display, and reported task verification are separate events. Connected backend apps, multi-file archives, cloud saves, remote controllers, and a family launcher are outside v1.

Connected public-API dashboards now have a separate [hosted delivery mode](hosted-apps.md). The offline isolation and guarantees in this document remain unchanged.

## Isolation and delivery

The registry stores immutable HTML/digest/app identity in SQLite on the persistent service disk. Metadata labels and archive state can change; the original upload remains idempotent. App/release identifiers are scoped to a device. Server and per-tablet byte/count quotas bound uploads. Agent revocation and unpairing are checked before writes; native downloads require the paired device credential.

The executable app is not served as a normal page on the registry origin. `/v1/device/apps/{release_id}` returns private JSON. Native code rejects redirects, oversized/incomplete downloads, invalid IDs, and size/digest mismatches before storing a package in private app files. It never passes a registry bearer token or JavaScript bridge into app code.

Android intercepts one local document URL on `https://app-<device-and-app-hash>.invalid/index.html`. The unique registrable origin separates each app's localStorage from other apps and from the portal. The host is never resolved. Native request handling denies all other resources/navigation; WebView network loads, mixed content, file/content access, workers, frames, forms, eval, and privileged browser permissions are unavailable. A first-executed runtime bootstrap removes WebRTC/ORTC, WebTransport, and fresh-realm constructors before user code, since not every networking API is governed by fetch CSP. DNS prefetch is disabled by response header. No frames or workers may create another realm. Inline scripts/styles, embedded images/fonts/audio, and DOM/Web Audio/localStorage are supported. Audio requires a user gesture. CSP includes sandbox with scripts and same-origin on this unique local origin; it does not grant access to any credential-bearing origin.

Owner previews are authenticated pages containing a sandboxed iframe. The content response also enforces `sandbox allow-scripts` with no same-origin, plus restrictive CSP and Permissions-Policy. The resulting opaque origin cannot read portal DOM/cookies/storage or call the network. Storage may throw in preview; authors must catch it. Previews do not simulate every Android behavior.

Package parsing is an advisory compatibility/dependency check, not a code safety proof. Runtime CSP and native blocking are the enforcement boundary. No scanner can establish arbitrary game correctness. Testing must include hostile network/navigation/household-access attempts, not just a happy-path page load.

## Lifecycle and recovery

Candidates are uploaded without changing the tablet. Assignment requires the reviewed current deployment ID plus a new assignment ID, and a tablet runtime reporting managed-app support, Wonderframed 0.2.1+, and WebView 120+. Older Wonderframed builds cannot accidentally be assigned a managed app through the supported app flow. Existing external HTTPS, static snapshot, and media routes remain available.

The current page stays visible while a candidate downloads and renders. A successful candidate becomes active after a nonempty DOM/image/canvas/SVG and visual state check. Inline uncaught/syntax errors during loading reject the candidate; later uncaught errors are reported without claiming task success. This cannot detect all caught errors, infinite loops, visual defects, or application-specific failures. No user source, console messages, or personal data are uploaded in diagnostics; codes identify failure categories.

Private files retain the current/previous managed packages, verified again before offline reopening. Local saves use a stable app ID across versions. Saves are not automatically schema-migrated or backed up; authors must make their own app changes compatible. An offline frame keeps its cached app until it reconnects, so deletion/revocation is not immediate on an offline device. Unpairing clears releases and removes the cached packages/storage when received by the runtime.

Archive is reversible and changes library availability without stopping a running app. Permanent deletion frees server storage for unused drafts and old versions. Current assignment, last reported display, and last working fallback are protected. Historical deployments for a deleted package become `deleted` and lose rollback eligibility. A tombstone prevents reuse of a deleted release ID. Old cached bytes may remain until local cache pruning or unpairing; deletion does not imply immediate remote erasure.

## Status and task checks

`validated` describes structural checks; `pending` describes an assignment; `active` describes rendering; `health.displayed` is the tablet's last heartbeat. The portal lists these separately from task checks. `/verify` accepts a labelled assistant or household attestation only after the online tablet reports the release displayed. It records checks, time, and runtime, not automated certification. Do not treat an old attestation as evidence a new runtime or version was tested.

## Verification and rollout

Run `python3 -m unittest control_plane.test_registry control_plane.test_interactive -v`, JavaScript syntax checks, and `gradle :app:assembleDebug :app:lintDebug`. Backend tests cover private access, idempotency, no upload-time assignment, opaque preview CSP, CSRF, unsupported/stale assignments, quotas, rollback, task attestation, archive, deletion, and unpairing. Emulator validation additionally checks rendering, inline interaction/storage, network blocking, offline cold startup, version/save continuity, and rejected JavaScript releases. Physical tablet acceptance is still required for touch size, audio, GPU behavior, and performance.

Roll out the registry before allowing agents to use the new routes, install the updated Android build, and open it to report runtime capabilities. Verify discovery with the existing scoped agent connection. No new hosting or assistant account permissions are required. The public guide and copied portal/setup prompts must describe the same flow and limits.

## Production transfer regression

The first production deployment exposed a proxy behavior absent from the localhost fixture: Render returned valid JSON using chunked transfer without Content-Length. Wonderframed 0.2.0 rejected the missing length before reading the body, reporting `app_download` despite HTTP 200 and a matching package digest. Wonderframed 0.2.1 accepts an unknown transport length while enforcing a streaming byte cap, rejects empty/truncated/oversized declared-length responses, and still verifies the app package size and SHA-256 before display. The shared media downloader uses the same bounded copy routine.

Run `:app:testDebugUnitTest` for this regression, and include a real reverse-proxy or chunked/no-Content-Length response in download acceptance. Checking the source endpoint alone does not test the native device download path. Do not remove package integrity checks or infer that an author's game needs changes from this transport failure.
