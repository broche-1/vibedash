# Deployment observations and connection recovery

## Assignment, receipt, rendering, and task verification

The legacy deployment `status` remains compatible: `pending`, `active`, `failed`, and historical states describe assignment/load acknowledgement. `active` is not proof that the tile is open now, its data is fresh, or a household task works. Compare the device heartbeat, current surface, and the separately recorded task attestation.

Deployment reads now include:

- `device.status`, `device.last_seen`, and `device.surface`. Surface mode is `home`, `experience`, `idle`, or `unknown`; its own `reported_at` and accepted `manifest_revision` make the observation's age explicit. Existing `health.displayed` remains a deployment or null for compatibility. A null value alone does not prove Home.
- `readiness.phase` and `readiness.stages`, with `observed_at` (device clock, when supplied) and `received_at` (registry clock). Device clocks can drift; use registry receipt and heartbeat time when deciding whether evidence is current. Historical deployments without observations report `unknown` rather than invented download/render timestamps.
- `readiness.awaiting_open`, `download_verified`, `inner_rendered`, and bounded `api_fetches` containing only approved origin and timestamps. These are observations, never an automated task certification.

| Phase | What it proves |
| --- | --- |
| `queued` | The registry accepted an assignment. |
| `received` | The tablet acknowledged the exact launcher manifest revision containing this tile. It does not prove a download. |
| `loading` | The owner opened the tile, or single-screen loading started. |
| `downloaded` | The resource is locally available after download or cache retrieval. |
| `verified` | A managed app's local package passed size and SHA-256 verification. This is not inferred for arbitrary hosted pages or media. |
| `outer_loaded` | A hosted page's outer document committed. |
| `inner_rendered` | The trusted hosted bootstrap observed a nonempty, laid-out inner document. |
| `active` | The runtime acknowledged rendering. |
| `displayed` | A subsequent heartbeat explicitly named this deployment on screen. |
| `failed` | The runtime reported a recognized load failure. |

Each stage now also includes `first_observed_at` (earliest retained event time), `first_received_at` (earliest retained server receipt), and `first_observation_complete`. The existing `observed_at` remains the latest event time; `received_at` remains the latest report receipt. Reopening a release advances latest observations without erasing its earliest retained event. Out-of-order reports can move the earliest event backward without regressing the latest event. Earliest event and receipt are independent minima and can belong to different reports.

Existing stage rows migrate with `first_observation_complete: false`: the retained latest observation seeds the earliest-known fields, but previously overwritten history cannot be recovered. Newly tracked stages use `true`; this means server tracking began with that stage's first stored report, not that the tablet delivered every event. These fields are not a per-attempt event log. Do not subtract first timestamps across phases to claim a single attempt's duration, or count time awaiting tile selection as download latency. No runtime update is required for these additive server response fields.

Launcher assignments intentionally add/update tiles rather than opening every experience. A tile at `received` with `awaiting_open: true` is waiting for the owner to open it; it is not stuck downloading. No background WebViews, players, or speculative downloads are created for every tile. This preserves the active-experience memory model and existing PIN gates. The launcher read includes each tile's readiness.

For older runtimes, a valid visible-deployment heartbeat reconciles a missing `active` report for pending/superseded deployments. It does not fabricate inner-frame or API evidence, erase a recorded failure, or turn an unknown surface into Home.

## Runtime 0.3.5 observations

The runtime reports `deployment_observations_v1` and `hosted_probe_v1` in capability discovery. Install the backend and isolated host changes before enabling this runtime. Older clients continue using their existing report shape; absent support flags mean the newer observations are unavailable, not failed.

The old single volatile acknowledgement slot could be overwritten by a second tile and was cleared on Home. A bounded outbox now persists up to 256 metadata records per device identity, coalesces repeated phase/origin observations, and sends batches of up to 32 immediately through the existing single polling executor. Failed network attempts keep their batch for retry. Acknowledging an in-flight batch cannot delete a newer queued observation. Home does not clear it; unpairing does. Removed/superseded targets are explicitly discarded by the server rather than blocking the entire queue. Reports contain no dashboard source, API paths/queries, responses, credentials, or household saves.

