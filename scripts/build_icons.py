"""Resize approved artwork into install/browser assets; requires Pillow.

Run from any directory with: python3 scripts/build_icons.py
Source artwork is preserved without cropping, recoloring, or regeneration.
"""
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
portal = Image.open(ROOT / 'assets/brand/portal-source.png').convert('RGB')
android = Image.open(ROOT / 'assets/brand/android-source.png').convert('RGB')
icons = ROOT / 'public/icons'
icons.mkdir(parents=True, exist_ok=True)
for size in (32, 180, 192, 512):
    portal.resize((size, size), Image.Resampling.LANCZOS).save(icons / f'portal-{size}.png', optimize=True)
portal.save(icons / 'favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
for density, size in [('mdpi', 48), ('hdpi', 72), ('xhdpi', 96), ('xxhdpi', 144), ('xxxhdpi', 192)]:
    directory = ROOT / f'app/src/main/res/mipmap-{density}'
    directory.mkdir(parents=True, exist_ok=True)
    android.resize((size, size), Image.Resampling.LANCZOS).save(directory / 'ic_launcher.png', optimize=True)
# Adaptive foreground uses the complete approved image, with artwork already inset.
directory = ROOT / 'app/src/main/res/drawable-nodpi'
directory.mkdir(parents=True, exist_ok=True)
android.resize((432, 432), Image.Resampling.LANCZOS).save(directory / 'ic_launcher_foreground.png', optimize=True)
