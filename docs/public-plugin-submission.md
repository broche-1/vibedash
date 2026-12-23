# Wonderframed public ChatGPT plugin submission

## Current status — December 23, 2026

Wonderframed version **0.2.1 is approved, published and listed publicly**. [Open the published listing](https://chatgpt.com/plugins/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6). Publication and fresh-account installation were verified on December 23.

The tested flow covers a newly created ChatGPT Free account, OAuth authorization, status/capability/library/source reads, private managed-app preview upload, owner-approved assignment and remote opening. The owner completed a physical-tablet touch task and confirmed saves after Home/reopen. A second account connection was added while the original remained authorized. See the [verification report](connector-verification-2026-12-23.md) for evidence and limits.

The public listing is the portal handoff default. Operators may override `WONDERFRAMED_CHATGPT_PLUGIN_URL` with another valid public listing or explicitly set it empty to disable that handoff. Do not use the historical private developer plugin as a customer install link.

Google account selection is live following [PR #28](https://github.com/broche-1/vibedash/pull/28). Offline reopening, reboot recovery, expiry/reconnection and extended operation remain outside the completed test. Dots-specific usage was not separately exercised.

## Historical reviewer walkthrough

The silent API walkthrough under `public/review/` demonstrates the synthetic review fixture; it is not a physical tablet or ChatGPT conversation recording. The December 23 verification above supersedes the earlier API-only status without changing that video's scope. Review credentials stay in the secure review form and must never be included in public artifacts.

## Customer journey after publication

Pair tablet → choose ChatGPT Dots → open the published Wonderframed listing → install/connect in the ChatGPT account that owns the Dot → sign in to Wonderframed with the tablet owner's Google account → choose the tablet and approve → ask the Dot for a read-only tablet check → create/preview/approve a first screen.

Customers do not configure MCP servers, client IDs, callbacks, or raw tokens. The same published plugin serves different households; each OAuth grant remains scoped to the owner-selected tablet. Access currently expires after 30 days, so reconnecting is required.

The Dots portal handoff now uses the configured public listing. If no public listing is configured, it clearly says the connection is not available for new accounts yet. It does not expose the private pilot link or show a legacy six-digit-code prompt. Existing Muse, legacy, and private pilot connections remain intact.

## Verification

Run `python3 -m unittest discover -s control_plane -q` and `node --test api/agent-relay.test.mjs`. The Dots handoff tests cover unavailable distribution, published-listing configuration, absence of legacy credential/code prompts, and rejection of unrelated or query-bearing URLs.

Sources: [submission workflow and manifest reference](https://developers.openai.com/plugins/deploy/submission), [review requirements](https://developers.openai.com/plugins/deploy/app-review), [plugin guidelines](https://developers.openai.com/plugins/plugin-guidelines).

## Reviewer demo sign-in

The owner approved publishing the privacy/terms drafts and preparing a dedicated demo login. Published policy sources are `public/privacy.html` and `public/terms.html`; package version 0.2.1 links to them. Render's live Disk page confirms daily snapshots retained for seven days. Log and support-email retention is described without an unverified numeric promise.

`/review` is disabled unless `WONDERFRAMED_REVIEW_PASSWORD_HASH` is configured. Run `python3 scripts/prepare-reviewer-password.py` interactively with a unique 24+ character password, save it in your password manager, and enter the printed salted verifier in Render's environment settings. The script does not print/store the password. Enter the original password only in OpenAI Platform's secure reviewer-credentials form, using username `wonderframed-reviewer` and login URL `https://vibedash-registry.onrender.com/review`. Never put it in source, chat, the ZIP, or a video.

Enabling creates only the reserved synthetic tablet `Reviewer sample tablet (no hardware)`, device `9eeb2f279fa049f987ba9555ba6a6e8d`, and a sample counter release. An existing conflicting device or ownership fails startup rather than adopting it. Reviewer login uses salted scrypt, a login nonce, one-hour Secure/HttpOnly sessions, and a persistent global limit of ten credential attempts per ten minutes. Portal claim/join/account mutations are blocked for that session. Normal Google users and their device rows remain unchanged. OAuth and MCP keep the standard owner/tablet authorization checks.

This fixture is not a physical Android target. Its runtime is explicitly marked synthetic, it sends no heartbeat, and no process invents an active/displayed report. Test case 5 must expect pending assignment and explain that physical-device verification is unavailable in the fixture. A browser counter interaction verifies only browser behavior. Record all eight cases after connecting this account, then create a reviewer-accessible walkthrough.

Removing the environment verifier disables new demo logins; also revoke this tablet's assistant tokens and remove its portal sessions to terminate existing grants immediately. No real household should be invited into the demo.
