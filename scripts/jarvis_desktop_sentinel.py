"""
scripts/jarvis_desktop_sentinel.py
==================================
Background Windows Desktop Sentinel for Conway Jarvis v2.
Listens on the default microphone via sounddevice + numpy using an adaptive
impulsive double-clap detector (noise-floor + crest-factor gated).

When 2 crisp claps are detected on the Desktop:
1. Checks http://127.0.0.1:8799/api/jarvis/ui-state (skips if Jarvis is SPEAKING/LISTENING/THINKING).
2. Sends POST http://127.0.0.1:8799/api/jarvis/wake.
3. Focuses any existing "Conway Jarvis" window via Win32 ctypes, or opens
   Microsoft Edge / Chrome in clean fullscreen App mode (?wake=clap).
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Callable, Optional
import urllib.request
import webbrowser

import numpy as np  # type: ignore[import-not-found]

REPO_ROOT = Path(__file__).resolve().parent.parent
JARVIS_URL = os.getenv("CONWAY_JARVIS_HUD_URL", "http://127.0.0.1:8799").rstrip("/")
PID_FILE = REPO_ROOT / "data" / "jarvis_sentinel.pid"


class ClapDetectorState:
    """Adaptive crest-ratio + peak double-clap state machine (hardware-independent for tests)."""

    def __init__(
        self,
        min_peak: float = 0.22,
        rms_multiplier: float = 3.2,
        min_crest_ratio: float = 4.0,
        min_gap_sec: float = 0.16,
        max_gap_sec: float = 0.85,
        debounce_sec: float = 0.13,
        cooldown_sec: float = 4.5,
    ) -> None:
        self.min_peak = float(min_peak)
        self.rms_multiplier = float(rms_multiplier)
        self.min_crest_ratio = float(min_crest_ratio)
        self.min_gap_sec = float(min_gap_sec)
        self.max_gap_sec = float(max_gap_sec)
        self.debounce_sec = float(debounce_sec)
        self.cooldown_sec = float(cooldown_sec)

        self.noise_floor = 0.015
        self.first_clap_ts = 0.0
        self.last_peak_ts = 0.0
        self.cooldown_until_ts = 0.0

    def process_block(self, samples: np.ndarray, now_ts: Optional[float] = None) -> str:
        """Analyze one mono float32 audio block. Returns '', 'first_clap', or 'double_clap'."""
        now = time.monotonic() if now_ts is None else float(now_ts)
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return ""

        peak = float(np.max(np.abs(arr)))
        rms = float(np.sqrt(np.mean(arr * arr)))

        # Adapt ambient noise floor slowly when not peaking
        if peak < self.min_peak:
            self.noise_floor = 0.92 * self.noise_floor + 0.08 * rms

        if self.first_clap_ts > 0.0 and (now - self.first_clap_ts) > self.max_gap_sec:
            self.first_clap_ts = 0.0

        if now < self.cooldown_until_ts or (now - self.last_peak_ts) < self.debounce_sec:
            return ""

        crest = peak / max(rms, 1e-4)
        dyn_threshold = max(self.min_peak, self.noise_floor * self.rms_multiplier)
        if peak >= dyn_threshold and crest >= self.min_crest_ratio:
            self.last_peak_ts = now
            if self.first_clap_ts > 0.0 and self.min_gap_sec <= (now - self.first_clap_ts) <= self.max_gap_sec:
                self.first_clap_ts = 0.0
                self.cooldown_until_ts = now + self.cooldown_sec
                return "double_clap"
            self.first_clap_ts = now
            return "first_clap"
        return ""


def _http_json(url: str, payload: Optional[dict] = None, timeout: float = 2.0) -> Optional[dict]:
    try:
        if payload is None:
            req = urllib.request.Request(url, headers={"User-Agent": "ConwayJarvisSentinel/2.0"})
        else:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "ConwayJarvisSentinel/2.0"},
                method="POST",
            )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception:
        return None
    return None


def find_and_focus_jarvis_window(title_substr: str = "Conway Jarvis") -> bool:
    """Bring an already-open Conway Jarvis window to foreground/fullscreen on Windows."""
    if os.name != "nt":
        return False
    try:
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        matched: list[int] = []
        enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def _cb(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if title_substr.lower() in buf.value.lower():
                    matched.append(hwnd)
                    return False
            return True

        user32.EnumWindows(enum_proc(_cb), 0)
        if not matched:
            return False
        hwnd = matched[0]
        sw_restore = 9
        sw_show_maximized = 3
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, sw_restore)
        user32.ShowWindow(hwnd, sw_show_maximized)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _find_app_browser() -> Optional[Path]:
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def open_or_focus_hologram(base_url: str = JARVIS_URL) -> None:
    """Focus existing Hologram window or spawn fullscreen App mode window with isolated HUD profile."""
    if find_and_focus_jarvis_window("Conway Jarvis"):
        return
    wake_url = f"{base_url.rstrip('/')}/?wake=clap"
    profile_dir = REPO_ROOT / "data" / "jarvis_hud_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    browser = _find_app_browser()
    if browser:
        try:
            subprocess.Popen([
                str(browser),
                f"--user-data-dir={profile_dir}",
                f"--app={wake_url}",
                "--start-fullscreen",
                "--no-first-run",
                "--no-default-browser-check",
            ])
            return
        except Exception:
            pass
    webbrowser.open(wake_url)


def trigger_desktop_wake(
    base_url: str = JARVIS_URL,
    http_fn: Callable[[str, Optional[dict]], Optional[dict]] = _http_json,
    opener_fn: Callable[[str], None] = open_or_focus_hologram,
) -> bool:
    """Check Jarvis UI state, skip if busy speaking/listening, else wake + focus HUD."""
    ui = http_fn(f"{base_url.rstrip('/')}/api/jarvis/ui-state", None) or {}
    if str(ui.get("state") or "STANDBY").upper() in ("SPEAKING", "LISTENING", "THINKING", "WAKING"):
        return False
    http_fn(f"{base_url.rstrip('/')}/api/jarvis/wake", {"reason": "desktop_clap"})
    opener_fn(base_url)
    return True


def _acquire_pid_lock(pid_file: Path = PID_FILE) -> bool:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    if pid_file.exists():
        try:
            old_pid = int(pid_file.read_text(encoding="utf-8").strip())
            if old_pid > 0 and old_pid != os.getpid():
                os.kill(old_pid, 0)
                return False
        except Exception:
            pass
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    return True


def main() -> None:
    """Run continuous low-CPU desktop 2-clap listener until interrupted."""
    if not _acquire_pid_lock(PID_FILE):
        print("[Conway Jarvis Sentinel] Outra instância do sentinela já está rodando.", flush=True)
        return

    try:
        import sounddevice as sd  # type: ignore[import-not-found]
    except ImportError:
        print("[Conway Jarvis Sentinel] sounddevice ausente; instale com pip install sounddevice.", file=sys.stderr)
        return

    detector = ClapDetectorState()
    last_hb = 0.0
    print("[Conway Jarvis Sentinel] Ouvindo 2 palmas na Área de Trabalho (100% local)...", flush=True)

    def _callback(indata, _frames, _time_info, _status) -> None:
        if indata is None:
            return
        mono = indata[:, 0] if indata.ndim > 1 else indata
        ev = detector.process_block(mono)
        if ev == "double_clap":
            print("[Conway Jarvis Sentinel] 👏👏 2 palmas detectadas! Despertando Holograma...", flush=True)
            trigger_desktop_wake(JARVIS_URL)

    try:
        with sd.InputStream(channels=1, samplerate=16000, blocksize=512, dtype="float32", callback=_callback):
            while True:
                now = time.time()
                if (now - last_hb) >= 3.0:
                    _http_json(f"{JARVIS_URL}/api/jarvis/sentinel-heartbeat", {"pid": os.getpid()})
                    last_hb = now
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            PID_FILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()

