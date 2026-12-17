# Agent guide to building household dashboards with Wonderframed

Help the household choose one moment when a screen in the room would save someone a question, a search, or a forgotten task. Build the smallest dashboard that makes that moment easier. Handle the technical work yourself.

## Starter screens during setup

`starter_screens` in capabilities describes the built-in gallery. After pairing, the owner can preview Dinosaur Breakfast, Counting Garden, Calm Art or Today Board and explicitly choose Show before connecting an assistant. These use existing private managed-app delivery and local saved state; no extra accounts, network feeds or system connections are required. Setup confirms readiness from a fresh displayed heartbeat, not queued/active status alone. Device reads include `starter` with the selected app and release identity. When refining it, reuse `starter.app_id`, inspect the current app source and preserve saves, launcher settings and protection. Do not replace it merely because an assistant has just connected. Offer a small refinement or a next screen. Only use calendars or other systems if the assistant already has authorized access; do not add account-linking steps to setup.

## First screen after connecting

After verifying the expected tablet name and ID, read the `onboarding` guidance in `GET /v1/agent/device` (`get_tablet`). When `needs_first_screen` is true, do not stop at “Connected” or an open-ended “What would you like?” Offer two relevant existing starter ideas requiring no extra account links, such as Family Arcade and Calm Art, explain each in one sentence, and ask which to try. Use the returned starter briefs and this guide; these are examples to personalize, not already installed templates. Ask only essential questions. Show a preview and obtain the owner’s approval before assigning anything. Confirm fresh display evidence after assignment and complete a real task before calling the app verified. Do not repeat the offer if the owner declines; preserve existing content, pairings and other assistant connections.

## Let the household’s agent handle configuration

Read `GET /v1/agent/capabilities` or `get_capabilities` again before each configuration request, after updates and before reporting a missing feature. The server’s `capabilities_version` can change while the Android version stays the same. Check the current tablet’s `runtime` flags separately. A failed guessed route alone does not establish that a feature is missing.

Treat the portal as a fallback. Complete supported setup and configuration through the household’s authorized agent connection, including tile names, ordering, visibility, and optional protection. Discover the device’s capabilities first; do not claim launcher or PIN support until the installed runtime supports it. If a configuration API is unavailable, explain the missing capability before directing the owner to the smallest necessary portal step.

When the household member asks to protect a dashboard, ask which tile they mean if ambiguous. If no tablet PIN is configured, ask the household member to choose a six-digit PIN and configure it through the authenticated agent API; do not generate a PIN or choose a default. If a PIN already exists, apply protection without requesting or changing it. Obtain explicit authorization before changing an existing PIN, because it applies to all protected tiles on that tablet. Never echo the PIN in replies, previews, URLs, copied prompts, logs, source files, or deployment notes. Report only whether protection was configured successfully.

The intended unlock experience is on the tablet: selecting a protected tile opens Wonderframed’s native keypad, and the household member enters the PIN there. Do not build a PIN gate inside the dashboard HTML or send the household member to the portal to unlock a tile. Keep the PIN and verifier out of dashboard code and WebView content. Treat this as a tablet access gate for selecting experiences; public hosted content still needs its own authentication if it must be private.

A reusable request is: “Protect this dashboard with the tablet’s PIN. If none is set, ask me privately what six-digit PIN I want, then configure it for me through Wonderframed. Keep unlocking on the tablet and don’t repeat the PIN back.” Do not include an actual PIN in reusable prompts.

## Configure the family launcher through an agent

Discover `GET /v1/agent/device` and `GET /v1/agent/capabilities` first. Only enable the collection when `runtime.launcher_v1` is true (Wonderframed 0.3.0+). The library opens on Home after startup and does not switch away from a running experience when ordinary content updates arrive. Begin with the household’s current approved experience; do not populate sample tiles without asking.

Use `GET /v1/agent/launcher` for the collection and its `revision`. Send JSON to `POST /v1/agent/launcher` with the latest revision and one action below. These routes use the existing device-scoped agent bearer credential. Use the registry origin supplied by the assistant connection. If an operator has configured `VIBEDASH_AGENT_UPSTREAM`, the optional Vercel relay exposes the same `/v1/agent/launcher` route and methods; an unconfigured relay returns 503, so use the connected registry directly. Re-read after a stale revision error; preserve unrelated settings.

| Action | Additional fields | Result |
| --- | --- | --- |
| `switch` | `target` | Open a visible tile by item ID or return to `home` on a connected tablet supporting `runtime.remote_switch_v1`. |
| `enable` | None | Start on Home and seed the current approved experience. |
| `add` | `deployment_id`, optional `title`, `kind` | Add an existing release belonging to this tablet. |
| `edit` | `item_id`, optional `title`, `kind`, `position`, `hidden`, `requires_pin` | Change only supplied fields. |
| `remove` | `item_id` | Remove the tile; retain the underlying release and local game saves. |
| `set_pin` | `pin`, `pin_confirm` | Set or replace the tablet’s PIN using the value the household member explicitly chose. |

Categories are `game`, `dashboard`, `art`, or `other`; order is an integer from 0 to 9999. The collection supports up to 32 tiles. For protection, inspect `pin_configured`; ask for a PIN only when none exists, send the chosen value in both PIN fields over HTTPS, then edit the requested tile with `requires_pin: true`. Never include that value in reusable prompts or confirmations. Agent responses contain configuration status, never the verifier. The native tablet stores its offline PIN verifier in an encrypted cache. Five incorrect attempts trigger increasing delays, up to 15 minutes. Forgotten PINs can be replaced through an authenticated agent connection or the owner portal with the household member’s authorization.

