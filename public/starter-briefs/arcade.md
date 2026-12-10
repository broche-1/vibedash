# Family Arcade

Start from the [playable Dinosaur Breakfast example](https://vibedash-phi.vercel.app/demos/family-arcade.html). Help a parent invent a small game for their own children, then refine it after watching them play.

Read and follow the [family-game guidance in the agent guide](https://vibedash-phi.vercel.app/agent-guide#build-personal-games-for-a-family-frame) before choosing controls, storage, or delivery.

- Ask about ages, reading ability, interests, accessibility needs, turn-taking, screen placement, sound, and desired round length. Start with one complete game: shape matching, family memory cards, a creature builder, a simple 2D racer, or a robot puzzle. Validate generated puzzles are solvable.
- Use oversized, forgiving touch targets, picture-based instructions, gentle retries, mute, pause/resume, restart, and an obvious Home control. End rounds in one to five minutes. Avoid endless reward loops and controls requiring the mounted tablet to be lifted or shaken.
- Personalize with approved characters, photos, or recordings. Use minimal child data. Prefer curated assets and validated challenges over live AI generation during play.
- Prefer the managed app upload/preview/assign flow for a self-contained HTML game. Only use a versioned standalone HTTPS host when network connectivity or other capabilities require it. Managed static HTML blocks scripts and cannot run games. Disable foreground Auto-refresh; save meaningful progress if requested and verify reload recovery. Explain storage durability and offline limits rather than promising them.
- Test a complete round, wrong answers, repeated taps, pause/resume, restart, backgrounding, connection loss, and any saves. Verify touch, audio, and performance on the physical tablet. A deployment marked active only confirms the outer page opened.

A family launcher and shared profiles are optional additions to build after one game works. Do not imply they are existing Wonderframed features. Complex 3D, precise action controls, networked multiplayer, peripherals, and reliable offline startup need additional implementation and testing.

Follow the [Wonderframed starter workflow](https://vibedash-phi.vercel.app/starter-briefs/publish.md) for preview approval, target selection, publishing, and verification.

For self-contained interactive versions, first prefer [Wonderframed managed app publishing](https://vibedash-phi.vercel.app/agent-guide#publish-a-managed-interactive-app); no separate hosting account is needed. Upload a candidate, show its private preview, then assign the approved release. Preserve `app_id` for updates and catch storage exceptions in the sandboxed browser preview. For externally hosted interactive versions, follow the [runtime compatibility checks](https://vibedash-phi.vercel.app/agent-guide#check-runtime-compatibility-before-publishing): use a standalone app URL, check the target Android WebView, and verify rendering and interaction on the device. Assistant share/preview pages and deployment `active` status do not establish a working app.
