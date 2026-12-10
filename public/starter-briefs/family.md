# Family Dashboard

Start from [the family dashboard Muse made](https://vibedash-phi.vercel.app/demos/family-dashboard.html). Keep the existing design and latest edits if you already built this household's dashboard. The board should feel like a thoughtful note left on the kitchen counter. It should answer what's next, what's for dinner, and what will make tomorrow easier in one glance.

- Give today a large, quiet header. Feature the next meaningful event as the anchor, then show a compact chronological schedule. Show the time and practical detail that will help someone act, such as where to meet or what to grab. Distinguish “needs a driver” from an actual pickup assignment.
- Make dinner feel inviting. Give the dish a strong headline and use a warm accent for the prep cue and time to eat. Add one helpful sentence about what's ready or what to take out of the freezer. Preserve the household's existing meal choices.
- Give tomorrow a small checklist of concrete reminders. Show the highest-priority one first. Use a distinctive but restrained color for each section and keep the basic hierarchy legible even in grayscale.
- Offer an initial preview with labeled sample data if the household hasn't connected its own calendar or meal plan. When data is connected, keep unnecessary names, locations, and private appointment details off the shared display.

Follow the [Wonderframed starter workflow](https://vibedash-phi.vercel.app/starter-briefs/publish.md) for preview, device selection, publishing, and verification.

For self-contained interactive versions, first prefer [Wonderframed managed app publishing](https://vibedash-phi.vercel.app/agent-guide#publish-a-managed-interactive-app); no separate hosting account is needed. Upload a candidate, show its private preview, then assign the approved release. Preserve `app_id` for updates and catch storage exceptions in the sandboxed browser preview. For externally hosted interactive versions, follow the [runtime compatibility checks](https://vibedash-phi.vercel.app/agent-guide#check-runtime-compatibility-before-publishing): use a standalone app URL, check the target Android WebView, and verify rendering and interaction on the device. Assistant share/preview pages and deployment `active` status do not establish a working app.
