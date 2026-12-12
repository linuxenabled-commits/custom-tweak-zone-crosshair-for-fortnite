"""Optional: send reticle shots to the project, signed in with GitHub.

Nothing here runs unless the user opens Tools > Contribute and agrees. What is
sent: the GitHub name (from the sign-in), the Tweak Zone percentage, the stick
sensitivity, the reticle name and the picked pictures. It is posted as a public
issue on the project's GitHub repository, where the owner reviews it.

Owner setup: see docs/OWNER_SETUP.md (a free GitHub App, then paste its Client
ID into CLIENT_ID below or into settings.json under contribute.client_id).
"""
import base64
import ctypes
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from ctypes import wintypes

CLIENT_ID = "Iv23liXZWy8nNrEc5EQg"   # public id of the project's GitHub App (not a secret)
API = "https://api.github.com"
MAX_IMAGES = 3
MAX_IMAGE_BYTES = 400 * 1024
CHUNK = 52000             # characters of base64 per comment (limit is 65536)
DAILY_LIMIT = 5

APP_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(APP_DIR, "contrib_token.bin")
LOG_PATH = os.path.join(APP_DIR, "contrib_sent.json")


# ----------------------------------------------------- token, kept encrypted
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(data: bytes) -> bytes:
    """Encrypt for this Windows user (DPAPI)."""
    src, _keep = _blob(data)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("CryptProtectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def unprotect(data: bytes) -> bytes:
    src, _keep = _blob(data)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("CryptUnprotectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def save_token(token, login, path=TOKEN_PATH):
    raw = json.dumps({"token": token, "login": login}).encode()
    with open(path, "wb") as f:
        f.write(protect(raw))


def load_token(path=TOKEN_PATH):
    try:
        with open(path, "rb") as f:
            d = json.loads(unprotect(f.read()).decode())
        return d.get("token"), d.get("login")
    except Exception:
        return None, None


def forget_token(path=TOKEN_PATH):
    try:
        os.remove(path)
    except OSError:
        pass


# ------------------------------------------------------------ http helpers
def _req(url, data=None, token=None, method=None, form=False, timeout=15):
    headers = {"User-Agent": "ReticleOverlay-contribute", "Accept": "application/vnd.github+json"}
    body = None
    if data is not None:
        if form:
            body = urllib.parse.urlencode(data).encode()
            headers["Accept"] = "application/json"
        else:
            body = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    r = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.load(resp)


def client_id(cfg_value=""):
    return (cfg_value or CLIENT_ID).strip()


# ---------------------------------------------------------------- sign-in
def start_device_flow(cid):
    """Returns {user_code, verification_uri, device_code, interval, expires_in}."""
    return _req("https://github.com/login/device/code", {"client_id": cid}, form=True)


def poll_device_flow(cid, device_code):
    """One poll. Returns (token, error). error 'authorization_pending' = keep waiting."""
    d = _req("https://github.com/login/oauth/access_token",
             {"client_id": cid, "device_code": device_code,
              "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}, form=True)
    if d.get("access_token"):
        return d["access_token"], None
    return None, d.get("error", "unknown")


def whoami(token):
    return _req(API + "/user", token=token).get("login", "")


# ---------------------------------------------------------- build the post
def png_bytes(path):
    with open(path, "rb") as f:
        b = f.read()
    if not b.startswith(b"\x89PNG"):
        raise ValueError("not a png")
    return b


def validate_inputs(zone, sens, name, files):
    """Return an error text, or None when the form is fine."""
    try:
        zone = float(zone)
        sens = float(sens)
    except (TypeError, ValueError):
        return "Zone and sensitivity must be numbers."
    if not (0 <= zone <= 100):
        return "Tweak Zone must be between 0 and 100 %."
    if not (0.1 <= sens <= 10):
        return "Sensitivity must be between 0.1 and 10."
    if not name.strip():
        return "Type the reticle / weapon name."
    if not files:
        return "Pick at least one picture."
    if len(files) > MAX_IMAGES:
        return f"At most {MAX_IMAGES} pictures per send."
    for _p, _pt in files:
        if os.path.getsize(_p) > MAX_IMAGE_BYTES:
            return "One picture is too big."
    return None


def build_submission(zone, sens, name, files, version):
    """files: [(path, [x, y] or None)]. Returns (title, body, comments)."""
    meta = {"tweak_zone_percent": float(zone), "sensitivity": float(sens),
            "reticle": name.strip()[:60], "app_version": version,
            "images": [{"file": os.path.basename(p), "point": pt} for p, pt in files]}
    body = ("Reticle contribution (sent from the app).\n\n"
            f"- Reticle / weapon: **{meta['reticle']}**\n"
            f"- Tweak Zone: **{meta['tweak_zone_percent']:g} %**\n"
            f"- Sensitivity: **{meta['sensitivity']:g}**\n"
            f"- Pictures: {len(files)} (in the comments below)\n\n"
            "```json\n" + json.dumps(meta, indent=1) + "\n```\n")
    comments = []
    for p, _pt in files:
        b64 = base64.b64encode(png_bytes(p)).decode()
        parts = [b64[i:i + CHUNK] for i in range(0, len(b64), CHUNK)] or [""]
        for n, part in enumerate(parts, 1):
            comments.append(f"IMG {os.path.basename(p)} part {n}/{len(parts)}\n"
                            f"```\n{part}\n```")
    return f"Contribution: {meta['reticle']}", body, comments


def sent_today():
    try:
        with open(LOG_PATH, encoding="utf-8") as f:
            times = json.load(f)
    except Exception:
        times = []
    return [t for t in times if time.time() - t < 86400]


def note_sent():
    times = sent_today() + [time.time()]
    with open(LOG_PATH, "w", encoding="utf-8") as f:
        json.dump(times, f)


def submit(repo, token, title, body, comments):
    """Post the issue and its comments. Raises on failure. Returns the issue URL."""
    if len(sent_today()) >= DAILY_LIMIT:
        raise RuntimeError("Daily limit reached. Try again tomorrow.")
    issue = _req(f"{API}/repos/{repo}/issues", {"title": title, "body": body}, token=token)
    for c in comments:
        _req(f"{API}/repos/{repo}/issues/{issue['number']}/comments", {"body": c}, token=token)
    note_sent()
    return issue.get("html_url", "")


def explain_error(exc):
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 401:
            return "Your GitHub sign-in expired. Sign in again."
        if exc.code in (403, 429):
            return "GitHub is limiting requests. Try again later."
        if exc.code == 404:
            return "The project's repository or app is not set up for this yet."
        return f"GitHub answered {exc.code}."
    return f"Could not reach GitHub ({type(exc).__name__})."
