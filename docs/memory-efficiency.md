# Memory efficiency and 2GB viability

## Product intent and status

Wonderframed should preserve the range of household experiences people can build while running economically on modest hardware. Explore 2GB physical RAM as a future cost-reduction target. It is not a supported minimum, a measured requirement, or a guarantee for arbitrary web applications. Use 4GB as a comparison baseline during qualification; do not mistake that baseline for an experimentally established requirement either.

The near-term hardware path remains used Android tablets with screens of at least 10 inches and direct installation of the existing runtime. Do not lower Android/API compatibility, remove touch or video, or replace the browser runtime merely to claim 2GB viability. Any such product change needs a separate decision.

Total device RAM is shared with Android, the WebView renderer, graphics buffers, media codecs, and other processes. APK size, managed HTML size limits, compressed media size, and the app's Java heap alone do not establish memory viability.

## Engineering principles

1. **Keep only the active experience resident.** The launcher must not retain a WebView or media player for each tile. Dispose abandoned candidates, old pages, players, surfaces, callbacks, and download work. Pause hidden work and resume without creating duplicate tasks. Do not use process-global WebView timer controls without checking their effect on the visible candidate and other views.
2. **Budget for transitions as well as steady state.** Current page replacement deliberately retains the last working page until a candidate renders. Measure that overlap, including downloads, decoded images, and renderer startup. Preserve failure fallback. A low-memory transition design must be explicit, preserve saved state, and be validated before replacing this behavior; do not blindly destroy the working page or introduce an unbounded screenshot allocation.
3. **Bound assets and transient copies.** Decode artwork near useful display dimensions, inspect image bounds before allocating pixels, stream downloads to disk with existing size limits, and avoid unnecessary byte/string/bitmap copies. Prefer native file-backed video playback over whole-video buffers. Keep disk-cache policy distinct from resident-memory policy.
4. **Preserve state through normal disposal and recovery.** Authors should save at meaningful actions, restore on opening, and surface failed saves. Renderer failure and Android process death must have a usable recovery path. Do not clear app storage, unpair, silently discard progress, or repeatedly auto-reload a failing page as a memory workaround.
5. **Optimize implementation before restricting experiences.** Use lazy views, bounded data, appropriately sized assets, and coordinated refresh work. Maps, charts, animation, games, and interaction remain legitimate experiences. External pages may exceed a device's resources; do not promise unrestricted third-party apps on 2GB.
6. **Measure the complete system.** Include application and renderer processes, native/graphics allocations where observable, system pressure, and user-visible behavior. Avoid universal RAM budgets derived only from one tablet or WebView version. Do not log dashboard content, credentials, or household saves as diagnostic evidence.

## Current implementation anchors

- `MainActivity.decodeArtwork` reads bounds and samples images before decoding.
- `ArtworkView` uses a file-backed native media player and releases its player/surface.
- Returning Home disposes the active experience; reopening must restore saved progress.
- Page replacement retains the displayed page while a single candidate loads. This protects the last good screen but needs peak-memory measurement on constrained hardware.

These are code observations, not evidence of a passed 2GB test. Recheck them when modifying the runtime.

## Qualification before recommending a 2GB device

Use a physical 2GB tablet and a 4GB comparison device, both at least 10 inches, with the exact release APK and supported WebView. A constrained emulator is useful for diagnosis but cannot certify the physical device.

Record device/model, physical RAM, display resolution, Android build/security patch, WebView provider/version, APK version, dashboard release IDs, test duration, and power/network conditions. Record whether a change is runtime-wide or specific to one device or dashboard.

Exercise a representative workload set: a calendar/weather board, a long interactive list with saved state, an image-heavy gallery, native artwork/video loops, an animated touch game, and a hosted page with charts or a map. Use synthetic household data. Keep demanding workloads representative of intended use rather than substituting only simple static pages.

For each workload:

- Complete the actual touch task, save, reopen, and verify the result. Exercise portrait and landscape where supported.
- Repeat at least 50 Home/open cycles and 20 refresh/update transitions. Include a failed candidate and confirm the last working screen remains usable.
- Interrupt and restore Wi-Fi, background/foreground the app, restart the process, and reboot. Confirm cached managed content reopens offline; report hosted-page connectivity limits separately.
- Run a 48-hour soak with representative animations, media, refreshes, and interactions. Sample memory after warmup, during the busiest transitions, and after repeated cycles; retain timestamped observations.
- Inspect app and renderer memory, for example with `adb shell dumpsys meminfo com.vibedash.runtime` plus renderer-process/system observations. App-only PSS does not include all browser memory. Inspect Android low-memory kills, renderer exits, ANRs, crashes, and visible reloads without collecting private page data.

Pass only when tasks and saved state survive, failure fallback works, there are no unexplained crashes/ANRs/renderer exits or repeated involuntary reloads, and repeated cycles show no sustained memory growth after warmup. Investigate transient failures rather than averaging them away. Document any recovery step and responsiveness issue. A run with no failures is evidence for that tested workload/device combination, not a guarantee for all generated dashboards.

Store qualification results in a dated report under `docs/` with the matrix and evidence references. Until that evidence exists, describe 2GB as **unverified**. Do not infer support from deployment status `active`.
