"""Resize approved artwork into install/browser assets; requires Pillow.

Run from any directory with: python3 scripts/build_icons.py
Approved source originals are retained; exports use the full-bleed dark-background edits.
"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
portal = Image.open(ROOT / 'assets/brand/portal-fullbleed.png').convert('RGB')
android = Image.open(ROOT / 'assets/brand/android-fullbleed.png').convert('RGB')
icons = ROOT / 'public/icons'
icons.mkdir(parents=True, exist_ok=True)
for name, artwork in [('portal', portal), ('android', android)]:
    for size in (32, 180, 192, 512):
        artwork.resize((size, size), Image.Resampling.LANCZOS).save(icons / f'{name}-{size}.png', optimize=True)
portal.save(icons / 'favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
android.save(icons / 'android-favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
for density, size in [('mdpi', 48), ('hdpi', 72), ('xhdpi', 96), ('xxhdpi', 144), ('xxxhdpi', 192)]:
    directory = ROOT / f'app/src/main/res/mipmap-{density}'
    directory.mkdir(parents=True, exist_ok=True)
    android.resize((size, size), Image.Resampling.LANCZOS).save(directory / 'ic_launcher.png', optimize=True)
# Adaptive foreground is full-bleed dark artwork; the launcher applies its own mask.
directory = ROOT / 'app/src/main/res/drawable-nodpi'
directory.mkdir(parents=True, exist_ok=True)
android.resize((432, 432), Image.Resampling.LANCZOS).save(directory / 'ic_launcher_foreground.png', optimize=True)