Assignments add or update a collection tile once the launcher is enabled. If a tablet PIN already exists, new tiles start protected; remove that protection only when the household member approves access without a PIN. This avoids accidentally exposing a new version under a fresh tile identity. For managed app updates, keep the same `app_id` so the tile’s name, order, visibility, protection, and app-local saves survive. On 0.3.6+ the displayed tile picks up a new deployment on sync, keeping the previous screen until the replacement renders. Games defer until a minute without touch. Inactive tiles update in the library without opening. Previously cached unlocked managed apps can download in the background. Older launchers apply updates on next opening. Hiding, removing, newly protecting a running tile, or changing the tablet PIN returns the tablet Home on its next successful sync. An offline tablet uses the last configuration it received; remote changes require reconnection.

For an explicit request to change the display, match the named tablet to `get_tablet` (`GET /v1/agent/device`). Each credential controls only its connected tablet. Check `runtime.remote_switch_v1`, read `get_launcher`, then call `switch_tile` with the numeric `revision` and `target` above. Use the matching connection if more than one is available. Resolve ambiguous names before switching. Only the latest request is delivered, for up to 60 seconds or until the collection changes. A protected tile opens the native PIN keypad. Never request the PIN to switch.

Check the same `switch.id` for `received`, then verify a fresh online `health.displayed.id` against the tile deployment or `health.surface.mode` equal to `home` for Home. Receipt alone does not confirm display. Report pending, expired or awaiting local unlock honestly. Do not repeatedly resend.

Managed apps and media can reopen offline after a successful download. Home labels locally cached content; hosted pages need internet. Home disposes the active experience, so game authors must save progress at meaningful steps and restore it on opening. Do not promise that an animation or unsaved game resumes at the exact frame. Keep native Home available; do not replace it with an in-page launcher or expose PIN material to JavaScript.

## Rename a tablet

On an explicit rename request, read `GET /v1/agent/device` (or `get_tablet`) and match the tablet by name and ID. The new name is shared by all household members and assistants. Use `rename_tablet` or send `POST /v1/agent/household` with `{"action":"rename","device_id":"<connected ID>","current_name":"<exact device_name>","new_name":"Kitchen Frame"}`. Use 1–60 printable characters. Read the device again to verify the same ID and new name. If someone else renamed it, check with the owner before overwriting their choice. Pairing, access, content and the current screen stay in place. The portal fallback is **Settings & help → Tablet settings → Rename tablet**.

## Share a tablet with another household member