For built-in hosted apps, the trusted wrapper transfers a private MessagePort to the first-executed bootstrap in the opaque child. The bootstrap requires a trusted browser event from its real parent and captures the port before app code can observe it. The wrapper accepts observations only through that port, not arbitrary global `postMessage` events. Only a hash-authorized fixed wrapper script runs outside the sandbox; app code retains no same-origin privileges, parent access, native bridge, or registry credentials.

Android reads the trusted wrapper's bounded probe while the candidate/active WebView exists, cancels it when disposed, and waits for inner-render evidence before activating a connected candidate. Failure or timeout retains the existing working page. Subsequent successful HTTP responses are reported by approved origin and time only. A response must complete within the existing byte bound and have a successful HTTP status. This proves transport completion, not JSON validity, prediction accuracy, freshness guarantees, or completion of a household task. Keep stale/error labels in the app and verify a real task on the intended device.

No physical 2GB qualification or unrestricted web-app support is claimed. See [memory efficiency](memory-efficiency.md).

## Tile categories and delivery identity

`POST /v1/agent/apps/{release_id}/assign` and MCP `assign_app` accept optional `kind`: `game`, `dashboard`, `art`, or `other`. The value is used when creating the logical tile, including later launcher enabling. Without one, new managed and connected app tiles default to `dashboard`; the platform does not guess that every interactive app is a game. Updates preserve the household's existing title, order, visibility, protection, and category. Use launcher `edit` to deliberately change an existing category; launcher `add` already accepts `kind`. Assignment IDs remain immutable on retries.

Reuse `app_id` for updates **within the same delivery mode**. Switching between offline managed and connected hosted delivery requires a new `app_id`; the upload endpoint rejects a mode change under an existing app identity. Offline saves do not migrate automatically.

## Retry contract

Retry connection failures/timeouts and HTTP 408, 429, 502, 503, or 504. Honor a valid `Retry-After` header. Otherwise use bounded exponential backoff with jitter (about 1, 2, 4, then 8 seconds, capped at 30 seconds); after four failed attempts, surface the outage instead of polling indefinitely. Read-only GET requests can be repeated. Retry uploads and assignments only with the exact same ID and payload; after a 409, re-read current state and explain the conflict rather than silently changing IDs or replaying an approval against a different screen.

Do not retry invalid input, authentication, permission, missing-resource, or stale-assignment responses as if they were transient. In particular, 400/401/403/404/409 require their documented input/auth/state recovery. Do not unpair, clear saves, widen permissions, or republish a different app to work around a transient failure.

The registry supplies `Retry-After: 2` for its own 429/503 responses; the gateway does so for its transient 429/502/503/504 responses. A platform proxy can generate a 502 before our handler runs and may omit that header. A 502 alone does not establish a cold start. Check deployment and service logs before attributing a cause; no keep-warm job is introduced as a substitute for diagnosis.

## OAuth approval visibility

The registered callback's exact origin remains in the consent response's `form-action` policy. A browser regression submits the real consent fixture and follows its 303 to a separate callback origin; header-only and PKCE/single-use tests remain in place.

Approval is not connection completion. The owner portal now shows a pending exchange after approval and reconnect guidance if no exchange completed within the two-minute code lifetime. Successful exchange clears the notice. Attempts are owner/device scoped and bounded to the latest 20, store no raw code/token/verifier, and are removed on unpairing. The notice is visible when the owner returns to the portal; it is not an unsolicited popup on a third-party callback page. The assistant must confirm connection after exchange. Tablet pairing, existing valid assistant access, and saved content are unchanged.

## Acceptance

Run backend tests including `control_plane.test_progress`, Android outbox unit tests plus debug/release builds and lint, and the hosted browser tests (which include forged-message rejection and cross-origin OAuth callback navigation). Physical acceptance must cover rapidly opening a tile and returning Home before a polling cycle, temporary network loss and eventual outbox delivery, process recreation, protected tiles, hosted inner-frame/API signals, a failed replacement retaining the working page, and unchanged existing saves. Do not equate passing browser/unit tests with physical tablet acceptance.
