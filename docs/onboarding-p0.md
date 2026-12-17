# Onboarding P0: QR pairing and health narration

Status: implemented locally; not released or physically qualified. P1–P3 have not started. This report separates P0 checks from the full brief’s acceptance tests, which depend on later phases.

## Current architecture and changes

- `DeviceRegistry.readState` asks `/v1/device/pairing` when there is no assignment. `MainActivity.showPairing` renders the QR. The registry already provided ten-minute, single-use eight-character codes. New clients prefer an additional 256-bit QR credential; old clients retain the same response fields and code flow.
- Phone pairing uses the existing `/portal`, Google/password sign-in, CSRF-protected `/portal/claim`, `devices`, and `device_owners`. QR credentials survive either sign-in path without uppercasing. The phone offers room buttons, custom naming, automatic timezone capture and optional approximate location. No credential or naming is typed on the tablet.
- New tables `pairing_qr`, `onboarding_scans`, `onboarding_approvals`, `onboarding_attempts`, and `device_setup` keep pairing hashes, device context and private measurements. No existing table layout changes. Existing households are not backfilled, unpaired or granted new access.
- The first supported runtime check-in enables an empty native Home for a newly claimed tablet, once. Older runtimes keep the existing paired waiting screen. Home explains the phone/assistant next step. There is no template or false “setup complete” claim in P0.
- `record_heartbeat`, `progress.observation`, `progress.describe`, and deployment reads already distinguished assignment intent from observations. Additive `status_message` fields now explain offline delivery, current versus previously displayed content, loading/verification and failures. Existing status enums remain for API compatibility. Portal notices and diagnostics consume these messages. Switch requests also explain receipt and expiry.
- OAuth already uses owner consent, authorization code/PKCE, device-bound credentials and revocation. The callback CSP allowlist fix exists in the current checkout. OAuth refresh remains P2 work; no automatic-renewal claim was added.
- Capability discovery already includes `capabilities_version: 1` and rename guidance. The proposed changelog/delta and exhaustive guide-contract checks remain P2 work.

## Conflicts and constraints in the brief

The existing household model is shared device ownership, not a separate household profile. Context is stored on the existing device; this avoids inventing a parallel household model. An invitation remains the only route for another household member.

Timezone is available without a phone permission prompt. Location is not: it is optional, explicitly requested, rounded to 0.1 degrees in the browser and again on the server, and removable before pairing. Pairing never depends on location permission. Location and timezone remain private server data, ready for later templates.

The one pairing approval is the **Pair tablet** submission. Google sign-in, account creation and optional browser location prompts can require their own interactions. The complete “at most one approval” metric cannot honestly be certified across identity providers yet. No access is silently granted to an assistant.

The full scan-to-template test requires P1, while the brief requires P0 before P1. P0 therefore verifies named pairing, Home, narration and measurement plumbing; it does not claim the template acceptance test has passed.

## Pairing security review

The QR contains a URL fragment, never a query credential. Its 43-character credential is HMAC-SHA256 using the random tablet credential and the current fallback code plus expiry. It stays stable during that pairing lifetime. Only its SHA-256 hash is stored. The expiry binding prevents an old QR becoming valid if a fallback code repeats in a later lifetime.

QR and fallback resolve to the same pairing row. Expiry is checked on scan and claim. `BEGIN IMMEDIATE` serializes claims; consuming either invalidates both. A scan records timing but grants no access. Only a signed-in owner’s CSRF-protected claim creates ownership. Sign-in destinations remain restricted to the existing portal/OAuth/invitation routes.

Scan and portal claim requests have persisted limits of 60 per peer address per ten minutes and 1,000 globally per action; expired attempts are pruned. Peer addresses are hashed and forwarded headers are not trusted. Shared reverse-proxy addresses can consequently share a limit. The existing queue is capped at 100 outstanding tablets. The shorter fallback retains its existing 32-bit entropy and is not an agent credential.

