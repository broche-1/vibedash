# Wonderframed icons

Approved artwork supplied by the owner on 2026-12-10:

- `android-source.png`: Floating Gradient Landscape Frame-1.png; Android launcher.
- `portal-source.png`: Polished Sunset Landscape Window Icon-2.png; portal/iPhone Home Screen and browser favicons.

Regenerate packaged sizes with `python3 scripts/build_icons.py` (Pillow required). Preserve the approved artwork; do not regenerate it. The current exports retain the original backgrounds and margins. Web manifest icons use `purpose: any`, not `maskable`, because the artwork has a baked-in rounded tile. Android provides both density-specific and adaptive launcher resources. Preview launcher masks on a target tablet before release.

Both the registry and public website serve the web assets. `/site.webmanifest` opens `/portal`; the public site and portal are separate origins, so install the shortcut from the actual registry portal for household management. Existing iPhone shortcuts may need to be removed and re-added to refresh their cached artwork/name.
