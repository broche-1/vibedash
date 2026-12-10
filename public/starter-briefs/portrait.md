# Living Portrait

Start from the [living portrait of Ted](https://vibedash-phi.vercel.app/demos/living-portrait.html). Ask the household for an approved photo of their own person or pet; Ted is an example, not a default subject to publish.

- Make an original, full-screen painting with subtle motion: an occasional blink, breathing, or a gentle change in light. Preserve recognizable details. Avoid distracting motion, visible loop seams, and unwanted captions or widgets.
- Confirm the device dimensions and orientation. Preview the crop and motion at tablet size and honor reduced motion where practical. Do not assume image generation or animation tools are available; explain any missing capability and offer to use supplied artwork.
- Follow the [agent guide’s ambient-screen guidance](https://vibedash-phi.vercel.app/agent-guide#make-an-ambient-screen-or-living-portrait) for approved references, preview, media formats, and verification. Use private media publishing for a still image or video loop; scripted interaction needs an HTTPS app.

Follow the [Wonderframed starter workflow](https://vibedash-phi.vercel.app/starter-briefs/publish.md). Confirm the frame and what will be replaced, obtain preview approval before publishing, and verify the assigned release is displayed.

For self-contained interactive versions, first prefer [Wonderframed managed app publishing](https://vibedash-phi.vercel.app/agent-guide#publish-a-managed-interactive-app); no separate hosting account is needed. Upload a candidate, show its private preview, then assign the approved release. Preserve `app_id` for updates and catch storage exceptions in the sandboxed browser preview. For externally hosted interactive versions, follow the [runtime compatibility checks](https://vibedash-phi.vercel.app/agent-guide#check-runtime-compatibility-before-publishing): use a standalone app URL, check the target Android WebView, and verify rendering and interaction on the device. Assistant share/preview pages and deployment `active` status do not establish a working app.
