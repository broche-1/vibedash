# Wonderframed public ChatGPT plugin submission

## Current status — December 10, 2026

The registry MCP/OAuth implementation is deployed and a private ChatGPT plugin has completed owner approval for Tab A8. That proves the authorization path, not public distribution or a full Dot task. The private plugin is not the install link for other households.

The individual publisher identity Brendan Roche is verified. Public plugin draft `plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6` (version 0.2.0) is uploaded in the Personal organization / Default project: https://platform.openai.com/plugins/manage/plugin_asdk_app_6b1b504ac2588191999bc2a136a74fc6 . It is not submitted, approved, or published. Automated findings require privacy and terms URLs, review information, and MCP setup/domain verification.

Production commit `3176f56` deployed successfully to Render; the support page is live on Vercel. OpenAI Platform confirms the registry domain is verified. The submission OAuth client document is `https://chatgpt.com/oauth/X0pcu6ciU7Zc/client.json`, with exact callback `https://chatgpt.com/connector/oauth/X0pcu6ciU7Zc`. Its public metadata was verified directly. The follow-up implementation pins this pair separately from the private pilot and maintains resource binding; it does not allow arbitrary client-document URLs.

`plugins/wonderframed` is the public-package draft. It contains the real MCP/authentication configuration, product icon, listing text, and exactly five positive / three negative review cases. The review cases are a plan; they have not been executed with a dedicated reviewer account. Do not attest that they have.

## Finish the submission

1. The owner chooses and verifies the individual or business developer identity in OpenAI Platform. The owner chose individual publication as Brendan Roche. Use that verified public name as `extensions.com.openai.interface.developerName`; do not substitute an unverified product name.
2. Supply real, approved public support, privacy-policy, and terms-of-service URLs in the listing. A support page uses the owner-approved contact roche.brendan.94@gmail.com. Privacy and terms drafts are in docs/legal-drafts; they are intentionally outside public hosting and must be reviewed before publication. Hosting/log/backup retention remains to be confirmed. Do not invent policy promises or use placeholder URLs as completed submission metadata.
3. Prepare a dedicated reviewer account with synthetic data and an accessible sample tablet. Keep credentials outside source, chat, and the ZIP; enter them only in the secure Review details form. Do not offer the household's Google accounts or real tablet content to reviewers. The reviewer needs a working sign-in that does not depend on the owner approving MFA, emailed codes, or private-network access.
4. Execute every packaged review case with that account, record results, and provide a reviewer-accessible video walkthrough in `review.demo_recording_url`.
5. Run `python3 scripts/prepare-public-plugin.py --zip /private/tmp/wonderframed-public-draft.zip`. This reports missing fields and exits nonzero while package requirements remain. Producing a draft ZIP does not mean the package is ready for review.
6. Upload through `https://platform.openai.com/plugins`, complete registry-domain verification, connect and scan the MCP server, and resolve blocking findings.
7. Review the actual policy attestations with the owner before submission. Submit for OpenAI review, address feedback, and publish the approved version. A private plugin install or workspace publication does not complete this step.
8. Verify the resulting listing can be installed from an unrelated ChatGPT account. Then set `WONDERFRAMED_CHATGPT_PLUGIN_URL` on the registry to that exact public `https://chatgpt.com/plugins/...` listing URL and deploy. URL syntax validation does not prove publication; the operator must confirm public availability first.

The uploadable draft excludes secrets. Publisher verification, legal URLs, review-account credentials, domain verification, test execution, video, attestations, approval, and actual publication are separate requirements the local package checker cannot certify.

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
