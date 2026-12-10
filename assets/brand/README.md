# Wonderframed icons

The owner supplied `android-source.png` (wooden frame) and `portal-source.png` (luminous window) on 2026-12-10. Retain these originals for provenance. `android-fullbleed.png` and `portal-fullbleed.png` are the approved-direction edits removing the white surrounds and extending the dark backgrounds to every edge; production exports use these edits.

Run `python3 scripts/build_icons.py` (Pillow required) to regenerate sizes. Android and the public homepage use the wooden frame. The management portal and its iPhone shortcut use the luminous window. The OS applies icon masking; do not add white padding or baked-in rounded outer tiles. Android's adaptive background is dark as well. Validate launcher masks on a physical device before claiming device acceptance.

The public website manifest opens `/`; the registry portal manifest opens `/portal`. Existing iPhone shortcuts may need removing and re-adding to refresh cached artwork/name.
