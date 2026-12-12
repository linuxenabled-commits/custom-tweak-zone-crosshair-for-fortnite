"""Background updater: run once a day by a Windows scheduled task (opt-in, Settings > Updates).

Looks for a newer release on GitHub and installs it, but only when the overlay and the app
are not running. It writes what it did to logs/updater.txt. Nothing else leaves the PC.
Use --dry-run to only look."""
import ctypes
import os
import sys
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)


def log(msg):
    try:
        os.makedirs(os.path.join(APP_DIR, "logs"), exist_ok=True)
        with open(os.path.join(APP_DIR, "logs", "updater.txt"), "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass
    print(msg)


def app_is_open():
    return bool(ctypes.windll.user32.FindWindowW(None, "Reticle Overlay"))


def main(dry=False):
    import reticle_app as app
    import reticle_overlay as eng
    cfg = eng.Config()
    u = cfg.data["updates"]
    if not u.get("background", False) and not dry:
        log("background updates are off; nothing to do")
        return 0
    repo = u["repo"] or eng.DEFAULT_REPO
    res, err = app.check_updates(repo)
    if err:
        log("check failed: " + str(err))
        return 1
    tag, _url, zurl = res
    if not app.newer(tag, eng.VERSION):
        log(f"up to date (v{eng.VERSION}, latest {tag})")
        return 0
    if dry:
        log(f"update available: {tag} (dry run, not installing)")
        return 0
    if app_is_open():
        log(f"{tag} is available, but the app is open; the app will offer it itself")
        return 0
    st = app.eng.STATUS_PATH
    try:
        if time.time() - os.path.getmtime(st) < 10:
            log(f"{tag} is available, but the overlay is running; trying again tomorrow")
            return 0
    except OSError:
        pass
    ok, msg = app.install_update(zurl)
    log(f"installed {tag}" if ok else f"install failed: {msg}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main("--dry-run" in sys.argv))
