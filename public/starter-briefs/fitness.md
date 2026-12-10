# Fitness Dashboard

Make this feel like a well-designed training board someone looks forward to seeing before a workout. Give the workout top billing, with the health trends arranged to provide context around it.

- Create a prominent Today’s Workout card with the session name, duration, focus, warm-up, main work, and cooldown. Use a clear sequence and scannable sets, reps, rest, or pace when relevant. Start with the user's planned session. Clearly label a suggested session when a plan hasn't been provided.
- Pick two or three approved measures that matter to the household, such as steps, activity minutes, or sleep. Design each around a big value and unit. Add a small seven-day trend with labeled context if that history exists. Include the date or last sync, and show missing data as unavailable.
- Consider a deep evergreen palette with a warm electric accent and an editorial type hierarchy. Use the accent to highlight the next training action. Leave enough breathing room that the workout is readable across a room.
- Ask which health source the user can connect, what the tablet may display, and whether it is a shared space. Confirm access before claiming that Apple Health, a wearable, or another source is connected. Show a clearly labeled preview when the approved feed is unavailable. Do not ask for a full health archive to populate a few summary metrics.

Follow the [Wonderframed starter workflow](https://vibedash-phi.vercel.app/starter-briefs/publish.md) for preview, device selection, publishing, and verification.

For self-contained interactive versions, first prefer [Wonderframed managed app publishing](https://vibedash-phi.vercel.app/agent-guide#publish-a-managed-interactive-app); no separate hosting account is needed. Upload a candidate, show its private preview, then assign the approved release. Preserve `app_id` for updates and catch storage exceptions in the sandboxed browser preview. For externally hosted interactive versions, follow the [runtime compatibility checks](https://vibedash-phi.vercel.app/agent-guide#check-runtime-compatibility-before-publishing): use a standalone app URL, check the target Android WebView, and verify rendering and interaction on the device. Assistant share/preview pages and deployment `active` status do not establish a working app.
