#!/usr/bin/env python3
"""
Fetch a render job's inputs from cloud sources (DESIGN.md S5.2).

- claim_video segments: the source meeting video stays at its cloud URL
  (Archive.org / Granicus); render_clip.py streams the segment with
  ffmpeg's remote seek, so nothing is downloaded whole.
- proof_doc segments whose "pdf" is an http(s) URL: downloaded into
  bundle/<job_id>/, SHA-1 taken at fetch time, and the job manifest is
  rewritten in place to point at the bundled file.
- proof_doc segments whose "pdf" is a local path: existence-checked.

Attribution: CM.
"""

import argparse
import hashlib
import json
import os
import urllib.request


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    args = ap.parse_args()
    job = json.load(open(args.job))
    bundle = os.path.join("bundle", job["job_id"])
    changed = False
    for seg in job["segments"]:
        if seg["type"] == "proof_doc":
            src = seg["pdf"]
            if src.startswith("http://") or src.startswith("https://"):
                os.makedirs(bundle, exist_ok=True)
                dest = os.path.join(bundle, os.path.basename(
                    src.split("?")[0]) or "proof.pdf")
                req = urllib.request.Request(
                    src, headers={"User-Agent": "Mozilla/5.0 (pilot-render)"})
                with urllib.request.urlopen(req, timeout=300) as r, \
                        open(dest, "wb") as f:
                    f.write(r.read())
                seg["pdf"] = dest
                seg["fetched_sha1"] = sha1_of(dest)
                changed = True
            elif not os.path.exists(src):
                raise SystemExit(f"proof pdf not found: {src}")
    if changed:
        with open(args.job, "w") as f:
            json.dump(job, f, indent=2)
    print(json.dumps({"job_id": job["job_id"], "inputs_ready": True}))


if __name__ == "__main__":
    main()
