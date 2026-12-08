#!/usr/bin/env python3
"""
Rebuild the render-status index from job manifests and render outputs.

Scans jobs/*.json and out/*.manifest.json (when present) and writes a
single JSON index: which jobs exist, which have renders, and each
render's duration/size/SHA-256. Read by the gateway/Pages index layer.
Deterministic; no network. Attribution: CM.
"""

import argparse
import glob
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="render-status.json")
    args = ap.parse_args()
    jobs = {}
    for p in sorted(glob.glob("jobs/*.json")):
        j = json.load(open(p))
        jobs[j["job_id"]] = {"job_file": p, "rendered": False}
    for p in sorted(glob.glob("out/*.manifest.json")):
        m = json.load(open(p))
        entry = jobs.setdefault(m["job_id"], {"job_file": None})
        entry.update({"rendered": True,
                      "duration_sec": m["output"]["duration_sec"],
                      "size_bytes": m["output"]["size_bytes"],
                      "sha256": m["output"]["sha256"]})
    with open(args.out, "w") as f:
        json.dump({"jobs": jobs}, f, indent=2, sort_keys=True)
    print(json.dumps({"indexed_jobs": len(jobs)}))


if __name__ == "__main__":
    main()
