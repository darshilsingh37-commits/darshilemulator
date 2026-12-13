"""Backend helpers for LiteDroid: SDK tool discovery, emulator control, sideloading, and tuning."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

DEFAULT_AVD_NAME = "LiteDroid_14"

# Non-essential packages safe to disable on google_apis images for sideload-only usage.
# Keeps WebView, PackageInstaller, PermissionController, MediaProvider, and libndk_translation intact.
BLOAT_PACKAGES = (
    "com.android.chrome",
    "com.google.android.youtube",
    "com.google.android.apps.maps",
    "com.google.android.gm",
    "com.google.android.apps.photos",
    "com.google.android.apps.docs",
    "com.google.android.videos",
    "com.google.android.apps.youtube.music",
    "com.google.android.calendar",
    "com.google.android.contacts",
    "com.google.android.deskclock",
    "com.google.android.dialer",
    "com.google.android.apps.messaging",
    "com.google.android.googlequicksearchbox",
    "com.android.vending",
    "com.google.android.gms.supervision",
    "com.google.android.feedback",
    "com.google.android.printservice.recommendation",
    "com.android.bips",
    "com.android.wallpaper.livepicker",
)


@dataclass(frozen=True)
class ToolPaths:
    """Resolved executable paths for Android SDK and scrcpy utilities."""

    sdk_root: Path
    emulator: Path | None
    adb: Path | None
    scrcpy: Path | None


def _find_first_existing(candidates: list[Path]) -> Path | None:
    """Return the first existing file from a candidate list."""
    for path in candidates:
        if path.is_file():
            return path
    return None


def discover_tools() -> ToolPaths:
    """Locate Android SDK root, emulator.exe, adb.exe, and scrcpy.exe."""
    local_app = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    sdk_root = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or (local_app / "Android" / "Sdk"))

    emulator_candidates = [sdk_root / "emulator" / "emulator.exe"]
    if found := shutil.which("emulator"):
        emulator_candidates.append(Path(found))

    adb_candidates = [sdk_root / "platform-tools" / "adb.exe"]
    if found := shutil.which("adb"):
        adb_candidates.append(Path(found))

    scrcpy_candidates: list[Path] = []
    if found := shutil.which("scrcpy"):
        scrcpy_candidates.append(Path(found))
    winget_root = local_app / "Microsoft" / "WinGet" / "Packages"
    if winget_root.is_dir():
        scrcpy_candidates.extend(winget_root.glob("Genymobile.scrcpy*/*/scrcpy.exe"))
        scrcpy_candidates.extend(winget_root.glob("Genymobile.scrcpy*/scrcpy.exe"))

    return ToolPaths(
        sdk_root=sdk_root,
        emulator=_find_first_existing(emulator_candidates),
        adb=_find_first_existing(adb_candidates),
        scrcpy=_find_first_existing(scrcpy_candidates),
    )


def _creation_flags() -> int:
    """Hide console windows for background CLI subprocesses on Windows."""
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_cmd(args: list[str], timeout: int = 30) -> tuple[int, str]:
    """Run a command synchronously and return (returncode, combined_output)."""
    proc = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_creation_flags(),
    )
    return proc.returncode, proc.stdout.strip()


def get_running_emulator_serial(adb: Path) -> str | None:
    """Return the first online emulator ADB serial (e.g., emulator-5554), or None."""
    rc, out = run_cmd([str(adb), "devices"], timeout=10)
    if rc != 0:
        return None
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[0].startswith("emulator-") and parts[1] == "device":
            return parts[0]
    return None


def is_boot_completed(adb: Path, serial: str) -> bool:
    """Check Android sys.boot_completed property for a running emulator."""
    rc, out = run_cmd([str(adb), "-s", serial, "shell", "getprop", "sys.boot_completed"], timeout=10)
    return rc == 0 and out.strip() == "1"


def _emulator_audio_env(headless: bool) -> dict[str, str]:
    """Configure QEMU audio env vars to prevent 44.1kHz resampling and 10ms buffer distortion."""
    env = os.environ.copy()
    if headless:
        # Timer-based virtual audio device keeps Android audio HAL active for clean scrcpy capture
        # without QEMU DirectSound playing distorted audio in the background.
        env["QEMU_AUDIO_DRV"] = "none"
    else:
        env["QEMU_AUDIO_DRV"] = "dsound"
        env["QEMU_AUDIO_DAC_FIXED_FREQ"] = "48000"
        env["QEMU_AUDIO_ADC_FIXED_FREQ"] = "48000"
        env["QEMU_DSOUND_LATENCY_MILLIS"] = "40"
        env["QEMU_DSOUND_BUFSIZE_OUT"] = "32768"
        env["QEMU_DSOUND_BUFSIZE_IN"] = "32768"
        env["QEMU_AUDIO_TIMER_PERIOD"] = "200"
    return env


def start_emulator(
    tools: ToolPaths,
    avd_name: str = DEFAULT_AVD_NAME,
    headless: bool = False,
    cold_boot: bool = False,
    memory_mb: int = 8192,
    cores: int = 8,
) -> subprocess.Popen[str]:
    """Launch the AVD with hardware GPU, multi-core, fixed audio, and low-overhead flags."""
    if not tools.emulator:
        raise FileNotFoundError("Android emulator executable not found.")

    cmd = [
        str(tools.emulator),
        "-avd",
        avd_name,
        "-gpu",
        "host",
        "-cores",
        str(cores),
        "-memory",
        str(memory_mb),
        "-no-boot-anim",
        "-no-metrics",
        "-netfast",
    ]
    if headless:
        cmd.append("-no-window")
    if cold_boot:
        cmd.append("-no-snapshot-load")

    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        env=_emulator_audio_env(headless),
        creationflags=_creation_flags(),
    )


def stop_emulator(adb: Path, serial: str) -> tuple[int, str]:
    """Gracefully shut down the running emulator via ADB."""
    return run_cmd([str(adb), "-s", serial, "emu", "kill"], timeout=15)


def launch_scrcpy(
    tools: ToolPaths,
    serial: str,
    package: str | None = None,
    resolution: str = "1280x720/240",
    max_fps: int = 60,
    video_bit_rate: str = "20M",
    gamepad_uhid: bool = True,
    new_display: bool = False,
    force_horizontal: bool = True,
    forward_audio: bool = True,
) -> subprocess.Popen[str]:
    """Launch scrcpy with Direct3D rendering, high-bitrate smooth video, and uncompressed PCM audio."""
    if not tools.scrcpy:
        raise FileNotFoundError("scrcpy.exe not found.")

    cmd = [
        str(tools.scrcpy),
        "-s",
        serial,
        "--max-fps",
        str(max_fps),
        "--video-bit-rate",
        video_bit_rate,
        "--render-driver=direct3d",
        "--stay-awake",
    ]
    if forward_audio:
        cmd.extend(["--audio-codec=raw", "--audio-buffer=80"])
    else:
        cmd.append("--no-audio")
    if force_horizontal:
        cmd.append("--display-orientation=0")
    if gamepad_uhid:
        cmd.append("--gamepad=uhid")
    if new_display:
        cmd.append(f"--new-display={resolution}" if resolution else "--new-display")
    if package:
        cmd.extend(["--start-app", f"+{package}", "--window-title", f"LiteDroid - {package}"])
    else:
        cmd.extend(["--window-title", "LiteDroid"])

    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        creationflags=_creation_flags(),
    )


def list_packages(adb: Path, serial: str, include_system: bool = False) -> list[str]:
    """Return sorted package names installed on the emulator."""
    flag = [] if include_system else ["-3"]
    rc, out = run_cmd([str(adb), "-s", serial, "shell", "pm", "list", "packages", *flag], timeout=15)
    if rc != 0:
        return []
    pkgs = [line.removeprefix("package:").strip() for line in out.splitlines() if line.startswith("package:")]
    return sorted(pkgs)


def launch_app_in_emulator(adb: Path, serial: str, package: str) -> tuple[int, str]:
    """Launch an installed app inside the emulator's main display."""
    return run_cmd(
        [str(adb), "-s", serial, "shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1"],
        timeout=15,
    )


