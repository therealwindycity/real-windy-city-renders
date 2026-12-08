# Real Windy City — Claim → Proof → Return Render Pipeline

Renders Claim → Proof → Return clips for Cheyenne public meetings:
a speaker's recorded claim plays, the primary document is shown on
screen at 300 DPI with the cited passage highlighted and zoomed, and
the cut returns to the speaker. If the primary record is missing, the
render shows the gap itself — no substitute narration, no guessed
proof.

- **Renderer:** `scripts/render_clip.py` — one job manifest
  (`jobs/*.json`) per clip; emits the MP4 (audio normalized to
  −14 LUFS) plus a JSON provenance manifest (source ids, SHA-1,
  page/bounding-box, render parameters) beside every render.
- **Inputs are cloud sources only:** meeting video from the
  Archive.org `cochwy` collection / Granicus, packets and documents
  from the public documents layer, statutes snapshotted at bind time.
- **Compute:** GitHub Actions (`.github/workflows/render.yml`,
  landed via the github.com web editor). Renders are chunked per
  speech-turn; finished renders are stored as per-meeting GitHub
  Release assets.
- **Trigger:** `scripts/poll_agendas.py` polls the Granicus event
  listing for newly posted agendas (stages 1–2 of the pilot).

Nothing in this repository publishes on its own. Every external
artifact is approved individually before release.

— CM
