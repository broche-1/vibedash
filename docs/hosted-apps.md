# Connected hosted apps

Wonderframed can publish a single-file live dashboard without asking the household to create a hosting account or edit a repository. This is an additional delivery mode. Existing offline managed apps retain their private downloads, per-app local saves, and offline reopening.

## First version

- Inline HTML, classic JavaScript, CSS, and embedded assets, within the existing 1 MiB HTML and release/storage quotas.
- A dedicated HTTPS app-host service, separate from the credential-bearing registry and portal.
- Each app executes in a sandboxed iframe with a unique opaque origin. It cannot read parent pages, portal cookies, another app, localStorage, or IndexedDB. The trusted outer wrapper runs only a fixed hash-authorized observation script; generated app code remains isolated in the child.
- Public HTTPS `fetch` requests only, using explicitly declared API origins approved by the operator. GET/HEAD only; credentials are omitted; redirects, custom headers, request bodies, WebSockets, XHR, beacons, frames, workers, forms, and external assets are blocked. Responses are buffered up to 1 MiB with at most four requests in flight. Use API pagination and select only needed fields.
- APIs must allow browser CORS requests from an opaque (`Origin: null`) origin. Hosting does not bypass CORS, provider quotas, licenses, or paid API requirements.
- No server-side API keys, arbitrary backend functions, cloud saves, persistent local saves, or offline cold reopening in this version. Use the offline mode for saved games and tools. Keep fetched data bounded, pause polling while hidden, avoid overlapping polls, and show last-updated, stale, and outage states. A ticking countdown alone is not evidence of fresh data.

Connected app URLs are private, unguessable, read-only links. Anyone with a link can open that app, including an unassigned candidate. They are not account-authenticated pages. Do not embed secrets or private household data. An owner must review the API origins, link-access model, and intended tablet replacement before assignment. Links contain no registry, tablet, or agent credentials. Treat them as sensitive: do not paste them in public issues, analytics, or documentation. The application suppresses capability paths in its own request logs; infrastructure access logs may still record request URLs and must have appropriate access and retention controls.

Deleting an unused release or unpairing the tablet invalidates its link on the next content request. Archiving only hides it from the library; it does not revoke a running or shared release. Revoking an assistant prevents further management but leaves existing apps available. Deletion preserves the existing assigned/displayed/last-good protections; create a replacement or unpair deliberately when retiring an active app. Already delivered data cannot be remotely erased from a browser.

## Agent workflow

1. Read `GET /v1/agent/capabilities`. Check `hosted_apps.available`, its `approved_public_api_origins`, and the tablet's WebView (120+). If unavailable, report the hosting configuration blocker; do not substitute a stale snapshot while calling it live.
2. Upload through `POST /v1/agent/apps` with the usual `id`, stable `app_id`, `title`, and `html`, plus:

   ```json
   {"delivery":"hosted","network_origins":["https://api-v3.mbta.com"]}
   ```

   Or use MCP `upload_app_candidate` with these same fields. Upload does not change the tablet. Origin permissions are immutable for a release. New versions may request a different subset of operator-approved origins and must be reviewed again. Use a new app ID when switching between offline and connected modes; saves cannot migrate automatically.
3. Open the authenticated `preview_url`; the preview embeds the isolated host and exercises real API calls. Explain link access and API origins to the owner. Keep source and access links private.
4. Obtain approval for the named tablet and replacement, then use the usual `/v1/agent/apps/{release_id}/assign` with fresh deployment `id` and reviewed `current_id`. Use MCP `assign_app` when connected through MCP. No new APK is required on a tablet already meeting the managed-app/runtime checks.
5. Compare the reported displayed deployment, then complete the actual task on the target Android WebView. Confirm changing API data, touch, stale/error handling, and reconnect behavior. `active` for this externally rendered wrapper proves the outer page loaded, not that the inner API-backed dashboard works. Record a target-device attestation only after that check; do not claim offline or saves checks for connected mode.

Updates retain the logical app ID so launcher title, order, visibility, and PIN protection survive. Current/previous versions and rollback keep the existing last-good-screen safeguards. Loading the wrapper adds a sandboxed child document, not another resident experience for each launcher tile. No 2GB device qualification is implied; follow [memory efficiency](memory-efficiency.md).

## Operator deployment

Deploy the same revision in two services:

1. **Dedicated app host:** use `vercel.hosted.json` as the Vercel project's local configuration. It builds only `api/hosted-app.py` and routes all requests to the gateway. Do not attach this project to the portal/registry hostname or deploy it using the public homepage's config. Configure `WONDERFRAMED_REGISTRY_ORIGIN` with the existing registry HTTPS origin and `WONDERFRAMED_APPS_ORIGIN` with this project's stable production HTTPS origin. There are no service credentials to copy to this host. Disable deployment protection only if it is currently enabled and the owner approves public access to capability-protected app URLs.
2. **Registry:** deploy the backend, then configure `WONDERFRAMED_APPS_ORIGIN` to that exact stable app-host origin. Optionally set `WONDERFRAMED_PUBLIC_API_ORIGINS` to a comma-separated list of 1–8 reviewed public HTTPS origins; the initial default is `https://api-v3.mbta.com`. Never approve the registry or app-host origin as a data API. The allowlist is operator-controlled and cannot be expanded by uploaded code or an agent request.
3. Verify the app host's `/health`, authenticated capability discovery, a synthetic candidate preview, and a real public API call before allowing assignment. The registry endpoint `/v1/hosted-content/{capability}` returns JSON, never executable HTML, and has no CORS allowance. The gateway fetches only that fixed path on the configured registry, follows no redirects, forwards no browser cookies or Authorization, and bounds its download envelope to 8 MiB before enforcing the 1 MiB HTML limit.
4. Existing release URLs retain their stored hosting origin; do not change production domains as a shortcut. A domain move needs a migration and renewed assignment review. If hosting is disabled or an approved API is removed, new content loads fail closed; currently loaded app code may remain active until it is closed/reloaded. This is not remote revocation of already delivered browser content.

The SQLite addition is a separate `hosted_releases` table; offline release records are unchanged. No assistant runs uploaded code on the registry, receives signing credentials, or needs a hosting-provider account per household. This is static application hosting, not a platform for running arbitrary agent server code.

## Validation

See [browser checks](../tests/hosted-apps/README.md). Backend tests include capability discovery, private-link access, invalid origins, idempotency, immutable permissions, disabled hosting, owner previews, review-before-assignment, per-device isolation, launcher/PIN continuity, rollback, deletion, and unpairing. Browser tests use actual gateway responses and verify live refresh, stale-data retention, opaque storage/cookies, parent isolation, credential omission, and blocked host/POST/header/redirect/beacon/prototype-tampering attempts. A separate opt-in live MBTA check verifies real CORS from the opaque origin. Physical tablet task checks remain required before claiming that a particular dashboard works on that tablet.

Runtime 0.3.5 adds isolated inner-render and successful public API response observations. These are transport/render evidence, not task attestation; see [deployment observations](agent-observability.md).