def install_package_file(
    adb: Path,
    serial: str,
    file_path: Path,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[bool, str]:
    """Install a standalone .apk or split bundle (.apkm / .xapk / .zip) via ADB."""
    suffix = file_path.suffix.lower()
    if suffix == ".apk":
        rc, out = run_cmd([str(adb), "-s", serial, "install", "-r", "-g", str(file_path)], timeout=300)
        return rc == 0, out

    if suffix in {".apkm", ".xapk", ".zip", ".apks"}:
        with tempfile.TemporaryDirectory(prefix="litedroid_apk_") as tmp:
            tmp_dir = Path(tmp)
            with zipfile.ZipFile(file_path, "r") as zf:
                zf.extractall(tmp_dir)

            apk_files = sorted(tmp_dir.rglob("*.apk"))
            if not apk_files:
                return False, f"No .apk files found inside {file_path.name}"

            if log_cb:
                log_cb(f"Installing {len(apk_files)} split APK(s) from {file_path.name}...")
            rc, out = run_cmd(
                [str(adb), "-s", serial, "install-multiple", "-r", "-g", *[str(p) for p in apk_files]],
                timeout=300,
            )
            if rc != 0:
                return False, out

            # Push OBB assets if bundled inside an .xapk archive
            obb_dir = tmp_dir / "Android" / "obb"
            if obb_dir.is_dir():
                for pkg_obb in obb_dir.iterdir():
                    if pkg_obb.is_dir():
                        if log_cb:
                            log_cb(f"Copying OBB data for {pkg_obb.name}...")
                        run_cmd([str(adb), "-s", serial, "push", str(pkg_obb), "/sdcard/Android/obb/"], timeout=300)
            return True, out

    return False, f"Unsupported package format: {file_path.suffix}"


def apply_landscape_lock(adb: Path, serial: str, enabled: bool = True) -> list[str]:
    """Force Android WindowManager to stay horizontal and ignore portrait orientation requests."""
    if enabled:
        cmds = [
            ["shell", "settings", "put", "system", "accelerometer_rotation", "0"],
            ["shell", "settings", "put", "system", "user_rotation", "0"],
            ["shell", "wm", "user-rotation", "lock", "0"],
            ["shell", "wm", "fixed-to-user-rotation", "enabled"],
            ["shell", "wm", "set-ignore-orientation-request", "true"],
            ["shell", "wm", "set-letterbox-style", "--backgroundType", "app_color_background", "--cornerRadius", "12"],
        ]
    else:
        cmds = [
            ["shell", "wm", "set-ignore-orientation-request", "false"],
            ["shell", "wm", "fixed-to-user-rotation", "disabled"],
            ["shell", "wm", "user-rotation", "free"],
            ["shell", "settings", "put", "system", "accelerometer_rotation", "1"],
        ]

    errors: list[str] = []
    for args in cmds:
        rc, out = run_cmd([str(adb), "-s", serial, *args], timeout=10)
        if rc != 0:
            errors.append(f"{' '.join(args)}: {out}")
    return errors


def apply_performance_and_debloat(
    adb: Path,
    serial: str,
    log_cb: Callable[[str], None] | None = None,
    force_horizontal: bool = True,
) -> tuple[int, int]:
    """Apply smooth animations, freeform multi-window flags, landscape lock, and de-bloat."""
    settings_cmds = [
        ("global", "window_animation_scale", "0.5"),
        ("global", "transition_animation_scale", "0.5"),
        ("global", "animator_duration_scale", "0.5"),
        ("global", "enable_freeform_support", "1"),
        ("global", "force_resizable_activities", "1"),
        ("global", "enable_non_resizable_multi_window", "1"),
        ("global", "verifier_verify_adb_installs", "0"),
        ("secure", "install_non_market_apps", "1"),
    ]
    for namespace, key, val in settings_cmds:
        run_cmd([str(adb), "-s", serial, "shell", "settings", "put", namespace, key, val], timeout=10)

    errs = apply_landscape_lock(adb, serial, enabled=force_horizontal)
    if errs and log_cb:
        for err in errs:
            log_cb(f"Orientation warning: {err}")

    disabled = 0
    for pkg in BLOAT_PACKAGES:
        rc, out = run_cmd([str(adb), "-s", serial, "shell", "pm", "disable-user", "--user", "0", pkg], timeout=10)
        if rc == 0 and "disabled" in out.lower():
            disabled += 1
            if log_cb:
                log_cb(f"Disabled bloat package: {pkg}")
    return len(settings_cmds), disabled
