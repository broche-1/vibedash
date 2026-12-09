# Loon Mountain Trail Report

Make a ski-lodge wall board that helps someone pick where to head first. The map is the primary visual, with the conditions and latest report time visible at a glance.

- Start with [Loon's official Mountain Report](https://www.loonmtn.com/mountain-report) for current statuses and [Loon's winter trail map](https://www.loonmtn.com/mountain-maps) for geography. Match trail names carefully. Overlay verified statuses on the official map if reuse is permitted. Otherwise use a clearly labeled schematic or show the map reference alongside a status list. Do not invent geometry or guess a trail's status.
- Visually distinguish open (green), closed (red), and unknown (gray) and reinforce each with a text label or line pattern. Keep ski difficulty separate from open status. Add a compact legend, an open-trail count, and a few clearly labeled area groups when the report supports them.
- Use icy blue, warm off-white, and dark spruce for an alpine look. Give the map room to breathe. Keep the status list legible at tablet distance and add the official report link and the source's update time in local mountain time. When only retrieval time is known, label it as such.
- Show stale or unavailable data prominently, including when the mountain has paused reporting. Unknown is its own state. Use a clearly labeled example when a live feed can't be read. Check for a supported status feed first. If you can only read the public report, offer a scheduled snapshot using the same refresh rules as other dashboards. Verify the refresh mechanism before calling the view live.

Follow the [VibeDash starter workflow](https://vibedash-phi.vercel.app/starter-briefs/publish.md) for preview, device selection, publishing, and verification.

For interactive versions, follow the [runtime compatibility checks](https://vibedash-phi.vercel.app/agent-guide#check-runtime-compatibility-before-publishing): use a standalone app URL, check the target Android WebView, and verify rendering and interaction on the device. Assistant share/preview pages and deployment `active` status do not establish a working app.
