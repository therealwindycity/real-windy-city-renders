#!/usr/bin/env python3
"""
Tier-0 agenda trigger poll (Cheyenne Pilot, DESIGN.md S1 / SWITCH-ON.md).

Deterministic Granicus poll for the detectable bodies (City Council,
Public Services Committee, Finance Committee, Special Council via the
Council listing). Compares the live ViewPublisher event listing against
a local state file and prints a one-line JSON receipt:

    {"new_events": [...], "known_events": N, "polled_at": "..."}

No LLM, no inference. A non-empty new_events list is the stage-1 trigger:
the caller pulls the packet for each new event_id from Granicus and
itemizes it (stage 1), then builds the per-item dossier (stage 2).

State file: render/state/known_events.json (created on first run; the
first run seeds state and reports every listed event as known, so a
first run never false-fires on the whole calendar).

Coverage note (verified Dec 7, 2026): the listing page exposes the
upcoming-events window only - at the Dec 7 seed run it carried exactly
one event_id (1462, the Dec 8 Finance meeting); the Dec 7 PSC event
(1461) had already rolled off. Detection therefore fires when a NEW
event_id enters the upcoming window. With hourly polling and agendas
posting days ahead, the practical miss risk is low, but same-window
multi-event coverage is unverified - a stated gap, not a silent one.

Attribution: CM.
"""

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timezone

LISTING_URL = "https://cheyenne.granicus.com/ViewPublisher.php?view_id=5"
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "state", "known_events.json")


def fetch_listing():
    req = urllib.request.Request(
        LISTING_URL, headers={"User-Agent": "Mozilla/5.0 (pilot-trigger)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def parse_events(html):
    events = {}
    for m in re.finditer(r"event_id=(\d+)", html):
        events[m.group(1)] = True
    out = []
    for eid in sorted(events, key=int):
        out.append({"event_id": eid})
    return out


def main():
    try:
        html = fetch_listing()
    except Exception as e:  # network / site failure is a GAP, not silence
        print(json.dumps({"error": "listing_fetch_failed",
                          "detail": str(e)[:200]}))
        return 2
    live = parse_events(html)
    live_ids = {e["event_id"] for e in live}
    seeded = False
    known = set()
    if os.path.exists(STATE_PATH):
        known = set(json.load(open(STATE_PATH)).get("event_ids", []))
    else:
        seeded = True
    new = [e for e in live if e["event_id"] not in known]
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    with open(STATE_PATH, "w") as f:
        json.dump({"event_ids": sorted(live_ids, key=int),
                   "updated_at": datetime.now(timezone.utc).isoformat()}, f,
                  indent=1)
    print(json.dumps({
        "new_events": [] if seeded else new,
        "seeded_state": seeded,
        "known_events": len(live_ids),
        "polled_at": datetime.now(timezone.utc).isoformat(),
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
