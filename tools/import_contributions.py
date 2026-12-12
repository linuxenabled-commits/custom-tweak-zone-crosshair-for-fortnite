"""Owner tool: turn approved contribution issues into test frames.

Review the issues on GitHub (label them `approved`), then run this from the
app folder:

    python tools/import_contributions.py --repo OWNER/NAME

It needs the GitHub CLI (`gh`, signed in). Pictures land in labeled_frames/ and
labels.json is extended, so `python run_tests.py` checks them from now on.
Commit the folder and publish a release to ship them in the next update.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_RE = re.compile(r"IMG (\S+) part (\d+)/(\d+)\s*```\s*([A-Za-z0-9+/=\s]*?)\s*```", re.S)
META_RE = re.compile(r"```json\s*(\{.*?\})\s*```", re.S)
SAFE = re.compile(r"[^A-Za-z0-9._-]")


def decode_issue(body, comments):
    """-> (meta dict, {filename: png bytes}). Raises ValueError on bad data."""
    m = META_RE.search(body or "")
    if not m:
        raise ValueError("no metadata")
    meta = json.loads(m.group(1))
    parts = {}
    for c in comments:
        for name, n, total, data in IMG_RE.findall(c):
            parts.setdefault(name, {})[int(n)] = (int(total), "".join(data.split()))
    images = {}
    for name, got in parts.items():
        total = next(iter(got.values()))[0]
        if sorted(got) != list(range(1, total + 1)):
            raise ValueError(f"{name}: missing parts")
        raw = base64.b64decode("".join(got[i][1] for i in range(1, total + 1)))
        if not raw.startswith(b"\x89PNG") or len(raw) > 600 * 1024:
            raise ValueError(f"{name}: not a small png")
        images[name] = raw
    return meta, images


def gh_json(args):
    out = subprocess.run(["gh"] + args, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    a = ap.parse_args()
    issues = gh_json(["issue", "list", "--repo", a.repo, "--label", "approved",
                      "--state", "all", "--limit", "100",
                      "--json", "number,body,author,labels"])
    lab_dir = os.path.join(ROOT, "labeled_frames")
    os.makedirs(lab_dir, exist_ok=True)
    lab_file = os.path.join(lab_dir, "labels.json")
    meta_file = os.path.join(lab_dir, "contributions.json")
    labels = json.load(open(lab_file)) if os.path.exists(lab_file) else {}
    metas = json.load(open(meta_file)) if os.path.exists(meta_file) else {}
    added = 0
    for it in issues:
        if any(l["name"] == "imported" for l in it["labels"]):
            continue
        try:
            comments = [c["body"] for c in gh_json(
                ["api", f"repos/{a.repo}/issues/{it['number']}/comments", "--paginate"])]
            meta, images = decode_issue(it["body"], comments)
        except Exception as exc:
            print(f"#{it['number']}: skipped ({exc})")
            continue
        user = SAFE.sub("", it["author"]["login"])
        points = {i["file"]: i["point"] for i in meta.get("images", [])}
        for name, raw in images.items():
            fn = f"c{it['number']}_{user}_{SAFE.sub('', name)}"
            with open(os.path.join(lab_dir, fn), "wb") as f:
                f.write(raw)
            labels[fn] = points.get(name)
            metas[fn] = {k: meta.get(k) for k in
                         ("tweak_zone_percent", "sensitivity", "reticle")}
            added += 1
        subprocess.run(["gh", "issue", "edit", str(it["number"]), "--repo", a.repo,
                        "--add-label", "imported"], check=False)
        print(f"#{it['number']} from {user}: {len(images)} picture(s)")
    json.dump(labels, open(lab_file, "w"), indent=0)
    json.dump(metas, open(meta_file, "w"), indent=1)
    print(f"{added} picture(s) added. Run: python run_tests.py")


if __name__ == "__main__":
    sys.exit(main())
