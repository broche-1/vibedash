# Wonderframed public ChatGPT plugin submission

## Current status — December 11, 2026

Publisher Brendan Roche is verified. Public plugin draft `plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6`, version 0.2.1, is uploaded in the Personal organization / Default project: https://platform.openai.com/plugins/manage/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6 . It is not submitted, approved, or published.

- Owner-approved support, privacy and terms pages are live on Vercel, and the uploaded metadata has no findings.
- The registry domain is verified. The dedicated synthetic reviewer account is enabled; its credentials and sign-in instructions were saved only in Platform's secure review form, with the owner's explicit approval.
- Platform's OAuth scanner authorized only the synthetic reviewer tablet, discovered all 11 MCP tools, and completed with no findings.
- Production includes the browser reviewer-login fix (PR 11, `4777697`) and the exact-client Platform redirect-chain fix (PR 13, `1805054`). Existing Muse and private pilot client validation is preserved.
- Live service checks passed for reviewer login, S256 PKCE, refusal to authorize an unrelated household tablet, capability/library/source reads, preview upload without changing assignment, required assignment approval, and pending sample assignment without invented hardware confirmation.
- The browser counter was clicked from 0 to 3. This is browser interaction verification, not Android rendering/touch/save qualification.
- The package supplies five positive and three negative agent prompt cases. Natural-language agent behavior has not been executed against the public draft; do not attest otherwise.

The 90-second, silent, 1280×720 API walkthrough is at `public/review/wonderframed-review-walkthrough.mp4`, with an accessible wrapper and transcript under `/review/`. It was generated from a fresh live verification run and visually inspected. It explicitly identifies the synthetic data, absence of physical hardware, and API-only scope. It is not a ChatGPT conversation or screen recording. No password, access token, authorization code or household content appears in it.

## Finish the submission

1. Deploy the walkthrough assets, then confirm the HTTPS video and transcript are accessible without login. The video URL is recorded in the local manifest's `review.demo_recording_url` and can be saved directly in Platform's supporting-content form for uploaded version 0.2.1.
2. Confirm the secure reviewer credentials remain present and the MCP scan remains configured, with no blocking findings. Review the current test-case expectations and disclose the fixture/verification limitations above.
3. Inspect the actual submission attestations and obtain owner approval before accepting legal commitments or submitting them. Do not claim natural-language test cases or physical tablet checks that have not been run.
4. Submit for OpenAI review only when requirements are satisfied; address feedback, then publish after approval.
5. Verify installation from an unrelated ChatGPT account. Only then set `WONDERFRAMED_CHATGPT_PLUGIN_URL` to the published listing and deploy the customer handoff. Keep the public link unset while this remains a draft.

The local package checker reports no missing package fields once the walkthrough URL is set. It does not certify external review requirements, attestations, approval, publication, or installation by another household.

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
