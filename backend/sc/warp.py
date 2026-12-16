"""Free Cloudflare WARP proxy for yt-dlp on cloud hosts.

YouTube blocks most data-centre addresses ("confirm you're not a bot"). This downloads
wgcf (registers a free WARP account) and wireproxy (runs WARP as a local SOCKS5 proxy,
no root needed), so yt-dlp's requests leave through Cloudflare instead of the host.

On by default on Hugging Face Spaces (SPACE_ID is set), otherwise only with YTDLP_WARP=1.
YTDLP_WARP=0 turns it off. Any failure is logged and the app runs without the proxy.
"""

import json
import os
import platform
import subprocess
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

PORT = int(os.environ.get("WARP_SOCKS_PORT", "40000"))
HOME = Path(os.environ.get("WARP_DIR", "/tmp/warp"))
REPOS = {"wgcf": "ViRb3/wgcf", "wireproxy": "pufferffish/wireproxy"}

_ready = threading.Event()
_started = False


def wanted():
    flag = os.environ.get("YTDLP_WARP", "").strip()
    if flag:
        return flag not in ("0", "false", "no")
    return bool(os.environ.get("SPACE_ID"))


def proxy_url():
    """socks5 URL once WARP is up, else None (never blocks for long)."""
    if not _started:
        return None
    _ready.wait(timeout=90)
    return f"socks5://127.0.0.1:{PORT}" if _ready.is_set() else None


def _log(msg):
    print(f"[warp] {msg}", flush=True)


def _arch():
    m = platform.machine().lower()
    return "arm64" if m in ("aarch64", "arm64") else "amd64"


def _fetch(tool):
    """Download the latest linux release of a tool; returns the executable path."""
    dest = HOME / tool
    if dest.exists():
        return dest
    api = f"https://api.github.com/repos/{REPOS[tool]}/releases/latest"
    with urllib.request.urlopen(api, timeout=30) as r:
        assets = json.load(r)["assets"]
    arch = _arch()
    pick = next(a for a in assets
                if "linux" in a["name"] and arch in a["name"]
                and not a["name"].endswith((".sha256", ".sig", ".txt")))
    raw = HOME / pick["name"]
    urllib.request.urlretrieve(pick["browser_download_url"], raw)
    if raw.name.endswith(".tar.gz"):
        with tarfile.open(raw) as tf:
            member = next(m for m in tf.getmembers() if m.name.split("/")[-1] == tool)
            member.name = tool
            tf.extract(member, HOME)
        raw.unlink()
    else:
        raw.rename(dest)
    dest.chmod(0o755)
    return dest


def _setup():
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        wgcf = _fetch("wgcf")
        wireproxy = _fetch("wireproxy")
        profile = HOME / "wgcf-profile.conf"
        if not profile.exists():
            if not (HOME / "wgcf-account.toml").exists():
                subprocess.run([str(wgcf), "register", "--accept-tos"], cwd=HOME,
                               check=True, capture_output=True, timeout=60)
            subprocess.run([str(wgcf), "generate"], cwd=HOME,
                           check=True, capture_output=True, timeout=60)
        conf = HOME / "wireproxy.conf"
        conf.write_text(f"WGConfig = {profile}\n\n[Socks5]\nBindAddress = 127.0.0.1:{PORT}\n")
        proc = subprocess.Popen([str(wireproxy), "-c", str(conf)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        import socket
        for _ in range(30):
            if proc.poll() is not None:
                raise RuntimeError(f"wireproxy exited with code {proc.returncode}")
            try:
                socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
                _ready.set()
                _log(f"proxy ready on 127.0.0.1:{PORT}")
                return
            except OSError:
                time.sleep(1)
        raise RuntimeError("wireproxy did not open its port")
    except Exception as exc:  # noqa: BLE001 - the app must run without WARP
        _log(f"disabled, running without proxy: {exc}")


def start():
    """Start WARP in the background if wanted. Safe to call more than once."""
    global _started
    if _started or not wanted() or os.name == "nt":
        return
    _started = True
    threading.Thread(target=_setup, name="warp-setup", daemon=True).start()