A stolen photo of a **currently valid, unused** QR can let another signed-in person claim that unpaired tablet. Possession is the setup authority; this risk is not eliminated by hashing. The photo cannot authorize existing paired tablets or assistants, and stops working after expiry or consumption. Pairing tokens, location and household content are not included in telemetry logs. Removing a tablet removes its new setup/context row too.

## Private measurements

Run against the registry database on the operator host:

```sh
python3 -m control_plane.onboarding --db /path/to/vibedash.sqlite3
```

The command opens SQLite read-only and prints aggregate JSON, not names, location, tokens or dashboard content. It reports median and p90 phone-link-open to first display heartbeat, short-code share, pairing approval submissions per paired setup, and observations of the first release displayed during day seven. The first display timestamp is immutable.

These are observations, not fabricated outcomes: phone link opening approximates scan time; server submissions do not measure every physical tap; legacy QR links carrying short codes are counted with fallback use; a day-seven heartbeat does not prove continuous display. Metrics exclude removed tablets. Template selection, template-versus-blank and persistent agent funnel instrumentation remain later-phase work. No production median/p90 or two-minute claim exists yet.

## Verification

- Backend regression suite and new QR/context/narration tests: **116 passed** (full suite); narration refinements were then checked with the affected subset.
- Relay regression tests: 2 passed.
- JavaScript syntax and whitespace checks: passed.
- Browser with synthetic data: QR link → Living room → Pair tablet succeeded with no typed code. Expired/consumed QR showed a recovery sentence. Room/custom controls worked. At 390 × 844, document width and content width were both 390px. No console errors were observed. Real sign-in redirects are covered by wire-level tests; real Google sign-in and geolocation permission were not exercised in the browser.
- QR-versus-fallback concurrency, expiry, replay, persisted throttling, context validation, existing account isolation, old pairing behavior and first-display measurement are covered by backend tests.
- Android build/unit/lint: **passed on December 17**. Restored JDK 17, Gradle 8.11.1 (official checksum verified), Android API 36/build-tools 35.0.0 and ADB into `/tmp/wonderframed-onboarding-toolchain`. `:app:testDebugUnitTest :app:assembleDebug :app:lintDebug` succeeded with the production registry origin configured. All 12 unit tests passed; lint reported 23 warnings, 1 hint and no errors. The debug APK was not installed on the household tablet. Release candidate 0.3.7 (version code 11) subsequently passed all 12 release unit tests, `assembleRelease`, and vital release lint. Its signer was verified against the Lenovo’s installed APK before an in-place USB installation succeeded. The Android package retains its original December 11 first-install timestamp. The candidate is local and not a published GitHub release.
- Fresh physical tablet plus phone: **not run**. The owner selected the Lenovo and a different Gmail account for the fresh-account walkthrough. The Lenovo TB310FU was subsequently connected over USB: Android 13, WebView 159.0.8154.58, originally Wonderframed 0.3.5. The matching-signed 0.3.7 candidate installed successfully and its physical pairing screen rendered. Actual phone QR decoding, room selection, Home arrival and scan-to-wall timing still require the backend rollout and the owner’s phone. Existing household tablets must retain their pairings and content.
- Physical Wi-Fi interruption mid-publish: **not run**. Backend offline-heartbeat simulation passes; this is not a radio interruption test.

## Full brief acceptance status

| Test | Status |
| --- | --- |
| 1. Fresh QR → chosen template under two minutes, ≤1 approval | NOT VERIFIED; P0 pairing components tested, templates and physical timing remain |
| 2. Agent prompt → one consent and version/changelog | NOT IMPLEMENTED; P2 |
| 3. Offline narration on Wi-Fi interruption | BACKEND SIMULATION PASSES; physical interruption not run |
| 4. Browser setup migrates to hardware | NOT IMPLEMENTED; P3 |
| 5. Access continues through day 31 | NOT IMPLEMENTED; P2 |
| 6. Undocumented capability fails CI | NOT IMPLEMENTED; P2 |

Release gate: roll out the backend changes, then run the fresh-device/phone P0 walkthrough on the updated Lenovo. P0 has not shipped; later phases remain pending the requested phase gate.
