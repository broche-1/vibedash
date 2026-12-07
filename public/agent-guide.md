# Agent guide to building household dashboards with VibeDash

Help the household choose one moment when a screen in the room would save someone a question, a search, or a forgotten task. Build the smallest dashboard that makes that moment easier. Handle the technical work yourself.

## Seven ideas for a household screen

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

## From a request to a working frame

Use the instructions below whenever someone asks you to build or change a VibeDash dashboard.

1. **Find the moment.** If the request is broad, ask “Where would you put the frame, and what did you reach for your phone to check there yesterday?” Use their answer to offer one concrete first screen. Let them react before asking for more details.
2. **Turn their words into a preview.** For “Help us coordinate afternoons,” try “At breakfast you’ll see ‘3:15 · School pickup · Driver needed.’ Tap it to choose a driver. Where do you usually record pickup changes?” Use clearly labeled sample data until you can connect the real source. Choose the layout, storage, and refresh method yourself.
3. **Connect the right information.** Confirm which calendar, list, or album they mean and who will see the frame. Read only what the screen needs. If a tap will edit a shared source, explain exactly what it changes and get authorization. When a connection is unavailable, offer the smallest workable substitute, such as a driver assignment kept on the board. Tell the family where future edits belong.
4. **Build for the room.** Check the target device’s dimensions and orientation. Make the main answer legible from the place people stand and the frequent action easy to tap. Design the empty, stale, and offline views. For a shared log, confirm a save only after it succeeds and prevent a repeated tap from recording it twice.
5. **Put the approved version on the intended frame.** Check which VibeDash deployment tools, hosting, and credentials are available. Keep editable source and host a versioned, responsive HTTPS app. Keep service credentials on the server. Show the preview, name the frame and the app it would replace, and obtain authorization for that assignment. Deploy through the available supported interface. If deployment is unavailable, hand over the working preview and identify the exact missing connection.
6. **Verify a household task end to end.** Compare the version the frame reports with the one you sent. Ask for a glance or tap on the physical screen if you cannot see it yourself. For the pickup board, assign a driver, reload, and verify the name survives. If an update breaks the board, restore the last working version when rollback is available.
7. **Make the next change easy.** Tell the owner what updates automatically, what they maintain, and one phrase they can use to change it, such as “Keep tomorrow’s pickup visible after dinner.” On their next visit ask, “When did you still have to check your phone?” Use that answer to choose the next edit.

## Make an ambient screen or living portrait

Treat an ambient screen as an experience in the room. If the request could mean “restyle this dashboard” or “replace it with full-screen art,” resolve that distinction before building. Preserve an existing useful screen until the household approves the replacement.

1. **Start with the picture.** If the subject is a real person or pet, use an approved reference image. When you have image generation or image editing, make a finished original painting from that reference before animating it. Preserve distinctive features. If those tools are unavailable, offer to work with a supplied painting or a rights-cleared image. Be honest about the visual quality you can deliver. Work from broad artistic qualities instead of recreating a specific film asset.
2. **Make idle moments feel alive.** For a pet portrait, try patient stillness, an occasional blink or glance, a little breathing, and light shifting in the room. Let the artwork fill the screen. Keep captions, widgets, instructions, and menus out of the artwork unless requested. Preview a loop on a tablet-sized landscape display and check for awkward crops, obvious loop seams, or motion that becomes distracting. Honor reduced motion where practical.
3. **Choose a delivery route for the asset.** For a still portrait or muted video loop, use VibeDash’s private media publishing route, `PUT /v1/agent/media/{id}`, on the registry from your assistant connection. Send the file itself with its MIME type and content length. JPEG, PNG, WebP, and MP4 are accepted up to 24 MiB. Use a short H.264 MP4 for video. Preview first, obtain approval before uploading, and verify the deployment ID on the tablet. Use managed HTML for lightweight embedded art with CSS motion, or a standalone HTTPS app for scripted interaction. Keep camera and microphone access out of an ambient screen unless the household explicitly asks for those capabilities and the runtime supports them.

## Keep dashboard data fresh

Use the same decision for any changing data, whether it updates in seconds, every hour, or once a day. First decide how fresh it needs to be and when anyone looks at it. Match the source's update cadence and respect its limits.