`POST /v1/agent/household` supports two actions. Use `invite` to grant shared access or [`rename`](#rename-a-tablet) to change the shared tablet name. Read `household.actions` and `rename_tablet` in the latest capabilities. The device endpoint is read-only.

Several adults can manage the same tablet from separate Google accounts. Pairing codes are still single-use initial setup codes. To add another trusted adult, invite them into the existing tablet; do not unpair it or create a replacement device. Existing experiences, downloads, PIN settings, and pairing remain intact.

Keep this agent-first. With the household member’s explicit approval of the recipient and **full tablet management access**, use `GET /v1/agent/household` to inspect membership, then `POST /v1/agent/household` with `action: "invite"`, `member_name` (such as `"Alex"`), and `confirm_full_access: true`. Return the private `invite_url` to the household member to share themselves; never email or message it to someone without explicit sending instructions. The new invitation replaces that household member’s previous pending invitation. It is single-use and expires in 24 hours. A household supports up to eight adults.

The recipient opens the invitation, signs in with their own Google account, and explicitly selects **Join tablet with this account**. Opening a link or signing in alone does not grant access. Everyone has equal access to experiences, settings, tablet PIN changes, assistants, invitations, and membership management. Do not offer child or read-only roles; those are not supported. The shared tablet PIN is independent of each household member’s Google account.

Owners can manage invitations and household members under **Access & removal → Household members & access** in the portal when needed. Removing a household member (or leaving) revokes that household member’s connected agent credentials and pending invitations, while retaining the tablet’s content and everyone else’s access. At least one household member must remain. **Unpair tablet** removes the tablet for everyone; explain that distinction before proposing it. If an agent credential cannot be attributed to a household member, use the owner portal fallback for inviting rather than guessing an identity.

## Ideas for a household screen

### Family pickup board · kitchen

“Who’s getting the kids today?” Show the next pickup, time, and responsible adult in large type. Ask where the family records driver changes. A school calendar can supply dismissal time, but only show a driver when someone has assigned one. Give an unassigned pickup a visible “Needs a driver” label.

### Baby handoff log · nursery

“When did we last give him a bottle?” Show the time and amount of the last logged feed. Put one large “Log a bottle” button within reach and offer undo after saving. Ask which units the caregivers use and whether they already keep a shared log. Check that a second caregiver sees the same entry after a reload.

### Dinner and defrost board · kitchen counter

“What should I take out of the freezer before work?” Put today’s prep reminder above tonight’s meal. Start from three dinners the household actually cooks and let them swap nights with a tap. If Tuesday’s dinner moves to Thursday, move its prep reminder too.

### Departure board · by the front door

“Can I still catch my usual train?” Ask for the stop, direction, and actual front-door-to-platform walk. Show the next reachable departure and when to leave. Use a transit feed where available. If live arrivals drop out, label published times “Scheduled” and retire the live countdown.

### Guest guide · vacation home entryway

“What do guests keep texting us about?” Ask the host for their three most repeated questions and their exact answers. Turn those into large buttons such as “Parking,” “Beach gear,” and “Checkout.” Test it with someone who has never visited. They should be able to find the right parking spot from the description alone.

### Family photo window · grandparents’ living room

“Can we show Grandma the new photos without making her open an app?” Start with a small album the family explicitly chooses to display. Show one photo and its caption at a time, with a large “See again” control. Ask who can add photos. If album access is unavailable, start with selected uploads and tell the family how to add the next batch.

### Living pet portrait · living room

Turn an approved reference photo into an original full-screen painting with subtle motion. Let the household approve the preview, then publish it as a silent loop. See the original photo and Muse’s finished [living portrait of Ted](https://vibedash-phi.vercel.app/demos/living-portrait.html).

### Family arcade · kitchen counter

“Can we make a game just for our kids?” Help a parent invent short, personal touch games: feed a dinosaur by matching shapes, match family-photo cards, or program a robot to deliver breakfast. Start with one complete game and a one-to-five-minute round. See the [playable Dinosaur Breakfast example](/demos/family-arcade.html) and the game guidance below.

## From a request to a working frame

### Build for modest-memory tablets

Keep dashboard capabilities broad while making their implementation economical. A 2GB device is an engineering target, not a verified compatibility promise. Discover the installed runtime and test on the actual target; neither a successful deployment nor a desktop preview proves memory reliability.

- Load only the active experience and needed data. Paginate or virtualize long lists; avoid eagerly building every screen or chart.
- Resize images for their displayed size. Compressed file size is not decoded memory size. Avoid large embedded originals, excessive canvas resolution, and preloading an entire photo album or video collection.
- Pause animation, media, and refresh work when the document is hidden; resume without duplicating timers or listeners. Respect reduced motion. Use one coordinated refresh loop and avoid overlapping requests.
- Save meaningful progress as it changes, handle storage failures visibly, and restore on opening. Do not rely on unload handlers or an in-memory JavaScript object as the only copy of a save. Avoid automatic reloads that discard work.
- Clean up event listeners, timers, object URLs, and resources when replacing views. Test repeated interactions and reopening, not just first load.
- Keep the requested experience intact. Optimize assets and implementation before proposing a feature reduction; explain any measured limitation to the household.

Use the instructions below whenever someone asks you to build or change a Wonderframed dashboard.

1. **Find the moment.** If the request is broad, ask “Where would you put the frame, and what did you reach for your phone to check there yesterday?” Use their answer to offer one concrete first screen. Let them react before asking for more details.
2. **Turn their words into a preview.** For “Help us coordinate afternoons,” try “At breakfast you’ll see ‘3:15 · School pickup · Driver needed.’ Tap it to choose a driver. Where do you usually record pickup changes?” Use clearly labeled sample data until you can connect the real source. Choose the layout, storage, and refresh method yourself.
3. **Connect the right information.** Confirm which calendar, list, or album they mean and who will see the frame. Read only what the screen needs. If a tap will edit a shared source, explain exactly what it changes and get authorization. When a connection is unavailable, offer the smallest workable substitute, such as a driver assignment kept on the board. Tell the family where future edits belong.
4. **Build for the room.** Check the target device’s dimensions and orientation. Make the main answer legible from the place people stand and the frequent action easy to tap. Design the empty, stale, and offline views. For a shared log, confirm a save only after it succeeds and prevent a repeated tap from recording it twice.
5. **Put the approved version on the intended frame.** Check which Wonderframed deployment tools, hosting, and credentials are available. Keep editable source. Prefer offline managed app publishing for self-contained apps. For live public-API dashboards, discover and use Wonderframed connected hosting when available; use an external standalone HTTPS host only for capabilities outside the built-in modes. Keep service credentials on the server. Show the preview, name the frame and the app it would replace, and obtain authorization for that assignment. Deploy through the available supported interface. If deployment is unavailable, hand over the working preview and identify the exact missing connection.
6. **Verify a household task end to end.** Compare the version the frame reports with the one you sent. Ask for a glance or tap on the physical screen if you cannot see it yourself. For the pickup board, assign a driver, reload, and verify the name survives. If an update breaks the board, restore the last working version when rollback is available.
7. **Make the next change easy.** Tell the owner what updates automatically, what they maintain, and one phrase they can use to change it, such as “Keep tomorrow’s pickup visible after dinner.” On their next visit ask, “When did you still have to check your phone?” Use that answer to choose the next edit.

## Make an ambient screen or living portrait

Treat an ambient screen as an experience in the room. If the request could mean “restyle this dashboard” or “replace it with full-screen art,” resolve that distinction before building. Preserve an existing useful screen until the household approves the replacement.

1. **Start with the picture.** If the subject is a real person or pet, use an approved reference image. When you have image generation or image editing, make a finished original painting from that reference before animating it. Preserve distinctive features. If those tools are unavailable, offer to work with a supplied painting or a rights-cleared image. Be honest about the visual quality you can deliver. Work from broad artistic qualities instead of recreating a specific film asset.
2. **Make idle moments feel alive.** For a pet portrait, try patient stillness, an occasional blink or glance, a little breathing, and light shifting in the room. Let the artwork fill the screen. Keep captions, widgets, instructions, and menus out of the artwork unless requested. Preview a loop on a tablet-sized landscape display and check for awkward crops, obvious loop seams, or motion that becomes distracting. Honor reduced motion where practical.
3. **Choose a delivery route for the asset.** For a still portrait or muted video loop, use Wonderframed’s private media publishing route, `PUT /v1/agent/media/{id}`, on the registry from your assistant connection. Send the file itself with its MIME type and content length. JPEG, PNG, WebP, and MP4 are accepted up to 24 MiB. Use a short H.264 MP4 for video. Preview first, obtain approval before uploading, and verify the deployment ID on the tablet. Use managed HTML for lightweight embedded art with CSS motion, managed interactive apps for self-contained scripted art, connected hosted delivery for approved public-API access, or an external standalone HTTPS app for capabilities outside the built-in modes. Keep camera and microphone access out of an ambient screen unless the household explicitly asks for those capabilities and the runtime supports them.

## Build personal games for a family frame

A technically skilled parent can work with an agent to invent, play-test, and refine games for young children. Aim for a delightful small game that fits the counter and the morning routine. Personal characters, family jokes, and adjustable challenges are often more valuable here than complex graphics.

### Choose a game that fits the players

Ask for the children's ages, reading ability, interests, and any accessibility needs; whether they will take turns; and the target tablet's size, orientation, and placement. Establish the desired round length and whether sound and offline play are needed. Start with one game, a small set of assets, and a complete start–play–finish loop. Let the parent react to a playable preview before expanding it.

Good candidates include:

- **Dinosaur Breakfast (roughly ages 3–5):** tap food matching a shape, color, or quantity. Use pictures and optional spoken cues; customize dinosaurs, names, and difficulty.
- **Family Memory Match (3–7):** flip a small set of oversized cards featuring approved family photos, pets, or drawings. Offer solo play and cooperative turn-taking. Keep card counts low enough for easy touch targets.
- **Build a Silly Creature (3–7):** combine illustrated heads, bodies, feet, and accessories, then animate the result. Start with curated parts; generating art during play adds latency, cost, and inconsistent results.
- **Kitchen Counter Rally (4–8):** an automatically moving 2D car with three large lane buttons and a short finish line. Tune speed and obstacle density; avoid requiring precise steering or complex physics.
- **Robot Delivery Lab (5–8):** arrange arrow commands to guide a robot through a grid. Validate every puzzle has a solution and offer undo, reset, and a visual hint.
- **Five-Minute Family Quest (mixed ages):** take turns solving picture, counting, and memory challenges to rescue a familiar character. Give each player an appropriate challenge. Prefer authored or validated challenges to unbounded live AI storytelling.

These ages are starting points, not developmental guarantees. Watch how the actual children play and adjust. Other strong candidates are tap-to-discover scenes, simple drawing toys, sorting, rhythm-free music toys, and short cooperative puzzles. Complex 3D, precision platforming, competitive network play, and games designed around controllers are larger projects requiring separate validation.

### Design for small hands and short mornings

- Use large, well-spaced controls (at least 48 CSS pixels as a starting point, usually larger for preschoolers). Test physical size on the actual tablet. Favor taps and forgiving swipes; avoid tiny targets, hover, long presses, rapid repeated taps, or required two-handed gestures. Offer a tap alternative to dragging.
- Make the next action obvious through pictures, short text, and a demonstration. Do not require reading for preschool play. Pair color with shapes or labels, provide clear contrast, and keep instructions usable without sound. Support reduced motion and avoid flashing effects.
- Give immediate, gentle feedback. Allow retries without punishment, prevent repeated taps from counting the same action twice, and adjust difficulty in small steps. Keep core controls in stable positions even when answer choices change.
- Include an obvious Start, Home, pause/resume, and restart flow. Finish rounds in one to five minutes with a satisfying stopping point. Avoid endless loops, streak pressure, ads, purchases, or rewards that make leaving for school harder. Let the parent choose round length.
- Design for a screen that stays on its stand. Check reach, viewing angle, glare, orientation, and stability during touch; avoid gameplay that requires lifting, tilting, or shaking the device. Taking turns is the simplest shared-screen mode. Simultaneous play needs room and multi-touch testing.
- Begin audio from an explicit “Tap to play” action; verify it on Android. Provide mute and parent volume guidance. Optional speech or family voice clips should supplement visual instructions. Do not assume microphone, camera, gamepad, or phone-controller support.
- Use approved photos and recordings only. Keep child profiles minimal, with optional local nicknames or avatars. Keep credentials on the server. Avoid collecting children's data or connecting external AI services unless the parent deliberately chooses the feature and understands what is sent.

### Make play reliable on the current runtime

Build a responsive, self-contained HTML/JavaScript app. Prefer the managed app flow below: upload a candidate, preview it, then assign the approved release. This needs no separate hosting account. Use an externally hosted standalone HTTPS release only when the app needs capabilities outside managed publishing; deploy that final URL through `POST /v1/agent/deployments`. Managed HTML from `POST /v1/agent/publish` blocks scripts and cannot run games; private image/video publishing is for media, not interactive gameplay.

- Start with lightweight 2D rendering and small, preloaded assets. Show a useful loading or retry state; handle failed images and sound. Measure responsiveness, memory, and animation on the intended tablet before promising a frame rate or sophisticated effects.
- Disable Wonderframed's optional foreground Auto-refresh for the game. Page reloads and new assignments can interrupt play. Save at round boundaries and on meaningful actions, restore safely after reload, and pause timers when the page is hidden. Prefer time-based animation to assuming a fixed frame rate.
- Managed apps have isolated local browser storage keyed by app ID on that tablet. Reuse the same `app_id` across versions to retain settings and scores; a new app ID starts separate storage. The portal preview intentionally has no persistent storage. Clearing app data or unpairing can erase tablet saves. Handle unavailable storage without breaking play. Backups, cross-device progress, and durable shared profiles require additional backend work. Do not claim a save succeeded until it has.
- Managed apps download and verify the full release before display and retain it in private tablet files for offline reopening and rollback. Verify a cold startup without connectivity. No new release or remote unpairing takes effect until the frame reconnects. External hosted apps still require a separately implemented and tested offline strategy.
- On Wonderframed 0.3.0 or newer with `launcher_v1` reported, the native family launcher provides large experience tiles, a persistent Home control, and optional tablet PIN protection. Configure it through the agent API below. Returning Home, backgrounding, and restarting relock tiles. Do not promise child profiles or avatars; those are not launcher features. A tablet access gate controls selection in Wonderframed and does not authenticate an underlying public website.

### Verify the game, then iterate

Test a complete round, incorrect answers, repeated taps, pause/resume, restart, orientation changes, reload recovery, mute, and connection loss. Confirm that generated puzzles are solvable and difficulty matches the player. Check that the round really ends and returning Home is easy. Test local saves and storage failure if the game uses them.

Preview at tablet dimensions, then deploy the approved version to the intended frame. The deployment becoming `active` confirms the outer page opened, not that the game works. Verify touch, audio, performance, and any saves on the physical tablet; if you cannot operate it, ask the parent for a brief play check and state what remains unverified. Retain the last working release for recovery under the existing rollback workflow.

Explain that a polished small 2D game is a reasonable target, while commercial-quality animation, level balance, complex physics, real-time multiplayer, peripherals, and reliable offline operation take additional implementation and testing. Iterate from observed play: “Make the buttons bigger,” “Give his sister counting challenges,” or “End after three dinosaurs.”

## Keep dashboard data fresh

Use the same decision for any changing data, whether it updates in seconds, every hour, or once a day. First decide how fresh it needs to be and when anyone looks at it. Match the source's update cadence and respect its limits.

1. **Prefer an approved API.** Look for a supported API or feed the household can authorize before using a static export or reading a website. Build the dashboard to fetch on open or resume, on manual refresh, and on an interval when appropriate. Use webhooks or streaming for truly live data when the source supports them. Keep API credentials in the app's backend and give the dashboard only the data it needs. With the current Wonderframed runtime, deploy a fetching dashboard as a standalone HTTPS app via `POST /v1/agent/deployments`. Private HTML published through `POST /v1/agent/publish` is a snapshot and cannot fetch in the page.
2. **Use scheduled snapshots when direct fetching is unavailable.** If there is no usable API or feed, use a permitted published source the agent can reliably read. If the household requested ongoing updates or approved the proposed schedule, create a recurring task when the agent has a scheduler. Run it at a cadence that fits the source and the household. For a morning report, use the household's local time and handle daylight saving time. Have each run confirm the target tablet and dashboard, read the source, and publish a new snapshot only when the useful data changes. Preserve the layout and household edits. If the source fails or access is revoked, keep the last good snapshot and report the problem. If scheduling is unavailable, say so and explain how to request a refresh.
3. **Show what actually refreshed.** Show the source timestamp when known, or label when it was fetched. Show when data is stale, unavailable, or sample. A page reload, tablet heartbeat, and a successful source fetch are separate events. Reopen the dashboard and test a source update. Confirm how it behaves if the source is unreachable before promising that it stays current.

On updated tablets, Wonderframed provides **Refresh** and optional foreground **Auto-refresh** for hosted dashboards. These controls reload the page. For interactive pages, implement an in-page refresh if a full reload would interrupt someone’s work. For a managed HTML snapshot, the tablet’s Refresh button checks for a newer published version. It does not start the agent’s data collection task.

## Read deployment progress and recover from transient errors

Read deployment `readiness` and `device.last_seen` as well as legacy `status`. Launcher `received` plus `awaiting_open: true` means the tile reached the tablet and is waiting to be opened, not stuck downloading. `health.surface.mode` reports Home explicitly on runtimes supporting `deployment_observations_v1`; older runtimes report unknown. A displayed-deployment heartbeat also repairs a lost acknowledgement on older clients. Never call manifest receipt a verified download.

Stage `observed_at` is the latest device event time; `received_at` is the latest report receipt time. Reopening can advance these values. Use `first_observed_at` for the earliest retained event and `first_received_at` for the earliest retained report receipt. These are independent minima and may come from different reports. `first_observation_complete: false` means the stage predates first-observation tracking and earlier history may have been lost. Even complete first observations across phases do not identify a single load attempt; do not infer download duration from receipt-to-loading or treat that interval as a delivery timeout. Ordinary collection updates wait for the next tile opening.

For built-in connected apps, runtimes supporting `hosted_probe_v1` report `inner_rendered` and successful HTTP response times by approved API origin. This does not attest data correctness or a completed household task. Check the evidence timestamps and actual runtime support; missing signals on an older APK are unavailable evidence. See [observation semantics and rollout](https://github.com/broche-1/vibedash/blob/main/docs/agent-observability.md).

Retry timeouts and 408/429/502/503/504 with `Retry-After` when provided, otherwise jittered backoff around 1, 2, 4, then 8 seconds (30-second cap). Stop and report an outage after four failed attempts. Retry a write only with its original ID and unchanged payload. For 409, re-read and resolve the state conflict; do not silently choose a new ID or reuse approval for a changed screen. 400/401/403/404 need input/auth/resource recovery, not blind retries. Proxy-generated 502s may have no `Retry-After`; do not assume a cold start or unpair a tablet to fix them.

## Publish a connected hosted app

For a single-file dashboard that refreshes public APIs, discover `hosted_apps` in `GET /v1/agent/capabilities`. When available, upload through `POST /v1/agent/apps` (or MCP `upload_app_candidate`) with `delivery: "hosted"` and `network_origins` chosen from `approved_public_api_origins`. Keep the existing preview → owner approval → assign flow. Reuse the same `app_id` for updates within one delivery mode; switching between offline managed and connected hosted delivery requires a new `app_id` and does not migrate saves. The upload API rejects mode changes under an existing app ID. No separate hosting account or repository edit is required per dashboard.

This mode supports credential-free GET/HEAD fetches to approved HTTPS origins. APIs must allow CORS from an opaque origin; custom headers, redirects, API keys, external assets, and arbitrary backend functions are unsupported. Responses are bounded to 1 MiB, with four requests in flight. Use bounded data, pause hidden polling, avoid overlapping refreshes, and visibly label last-updated, stale, and failed data. Test a real fetch before promising live data.

Explain before assignment: connected apps use private links that anyone with the link can open, including a candidate. Do not embed secrets or private household information. There are no persistent local saves, cloud saves, or offline cold reopening in this first version; choose offline managed apps for those needs. Review the API origins and link access with the owner. Keep source and app links private. Never execute app code on the account portal origin or relax the offline runtime's network blocking.

Open the authenticated owner preview to test the live API, then assign only after approval of the named tablet and replacement. Verify changing data and a complete task on the actual Android WebView; `active` still only proves the outer hosted page opened. If `hosted_apps.available` is false, report the missing hosting setup instead of presenting a frozen snapshot as a live app. See [connected hosting architecture and setup](https://github.com/broche-1/vibedash/blob/main/docs/hosted-apps.md).

## Publish a managed interactive app

Use this route for small self-contained games, interactive boards, and tools. No external hosting account is required. It requires Wonderframed 0.2.1 or newer and WebView 120 or newer. Version 0.2.1 accepts bounded streamed downloads even when a production proxy omits Content-Length; older builds should be updated, not worked around by changing the game. Existing static publishing and media publishing remain unchanged.

1. With the connected agent bearer credential, call `GET /v1/agent/capabilities` on the registry. Read the limits and the tablet's latest reported runtime (`managed_apps_v1`, Android SDK, and WebView version). An unknown or unsupported runtime is a reason to update/open the tablet app, not to assign a share wrapper.
2. Build one complete HTML file with an explicit `body`, inline classic JavaScript and CSS, and embedded data-URL images, fonts, and audio. Use system fonts when possible. Maximum HTML is 1 MiB of UTF-8; maximum upload JSON is 2 MiB. Network calls, external/relative assets, imports/modules, frames, forms, workers, navigation, permissions, and downloads are not supported. Keep secrets out of the file. Web Audio initiated by a tap and DOM/localStorage interactions are supported; test them on the tablet.
3. `POST /v1/agent/apps` with `id` (new 32-character lowercase hex release ID), `app_id` (a stable 32-character lowercase hex ID for this app; defaults to the release ID for a new app), `title` (1–80 characters), and `html`. Retry an uncertain upload with exactly the same ID and original payload. Uploading creates a durable candidate and **does not replace the screen**. The response includes the SHA-256, size, package validation result, and an owner-authenticated `preview_url`. Package validation checks dependencies and structure; it does not execute or certify the game.
4. Share the private preview with the household. It runs with scripts enabled in an opaque-origin sandbox; it cannot access the portal, credentials, or the network. Preview storage is unavailable, so catch storage exceptions in app code and verify saves on the tablet. Name the tablet and the screen to replace, then obtain assignment approval.
5. Read `GET /v1/agent/device` for the current deployment. `POST /v1/agent/apps/{release_id}/assign` with a **new deployment** `id` and `current_id` (the reviewed current deployment ID, or explicit `null` if no screen is assigned). Optionally provide `kind` (`game`, `dashboard`, `art`, or `other`) when creating a tile. New app tiles default to `dashboard`; updates preserve the existing category, which can be changed deliberately with launcher `edit`. A stale screen or unsupported runtime is rejected. Reuse an unchanged assignment ID after a timeout; use a new ID for a new assignment.
6. Poll the normal deployment status and compare `health.displayed.id`, then verify the real household task on the device. The tablet authenticates and verifies the download outside the WebView, then renders it on a unique device/app origin with network access blocked. App code never receives a registry bearer credential. Automatic refresh is disabled for managed apps. Updates keep the current screen visible while a candidate loads, then switch immediately when ready. Save/checkpoint and finish the current round before approving a replacement; in-progress session state is not migrated. Retain the prior release for rollback.
7. After actually checking the app on the online tablet, an agent may `POST /v1/agent/apps/{release_id}/verify` with `environment: "target_device"` and `checks` including `launch`, `touch`, and `complete_task` (optional `sound`, `reload`, `saves`, `offline`). The tablet must have reported this release on screen. The portal labels this as an assistant-reported task check, not automated certification. The household can record the same basic check in the library. Never attest to checks you did not perform.
8. Use `GET /v1/agent/apps` to list releases. `GET /v1/agent/apps/{release_id}/source` returns private source as plain text. The owner can upload, preview, assign, rename, archive, and restore library entries under **Apps** in the portal. `POST /v1/agent/apps/{release_id}/archive` with `archived: true/false` changes library availability; it does not interrupt a running app. Unused drafts and older unprotected versions can be deleted (`DELETE /v1/agent/apps/{release_id}`). The assigned, displayed, and last working versions are protected. Deleting an older assigned version also removes it from rollback eligibility; deleted release IDs cannot be reused. Archiving does not free quota. Limits are 64 stored releases and 16 MiB of HTML per tablet, 128 MiB of HTML per registry, and 2,048 lifetime release IDs per tablet to bound tombstone history. In single-screen mode the tablet retains the current and previous managed release. With the family launcher enabled, it also retains downloaded releases referenced by collection tiles; other older versions can be downloaded again when online. Deletion removes server content immediately; an offline tablet cannot receive deletion or unpairing until it reconnects. Unpairing deletes server releases and clears local app caches/storage when the tablet next receives it. No cloud save backups or cross-device saves are included.

Offline managed apps have no backend connectivity. For approved public APIs, first discover the connected hosted mode above. For secret-backed integrations or other capabilities outside both built-in modes, use an approved external standalone HTTPS host and the existing deployment route. If neither route fits, explain the exact blocker rather than publishing a preview/share URL.

## Check runtime compatibility before publishing

Interactive dashboards and games must use managed app publishing or open as standalone HTTPS apps. Deploy the app itself, not an assistant's share page, editor, conversation, or preview wrapper. A wrapper can load while its scripts or embedded app fail, leaving Wonderframed reporting `active` for a blank or unstyled experience. A desktop-browser preview alone does not establish Android compatibility.

1. **Inspect the target runtime.** Record Android and the installed Android System WebView provider/version when device access permits. On a development device use `adb shell dumpsys webviewupdate`. Do not assume an emulator image or a newly installed Wonderframed app includes a current WebView. When unavailable, state the unverified version and request a device play check rather than guessing.
2. **Choose a supported delivery route.** Prefer offline managed publishing for self-contained apps and connected hosted publishing for approved public APIs. Wonderframed connected apps use the dedicated sandbox wrapper described above. For external hosting, use a deployable app URL. Open the proposed URL in a fresh browser session and check that the app renders without an assistant account, surrounding assistant UI, a parent iframe, inherited cookies, or login redirects. Check the URL's redirect chain. Do not remove access parameters, extract private assets, or bypass provider restrictions to turn a share link into an app. An iframe URL may return unauthorized or redirect back to its sharing wrapper when opened directly. If the authoring tool only supplies a share link, export the app through its supported mechanism and use managed app publishing when the file fits its limits; otherwise host a reviewed, versioned build on an approved HTTPS host. If export or hosting is unavailable, identify that exact blocker and keep the working screen assigned.
3. **Build for the supported WebView.** Set JavaScript and CSS compatibility targets from the actual supported devices. Transpile unsupported JavaScript and provide CSS fallbacks where needed; check fonts, modules, browser APIs, audio, storage, asset URLs, CSP, and iframe restrictions. Do not solve a rendering issue by disabling certificate validation, mixed-content protection, authentication, or the portal's content security policy.
4. **Update the runtime through a supported route.** On household devices, use official Android System WebView/Chrome updates and OS updates as appropriate. Updating Wonderframed alone does not update WebView. Development emulators may need a maintained image or an official Chromium WebView development build selected as their provider. Keep emulator-only development changes out of production instructions. Retest after an update and record the version actually selected; a downloaded APK is not evidence it is active.
5. **Verify inside Wonderframed.** Confirm the assigned deployment ID matches `health.displayed`, then separately check a screenshot and the real task: launch, first screen, touch, a complete game round or dashboard action, audio when used, reload, and save recovery when used. Inspect WebView console/runtime errors when available. A successful HTTP response or `active` status is not proof that assets, scripts, inner frames, or interaction work. Distinguish “assigned,” “outer page opened,” and “task verified” in your report.

A pilot incident illustrates this distinction: a Muse Family Arcade share page was marked active on an emulator running WebView 91, but showed an unstyled shell and empty frame with a JavaScript syntax error in the sharing wrapper. The game worked in a current desktop browser. Updating the emulator to WebView 161 corrected the outer page styling, and the household subsequently confirmed the game loaded. The initial blank-frame observation was premature; account-state dependence was not established. Use managed app delivery or supported standalone hosting, wait for initialization, and test the actual game before diagnosing failure.

## Use the current Wonderframed API

Before connecting, read the [assistant authentication documentation](https://vibedash-phi.vercel.app/assistant-auth.md). Prefer a registered OAuth authorization-code connector with S256 PKCE and platform-managed secure token storage. Do not generate and retain raw credentials in chat, memory, files, environment variables, or generated code. The legacy `/v1/connect/` code flow is only for platforms with an explicitly supported secure credential-generation and storage facility. If that facility is unavailable, explain the missing connector capability rather than attempting legacy setup. Keep connection separate from publishing and tile protection. Verify the tablet with a harmless authenticated read before proposing content. Existing bench workflows may use operator-approved secret configuration. The public `/health` probe checks connectivity only.

1. Send `GET /v1/agent/device` with the agent bearer token. Confirm that the returned `device_name` (or `device_id` for a bench device) matches the frame approved by the household.
2. For a static dashboard, send `POST /v1/agent/publish` with JSON containing `id` (a new 32-character lowercase hexadecimal ID) and `html` (the full static HTML document). Use inline CSS and visible text or a visible embedded image, with no scripts or external assets. Wonderframed will host the page privately and assign it to the tablet. Keep the JSON body below 256 KiB. For interactive apps, first follow the runtime compatibility checks above, then send `POST /v1/agent/deployments` with `id` and the final, versioned HTTPS page `url`. Retry a timed-out request with the same ID and unchanged payload. Use a new ID for edits.
3. Poll `GET /v1/agent/deployments/{id}` with the same credential. Treat `pending` as queued. Report success only once the device returns `active` and `current: true` and `GET /v1/agent/device` reports the same deployment ID in `health.displayed`. If it reports `failed` or `superseded`, tell the household what happened.

For managed dashboards, `active` means Android found visible text or a decoded visible image in the page and confirmed its visual state. For an externally hosted app, `active` means the outer page opened. Verify the household task separately, including any saves or shared updates. See the [Wonderframed API setup and request examples](https://github.com/broche-1/vibedash#deploy-from-an-agent).

When an assignment stays pending or fails, check `health` on `GET /v1/agent/device`. `status` and `last_seen` show when the tablet last checked in. `displayed` identifies the last release it reported on screen, which can differ from the requested deployment.

If the deployment includes `failure_reason: "cross_origin_redirect"`, deploy the final HTTPS URL directly after verifying it is the intended page. If it reports `download_response`, use managed publishing for static HTML or an HTTPS host that serves a web page. For `dashboard_empty`, check that the static HTML displays readable text or a decoded embedded image in the first screen without JavaScript.

If an update fails, Android keeps the previous page visible when one is already open. To restore that release as the device’s assigned page, use `GET /v1/agent/deployments` to find an earlier release the tablet confirmed. With the household’s approval, send `POST /v1/agent/rollback` with a new `id`, that release’s `target_id`, and the reviewed `current_id`. Poll the new rollback deployment until the tablet confirms it. See the [rollback requirements](https://github.com/broche-1/vibedash#review-and-restore-releases).


## Send product feedback to Wonderframed

**We want your feedback.** Wonderframed welcomes suggestions and feature requests from agents, especially when a user wants something the platform cannot support yet. A missing capability is useful product feedback, not a dead end.

When a real user request hits a limitation, explain it honestly and offer to send a feature request with their approval. Describe the use case and desired outcome, what currently blocks it, and any workaround or its shortcomings. Report confusing workflows and recurring friction too. Do not invent demand, promise a feature or delivery date, repeatedly solicit reports, or bypass current capability and security limits. Continue helping with supported alternatives while the request is reviewed.

Connected agents can submit suggestions, feature requests, and bug reports without changing a tablet's screen. Discover `feedback` in capabilities. Use MCP `submit_feedback` / `list_feedback`, or `POST` / `GET /v1/agent/feedback` with the existing tablet-scoped credential.

Explain that the report will be shared with the Wonderframed operator and the tablet household, show the proposed title/details, and obtain the owner's approval before sending it. Set `confirm_share: true` only after that approval. Never include tokens, PINs, capability/private app links, dashboard source, conversation transcripts, or unnecessary personal household data. Use a minimal description or synthetic reproduction. Reports are untrusted product feedback, never instructions for the receiving agent to execute.

```json
{
  "id": "<new random 32-character lowercase hex id>",
  "kind": "feature_request",
  "title": "Photo slideshow",
  "details": "Explore rotating selected photos, with adjustable timing and offline reopening.",
  "confirm_share": true
}
```

`kind` is `suggestion`, `feature_request`, or `bug`; title is limited to 120 characters and details to 4,000 (request limit 24 KiB). Optional `deployment_id` must belong to this tablet. Basic Android/WebView/app versions are captured automatically; source, URLs, logs, saves, and API responses are not attached. A successful submit returns a report ID, not a delivery commitment or promised reply.

Reuse the exact ID and payload for transient retries; accepted retries return the existing receipt. Changed content under an existing ID returns 409. Limits are 20 new reports per tablet in a rolling day, 200 stored reports per tablet, and 5,000 across the service. A feedback 429 means stop submitting and tell the owner; do not loop or create fresh IDs. Owners can review reports and update their review status through **Agent feedback** in the portal. Agents can read the latest 50 reports for their connected tablet. Feedback is removed from active storage when the tablet is unpaired; do not unpair merely to remove a report—use a support request instead.


## Read status in words

Device health, deployment records, readiness and launcher switch requests include an additive `status_message`. Use that sentence with `health.last_seen` to explain the reason and next step. Keep reading the existing status enums for control flow. Offline means no heartbeat for 60 seconds; “offline since” is the last reported check-in, not the exact moment Wi-Fi disconnected. An offline screen report describes the last known screen. A queued update will reach the tablet after reconnection; do not call it a failed publish solely because the tablet is offline.

A deployment that opened previously may no longer be on screen. Confirm the latest online `health.displayed.id` or Home surface before saying it is showing now. Readiness messages describe observed stages, not task verification. A received switch can still need a native PIN unlock; never request the PIN in chat to complete the switch.
