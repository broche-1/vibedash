# P1: starter screen before assistant connection

## Scope

The owner chose a first gallery requiring **no additional accounts or system links**. P1 therefore ships four managed, offline-capable starters: Dinosaur Breakfast (adapted from the existing playable example), Counting Garden, Calm Art, and Today Board. These are complete starting experiences, not fictitious household data or empty integration placeholders. Calendar, weather, transit, ski and photo-account integrations are not part of this gallery. After assistant connection, personalization may use systems to which the assistant already has authorized access; it must not introduce account-linking chores into setup.

## Flow

Successful phone pairing now redirects to `/portal/setup` (so refreshing does not resubmit a consumed pairing code), with room/name already established. The owner picks a starter, exercises its real sandboxed preview, then presses **Show on [tablet]**. Candidate upload does not assign. Show reuses the existing managed-app assignment validation, stale-current guard, launcher/PIN behavior and resource quotas.

The progress page waits for a fresh online heartbeat whose displayed deployment matches that starter. Queued, received and active acknowledgements alone never declare setup complete. The page then offers **Want your assistant to build the next one?** If an assistant is already connected, it offers refinement instead. Direct account-home entry retains a Choose a starter action for empty tablets, and the existing agent path remains available as an explicit alternative.

Remote opening uses `remote_switch_v1`. An expired undelivered first-screen command can be retried on reconnection during a 15-minute setup window, only while its deployment remains current. A later owner switch command cancels automatic retry. Receipt is not repeatedly resent, protected tiles still require the native tablet PIN, and older runtimes receive an explicit instruction to open the tile on Home. No APK change is required for a supported runtime.

## Architecture and compatibility

`starter_setup.py` builds candidates from the fixed catalog and inline template files, renders the owner flow and tracks progress. New `starter_candidates` and `starter_assignments` tables are additive. Existing pairing, credential, device, release and launcher schemas and agent write contracts retain their layouts and behavior. Unpairing removes the new rows for that device too.

Each device/starter retains an `app_id`; candidate releases are immutable, and changed or archived source gets a new release ID. Referring to a starter never executes arbitrary registry code: templates are static, owner-reviewed managed HTML with the same isolated preview/runtime policies as ordinary apps. Device reads expose selected starter identity so an agent can inspect the app source, reuse its ID and preserve saves when refining it. Capabilities version 2 advertises `starter_screens`; the agent guide describes the same flow.

Saves are small bounded localStorage records, with graceful failure in opaque previews. Art is one inline SVG with fixed geometry; games have fixed small rounds; the Today Board bounds its text and checklist. Only the chosen preview loads, and the existing runtime retains only the active experience plus its last-good transition fallback. Clock timers stop while hidden. No external scripts, images, feeds, account tokens or network APIs are needed. This is not physical 2GB qualification or an unrestricted dashboard resource guarantee.

Setup success does not attest every task in an app. The phone’s status reports display evidence; task checks remain separate. The gallery’s preview and Show introduce a separate explicit screen approval after pairing. The original one-total-approval target has therefore **not** been demonstrated; pairing approvals and starter approvals should be assessed together in a real walkthrough.

## Measurements

The existing private report retains scan/link-open → first displayed heartbeat median and p90. It now includes starter approval distribution (idempotent retries deduplicated) and the count of first displays attributable to a starter, joined by device and deployment ID. It does not fabricate a production latency, continuous day-seven display, agent completion rate or an under-two-minute result from test data. Local first-display and day-seven timestamps retain their existing meaning.

## Validation and remaining checks

- Backend: full regression suite plus starter-specific ownership, CSRF, preview/assignment, stale/retry, readiness, quota/identity and launcher/PIN tests. All 132 tests passed locally.
- Browser: CI exercises all four real managed previews; all four actual managed previews also rendered in the local browser. Dinosaur Breakfast and all five Counting Garden rounds completed. Art palette and Today Board focus/checklist handlers worked. The 390px portal had no horizontal overflow; unavailable preview storage was handled with a clear message.
- Android: a temporary separate test package and the opt-in instrumentation fixture compiled. The Lenovo was not connected; the owner explicitly chose to finish software checks and test the tablet later. No P1 test package was installed, and the household app/pairing/content was not changed.
- Deferred owner test: fresh QR → gallery → preview → Show → matching screen on the Lenovo → optional assistant connection; native touch, saved-state reopening and offline reopening; actual scan-to-wall time and total approval count. Instructions are in `tests/starter-setup/README.md`.
