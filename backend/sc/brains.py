"""Who reads the transcript and picks the moments. Supports direct Gemini API via
GEMINI_API_KEY for headless cloud runners (GitHub Actions), plus local CLI backends."""

import base64
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import urllib.error
from pathlib import Path

from .common import Problem

ORDER = ("gemini_api", "claude", "codex", "gemini", "opencode")

HOST_HINTS = {
    "claude": ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"),
    "codex": ("CODEX_SANDBOX", "CODEX_MANAGED_BY_NPM", "CODEX_HOME"),
    "gemini": ("GEMINI_CLI",),
    "opencode": ("OPENCODE", "OPENCODE_BIN_PATH"),
}

TIMEOUT = 900


class NeedAgent(Exception):
    def __init__(self, waiting):
        super().__init__(f"{len(waiting)} part(s) waiting for answers")
        self.waiting = waiting


class SignedOut(Problem):
    pass


def choose(wanted="auto"):
    if wanted and wanted != "auto":
        if wanted == "gemini_api":
            if not os.environ.get("GEMINI_API_KEY"):
                raise Problem("--brain gemini_api requires GEMINI_API_KEY in environment.")
            return wanted
        if wanted != "agent" and not shutil.which(wanted):
            raise Problem(f"--brain {wanted}: '{wanted}' is not installed or on PATH.")
        return wanted
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini_api"
    for name, hints in HOST_HINTS.items():
        if any(os.environ.get(h) for h in hints) and shutil.which(name):
            return name
    for name in ("claude", "codex", "gemini", "opencode"):
        if shutil.which(name):
            return name
    return "agent"


def _child_env():
    env = dict(os.environ)
    for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(key, None)
    env["NO_COLOR"] = "1"
    return env


def _call(cmd, stdin_text=None, cwd=None):
    exe = shutil.which(cmd[0]) or cmd[0]
    try:
        proc = subprocess.run([exe, *cmd[1:]], input=stdin_text, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=TIMEOUT,
                              env=_child_env(), cwd=cwd)
    except subprocess.TimeoutExpired as exc:
        raise Problem(f"{cmd[0]} did not answer within {TIMEOUT // 60} min") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        text = " | ".join(detail[-4:])[:400]
        low = text.lower()
        if any(k in low for k in ("authenticate", "login", "log in", "oauth", "unauthorized",
                                  "api key", "credentials", "not logged")):
            raise SignedOut(f"the {cmd[0]} CLI is not signed in ({text[:160]}).")
        raise Problem(f"{cmd[0]} failed: " + text)
    return proc.stdout


def _ask_gemini_api(prompt, model=None, images=None):
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise Problem("GEMINI_API_KEY is not set")
    mdl = model or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}, *([{"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(img).decode("ascii")}} for img in (images or [])])]}],
        "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        parts = candidates[0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:300]
        raise Problem(f"Gemini API HTTP {exc.code}: {err_body}") from exc
    except Exception as exc:
        raise Problem(f"Gemini API request failed: {exc}") from exc


def ask(brain, prompt, model=None, scratch: Path = None, images=None):
    scratch = scratch or Path(tempfile.gettempdir())
    if brain == "gemini_api":
        return _ask_gemini_api(prompt, model, images=images)
    if brain == "claude":
        return _call(["claude", "-p", *(["--model", model] if model else [])], prompt)
    if brain == "codex":
        out = scratch / f"codex_reply_{os.getpid()}_{id(prompt)}.txt"
        _call(["codex", "exec", "--skip-git-repo-check", "--sandbox", "read-only",
               "--color", "never", "--output-last-message", str(out),
               *(["-m", model] if model else []), "-"], prompt, cwd=str(scratch))
        try:
            return out.read_text(encoding="utf-8")
        finally:
            out.unlink(missing_ok=True)
    if brain == "gemini":
        return _call(["gemini", *(["-m", model] if model else []), "-p",
                      "Follow the instructions in the text above and reply with only the JSON array"],
                     prompt, cwd=str(scratch))
    if brain == "opencode":
        task = scratch / f"opencode_task_{os.getpid()}_{id(prompt)}.txt"
        task.write_text(prompt, encoding="utf-8")
        try:
            return _call(["opencode", "run", *(["-m", model] if model else []),
                          f"Read the file {task} and do exactly what it asks. "
                          f"Reply with only the JSON array it asks for"], cwd=str(scratch))
        finally:
            task.unlink(missing_ok=True)
    raise Problem(f"unknown brain '{brain}'")
