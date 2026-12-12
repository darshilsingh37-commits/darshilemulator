# LiteDroid

Lightweight Android 14 emulator launcher, sideloader, and multi-window controller for Windows.

## Features
- Tuned AOSP Android 14 (`google_apis/x86_64`) launch flags (`WHPX`, `-gpu host`, multi-core, Quick Boot snapshots, `-no-boot-anim`)
- Supports both `x86_64` and `arm64-v8a` apps/games
- Sideload `.apk`, `.apkm`, `.xapk`, `.apks`, and `.zip` split-APK bundles (including OBB copy)
- Headless + `scrcpy` mirror mode and per-app desktop windows (`scrcpy --new-display --start-app`) with UHID gamepad support
- One-click freeform multi-window, fast animation scale, and non-essential package de-bloat

## Usage
Run `Launch_LiteDroid.bat` or `python litedroid.py`.