1. **Prefer an approved API.** Look for a supported API or feed the household can authorize before using a static export or reading a website. Build the dashboard to fetch on open or resume, on manual refresh, and on an interval when appropriate. Use webhooks or streaming for truly live data when the source supports them. Keep API credentials in the app's backend and give the dashboard only the data it needs. With the current VibeDash runtime, deploy a fetching dashboard as a standalone HTTPS app via `POST /v1/agent/deployments`. Private HTML published through `POST /v1/agent/publish` is a snapshot and cannot fetch in the page.
2. **Use scheduled snapshots when direct fetching is unavailable.** If there is no usable API or feed, use a permitted published source the agent can reliably read. If the household requested ongoing updates or approved the proposed schedule, create a recurring task when the agent has a scheduler. Run it at a cadence that fits the source and the household. For a morning report, use the household's local time and handle daylight saving time. Have each run confirm the target tablet and dashboard, read the source, and publish a new snapshot only when the useful data changes. Preserve the layout and household edits. If the source fails or access is revoked, keep the last good snapshot and report the problem. If scheduling is unavailable, say so and explain how to request a refresh.
3. **Show what actually refreshed.** Show the source timestamp when known, or label when it was fetched. Show when data is stale, unavailable, or sample. A page reload, tablet heartbeat, and a successful source fetch are separate events. Reopen the dashboard and test a source update. Confirm how it behaves if the source is unreachable before promising that it stays current.

On updated tablets, VibeDash provides **Refresh** and optional foreground **Auto-refresh** for hosted dashboards. These controls reload the page. For interactive pages, implement an in-page refresh if a full reload would interrupt someone’s work. For a managed HTML snapshot, the tablet’s Refresh button checks for a newer published version. It does not start the agent’s data collection task.

## Use the current VibeDash API

If the user shares a VibeDash setup link under `/v1/connect/`, open it and follow its instructions to generate and retain a private device credential. Give the user only the six-digit approval code and wait for them to approve it in VibeDash. If the user uses the bench workflow, get the registry origin and device-scoped credential through the operator’s approved secret configuration. Keep credentials out of chat, source, client-side dashboard code, and logs. The public `/health` probe checks connectivity only.

1. Send `GET /v1/agent/device` with the agent bearer token. Confirm that the returned `device_name` (or `device_id` for a bench device) matches the frame approved by the household.
2. For a static dashboard, send `POST /v1/agent/publish` with JSON containing `id` (a new 32-character lowercase hexadecimal ID) and `html` (the full static HTML document). Use inline CSS and visible text or a visible embedded image, with no scripts or external assets. VibeDash will host the page privately and assign it to the tablet. Keep the JSON body below 256 KiB. For interactive apps, send `POST /v1/agent/deployments` with `id` and the final, versioned HTTPS page `url`. Retry a timed-out request with the same ID and unchanged payload. Use a new ID for edits.
3. Poll `GET /v1/agent/deployments/{id}` with the same credential. Treat `pending` as queued. Report success only once the device returns `active` and `current: true` and `GET /v1/agent/device` reports the same deployment ID in `health.displayed`. If it reports `failed` or `superseded`, tell the household what happened.

For managed dashboards, `active` means Android found visible text or a decoded visible image in the page and confirmed its visual state. For an externally hosted app, `active` means the outer page opened. Verify the household task separately, including any saves or shared updates. See the [VibeDash API setup and request examples](https://github.com/broche-1/vibedash#deploy-from-an-agent).

When an assignment stays pending or fails, check `health` on `GET /v1/agent/device`. `status` and `last_seen` show when the tablet last checked in. `displayed` identifies the last release it reported on screen, which can differ from the requested deployment.

If the deployment includes `failure_reason: "cross_origin_redirect"`, deploy the final HTTPS URL directly after verifying it is the intended page. If it reports `download_response`, use managed publishing for static HTML or an HTTPS host that serves a web page. For `dashboard_empty`, check that the static HTML displays readable text or a decoded embedded image in the first screen without JavaScript.

If an update fails, Android keeps the previous page visible when one is already open. To restore that release as the device’s assigned page, use `GET /v1/agent/deployments` to find an earlier release the tablet confirmed. With the household’s approval, send `POST /v1/agent/rollback` with a new `id`, that release’s `target_id`, and the reviewed `current_id`. Poll the new rollback deployment until the tablet confirms it. See the [rollback requirements](https://github.com/broche-1/vibedash#review-and-restore-releases).
