import os
import signal
import subprocess
import time
from pathlib import Path


XDG_RUNTIME_DIR = "/run/user/0"
PULSE_RUNTIME_PATH = "/run/user/0/pulse"
PULSE_PID_PATH = Path(PULSE_RUNTIME_PATH) / "pid"
JACK_SINK_HINTS = ("Headphones", "bcm2835", "analog", "alsa_output.platform-bcm2835")


def pulse_env() -> dict[str, str]:
    env = os.environ.copy()
    env["XDG_RUNTIME_DIR"] = XDG_RUNTIME_DIR
    env["PULSE_RUNTIME_PATH"] = PULSE_RUNTIME_PATH
    env["PULSE_LATENCY_MSEC"] = "250"
    env.setdefault("HOME", "/root")
    env.pop("PULSE_SERVER", None)
    return env


def _run(*args: str, timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        env=pulse_env(),
    )


def _our_pulse_pid() -> int | None:
    try:
        pid = int(PULSE_PID_PATH.read_text().strip())
    except (OSError, ValueError):
        return None
    if Path(f"/proc/{pid}").exists():
        return pid
    return None


def _pulse_pids() -> list[int]:
    result = subprocess.run(
        ["pgrep", "-x", "pulseaudio"],
        capture_output=True,
        text=True,
        check=False,
    )
    pids: list[int] = []
    for raw in result.stdout.split():
        try:
            pids.append(int(raw))
        except ValueError:
            continue
    return pids


def _kill_stray_pulse() -> bool:
    our = _our_pulse_pid()
    killed = False
    for pid in _pulse_pids():
        if our is not None and pid == our:
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            killed = True
        except OSError:
            pass
    if not killed:
        return False
    time.sleep(0.5)
    our = _our_pulse_pid()
    for pid in _pulse_pids():
        if our is not None and pid == our:
            continue
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    time.sleep(0.3)
    return True


def _module_rows() -> list[tuple[str, str, str]]:
    rows = []
    for line in (_run("pactl", "list", "short", "modules").stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        idx, name = parts[0], parts[1]
        args = parts[2] if len(parts) > 2 else ""
        rows.append((idx, name, args))
    return rows


def _disable_idle_suspend() -> None:
    for idx, name, _args in _module_rows():
        if name == "module-suspend-on-idle":
            _run("pactl", "unload-module", idx)


def _list_sinks() -> list[str]:
    sinks: list[str] = []
    for line in (_run("pactl", "list", "short", "sinks").stdout or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            sinks.append(parts[1])
    return sinks


def select_jack_sink() -> str:
    sinks = _list_sinks()
    if not sinks:
        return "Pulse sink не найден."
    chosen = None
    for sink in sinks:
        low = sink.lower()
        if any(hint.lower() in low for hint in JACK_SINK_HINTS):
            chosen = sink
            break
    if chosen is None:
        for sink in sinks:
            if "hdmi" not in sink.lower():
                chosen = sink
                break
    if chosen is None:
        chosen = sinks[0]
    result = _run("pactl", "set-default-sink", chosen)
    if result.returncode != 0:
        err = ((result.stdout or "") + (result.stderr or "")).strip()
        return f"Не удалось выбрать sink {chosen}: {err or 'unknown'}"
    _run("pactl", "set-sink-mute", chosen, "0")
    move_playing_streams(chosen)
    return f"Default sink: {chosen}"


def move_playing_streams(sink_name: str) -> str:
    result = _run("pactl", "list", "short", "sink-inputs")
    moved = 0
    for line in (result.stdout or "").splitlines():
        parts = line.split()
        if not parts:
            continue
        mv = _run("pactl", "move-sink-input", parts[0], sink_name)
        if mv.returncode == 0:
            moved += 1
    if moved:
        return f"Перекинул {moved} поток(а) на {sink_name}"
    return ""


def ensure_audio_stack() -> None:
    os.makedirs(PULSE_RUNTIME_PATH, mode=0o700, exist_ok=True)
    _kill_stray_pulse()
    check = _run("pulseaudio", "--check")
    if check.returncode != 0:
        _run("pulseaudio", "--start", "--exit-idle-time=-1", "--disallow-exit=false")
        time.sleep(1)
    _disable_idle_suspend()
    select_jack_sink()


def connected_device_name() -> str:
    return "3.5mm Jack"


def list_paired_devices() -> list:
    return []


def connect_device(mac: str) -> tuple[bool, str]:
    ensure_audio_stack()
    return False, "Bluetooth удалён. Звук идёт на 3.5mm jack."


def disconnect_device(mac: str) -> tuple[bool, str]:
    return False, "Bluetooth удалён."


def is_bluetooth_powered() -> bool:
    return False


def set_bluetooth_power(power_on: bool) -> tuple[bool, str]:
    return False, "Bluetooth удалён."
