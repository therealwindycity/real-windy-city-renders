#!/usr/bin/env python3
"""
Claim -> Proof -> Return renderer (Cheyenne Pilot, DESIGN.md S5.3).

Renders ONE clip (one claim, or one small batch) from a JSON job manifest.
The state machine is forced: PLAY -> FREEZE & TAG -> PROVE & ZOOM (or
HONEST GAP) -> RETURN & ADVANCE. A claim whose proof is a GAP renders the
gap itself; the renderer never substitutes narration or guessed proof.

Usage:
    python3 render_clip.py --job jobs/<job>.json --outdir proof/

Job manifest schema (see jobs/psc-dec07-item8-asset2.json for a worked job):
    {
      "job_id": "...",
      "canvas": {"w": 1920, "h": 1080, "fps": 30},
      "segments": [
        {"type": "claim_video", "source_url": "...", "start_sec": 0, "end_sec": 0,
         "caption": "cleaned verbatim caption text",
         "provenance": "BODY | DATE | ..."},
        {"type": "proof_doc", "pdf": "path.pdf", "pdf_page": 7, "dpi": 300,
         "anchor_start": "Water.", "anchor_end": "prohibited.",
         "callout": "...", "provenance": "..."},
        {"type": "gap", "reason": "...", "provenance": "..."},
        {"type": "return_card", "title": "...", "lines": ["...", "..."],
         "provenance": "..."}
      ],
      "pii_mutes": [{"start_sec": 0, "end_sec": 0}]   // applied to claim audio
    }

Outputs: <job_id>.mp4 (loudnorm -14 LUFS) and <job_id>.manifest.json
(per-claim provenance: source ids, SHA-1/SHA-256, page/bbox, render params).

Dependencies: ffmpeg, ffprobe, pdftoppm, pdftotext (poppler), Pillow.
In GitHub Actions these come from the workflow setup step (DESIGN S5.1).
Attribution: CM.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 30
AMBER = (255, 176, 0, 110)          # highlight fill
OXBLOOD = (128, 0, 32, 255)         # highlight border / accent
BAR_BG = (12, 12, 14, 235)
WHITE = (245, 245, 245, 255)
GREY = (178, 178, 178, 255)


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd[:6]), "...", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
        raise SystemExit(f"command failed ({r.returncode}): {cmd[0]}")
    return r


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def font(size, bold=True):
    names = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold
        else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for n in names:
        if os.path.exists(n):
            return ImageFont.truetype(n, size)
    return ImageFont.load_default()


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        trial = (cur + " " + w_).strip()
        if draw.textlength(trial, font=fnt) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = w_
    if cur:
        lines.append(cur)
    return lines


def provenance_bar(text, path):
    """Lower-third provenance bar as a transparent PNG (DESIGN S5.3 step 3)."""
    img = Image.new("RGBA", (W, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 64], fill=BAR_BG)
    d.rectangle([0, 0, 10, 64], fill=OXBLOOD)
    d.text((28, 20), text, font=font(25), fill=WHITE)
    img.save(path)
    return path


def fit_on_canvas(img, bg=(24, 24, 26, 255)):
    canvas = Image.new("RGBA", (W, H), bg)
    scale = min(W / img.width, H / img.height)
    nw, nh = int(img.width * scale), int(img.height * scale)
    resized = img.resize((nw, nh), Image.LANCZOS)
    canvas.alpha_composite(resized, ((W - nw) // 2, (H - nh) // 2))
    return canvas, scale, (W - nw) // 2, (H - nh) // 2


def still_clip(png, seconds, out, bar_png=None):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-loop", "1",
           "-i", png]
    if bar_png:
        cmd += ["-i", bar_png]
    cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if bar_png:
        fc = (f"[0:v][1:v]overlay=0:{H-64}[v];"
              f"[v]format=yuv420p[vv]")
        cmd += ["-filter_complex", fc, "-map", "[vv]", "-map", "2:a"]
    else:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-r", str(FPS), "-t", str(seconds), "-c:v", "libx264",
            "-preset", "veryfast", "-c:a", "aac", "-shortest", out, "-y"]
    run(cmd)
    return out


def seg_claim_video(seg, work, mutes, idx=0):
    src = seg["source_url"]
    start, end = float(seg["start_sec"]), float(seg["end_sec"])
    raw = os.path.join(work, f"claim{idx}_raw.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", str(start),
           "-i", src, "-t", str(end - start), "-c:v", "libx264",
           "-preset", "veryfast", "-c:a", "aac", raw, "-y"]
    run(cmd, timeout=1200)
    bar = provenance_bar(seg["provenance"],
                         os.path.join(work, f"claim{idx}_bar.png"))
    out = os.path.join(work, f"claim{idx}.mp4")
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
          f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1")
    af = "anull"
    if mutes:
        exprs = "+".join(
            f"between(t\\,{m['start_sec']}\\,{m['end_sec']})" for m in mutes)
        af = f"volume=enable='{exprs}':volume=0"
    fc = f"[0:v]{vf}[v0];[v0][1:v]overlay=0:{H-64}[v];[0:a]{af}[a]"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", raw, "-i", bar,
         "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", out, "-y"])
    return out, {"source_url": src, "start_sec": start, "end_sec": end,
                 "caption": seg.get("caption"),
                 "provenance": seg["provenance"]}


def word_boxes(pdf, page):
    with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as tf:
        tmp = tf.name
    run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", pdf, tmp])
    import re
    text = open(tmp).read()
    pw = float(re.search(r'<page width="([\d.]+)"', text).group(1))
    ph = float(re.search(r'height="([\d.]+)"', text).group(1))
    words = []
    for m in re.finditer(
            r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" '
            r'yMax="([\d.]+)">([^<]+)</word>', text):
        words.append((float(m.group(1)), float(m.group(2)),
                      float(m.group(3)), float(m.group(4)), m.group(5)))
    os.unlink(tmp)
    return (pw, ph), words


def seg_proof_doc(seg, work, idx=0):
    pdf, page = seg["pdf"], int(seg["pdf_page"])
    dpi = int(seg.get("dpi", 300))
    prefix = os.path.join(work, f"page{idx}")
    run(["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page),
         "-singlefile", pdf, prefix])
    page_png = prefix + ".png"
    img = Image.open(page_png).convert("RGBA")
    (pw, ph), words = word_boxes(pdf, page)
    sx, sy = img.width / pw, img.height / ph
    start_i = next(i for i, w in enumerate(words) if w[4] == seg["anchor_start"])
    end_i = next(i for i, w in enumerate(words) if w[4] == seg["anchor_end"])
    span = words[start_i:end_i + 1]
    bx0 = min(w[0] for w in span) - 14
    by0 = min(w[1] for w in span) - 8
    bx1 = max(w[2] for w in span) + 14
    by1 = max(w[3] for w in span) + 8
    box_px = [int(bx0 * sx), int(by0 * sy), int(bx1 * sx), int(by1 * sy)]
    # Composite the highlight as an overlay: drawing a translucent fill
    # directly on the RGBA page replaces its alpha, so the region turns
    # dark and unreadable once fitted onto the dark canvas (found on the
    # Jul 13, 2026 two-step rebuild proof zoom).
    hl = img.convert("RGB").convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle(box_px, fill=AMBER)
    hl = Image.alpha_composite(hl, overlay)
    d = ImageDraw.Draw(hl, "RGBA")
    d.rectangle(box_px, outline=OXBLOOD, width=max(3, dpi // 60))
    full, _, _, _ = fit_on_canvas(hl)
    full_png = os.path.join(work, f"proof{idx}_full.png")
    full.save(full_png)
    # Detail crop: bbox region expanded, the "zoom" target.
    cx, cy = (box_px[0] + box_px[2]) // 2, (box_px[1] + box_px[3]) // 2
    cw = min(img.width, int((box_px[2] - box_px[0]) * 1.6))
    chh = min(img.height, int((box_px[3] - box_px[1]) * 2.6))
    x0 = max(0, min(img.width - cw, cx - cw // 2))
    y0 = max(0, min(img.height - chh, cy - chh // 2))
    detail = hl.crop((x0, y0, x0 + cw, y0 + chh))
    det_canvas, _, _, _ = fit_on_canvas(detail)
    dd = ImageDraw.Draw(det_canvas, "RGBA")
    call = wrap(dd, seg["callout"], font(34), W - 160)
    boxh = 44 + 40 * len(call)
    dd.rectangle([40, 30, W - 40, 30 + boxh], fill=(12, 12, 14, 225))
    dd.rectangle([40, 30, 50, 30 + boxh], fill=OXBLOOD)
    for i, line in enumerate(call):
        dd.text((72, 52 + 40 * i), line, font=font(34), fill=WHITE)
    det_png = os.path.join(work, f"proof{idx}_detail.png")
    det_canvas.save(det_png)
    bar = provenance_bar(seg["provenance"],
                         os.path.join(work, f"proof{idx}_bar.png"))
    a = still_clip(full_png, 2.5, os.path.join(work, f"proof{idx}_a.mp4"), bar)
    b = still_clip(det_png, 5.5, os.path.join(work, f"proof{idx}_b.mp4"), bar)
    out = os.path.join(work, f"proof{idx}.mp4")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", a, "-i", b,
         "-filter_complex",
         "[0:v][1:v]xfade=transition=fade:duration=0.7:offset=1.8[v];"
         "[0:a][1:a]acrossfade=d=0.7[a]",
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset",
         "veryfast", "-c:a", "aac", out, "-y"])
    return out, {"pdf": pdf, "pdf_page": page, "dpi": dpi,
                 "bbox_points": [round(bx0, 1), round(by0, 1),
                                 round(bx1, 1), round(by1, 1)],
                 "bbox_pixels_300dpi": box_px,
                 "anchor_start": seg["anchor_start"],
                 "anchor_end": seg["anchor_end"],
                 "pdf_sha1": sha1_of(pdf), "pdf_sha256": sha256_of(pdf),
                 "provenance": seg["provenance"]}


def text_card(title, lines, bar_text, work, name, accent=OXBLOOD,
              seconds=6.0):
    img = Image.new("RGBA", (W, H), (18, 18, 20, 255))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 14, H], fill=accent)
    d.text((90, 120), title, font=font(64), fill=WHITE)
    y = 250
    for ln in lines:
        for wline in wrap(d, ln, font(40, bold=False), W - 220):
            d.text((90, y), wline, font=font(40, bold=False), fill=GREY)
            y += 56
        y += 30
    png = os.path.join(work, name + ".png")
    img.save(png)
    bar = provenance_bar(bar_text, os.path.join(work, name + "_bar.png"))
    return still_clip(png, seconds, os.path.join(work, name + ".mp4"), bar)


VERDICT_COLORS = {"SUPPORTED": (64, 190, 100, 255),
                  "PARTLY": (230, 165, 40, 255),
                  "CONTRADICTED": (225, 80, 60, 255),
                  "NOT VERIFIED": (160, 160, 160, 255)}


def seg_scorecard(seg, work, idx=0):
    """Final verdict card: one row per claim, verdict in its status color."""
    img = Image.new("RGBA", (W, H), (18, 18, 20, 255))
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 14, H], fill=OXBLOOD)
    d.text((70, 64), seg["title"], font=font(54), fill=WHITE)
    y = 190
    for row in seg["rows"]:
        for wline in wrap(d, row["claim"], font(29, bold=False), W - 140):
            d.text((70, y), wline, font=font(29, bold=False), fill=GREY)
            y += 38
        color = VERDICT_COLORS.get(row["verdict"], WHITE)
        d.text((70, y + 2), row["verdict"], font=font(33), fill=color)
        y += 62
    if seg.get("tally"):
        tsize = 36
        while tsize > 20 and d.textlength(
                seg["tally"], font=font(tsize)) > W - 140:
            tsize -= 2
        d.text((70, H - 130), seg["tally"], font=font(tsize), fill=WHITE)
    png = os.path.join(work, f"score{idx}.png")
    img.save(png)
    bar = provenance_bar(seg["provenance"],
                         os.path.join(work, f"score{idx}_bar.png"))
    out = os.path.join(work, f"score{idx}.mp4")
    still_clip(png, float(seg.get("seconds", 12.0)), out, bar)
    return out, {"title": seg["title"], "rows": seg["rows"],
                 "tally": seg.get("tally"),
                 "provenance": seg["provenance"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--job", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()
    job = json.load(open(args.job))
    cv = job.get("canvas") or {}
    if cv:
        globals()["W"] = int(cv.get("w", W))
        globals()["H"] = int(cv.get("h", H))
        globals()["FPS"] = int(cv.get("fps", FPS))
    os.makedirs(args.outdir, exist_ok=True)
    work = tempfile.mkdtemp(prefix="cpr_render_")
    mutes = job.get("pii_mutes", [])
    parts, manifest_segs = [], []
    for i, seg in enumerate(job["segments"]):
        t = seg["type"]
        if t == "claim_video":
            path, info = seg_claim_video(seg, work, mutes, i)
        elif t == "proof_doc":
            path, info = seg_proof_doc(seg, work, i)
        elif t == "gap":
            path = text_card("HONEST GAP", [seg["reason"]],
                             seg["provenance"], work, f"gap{i}",
                             accent=(200, 120, 0, 255),
                             seconds=float(seg.get("seconds", 6.0)))
            info = {"reason": seg["reason"], "provenance": seg["provenance"]}
        elif t == "return_card":
            path = text_card(seg["title"], seg["lines"], seg["provenance"],
                             work, f"return{i}",
                             seconds=float(seg.get("seconds", 6.0)))
            info = {"title": seg["title"], "lines": seg["lines"],
                    "provenance": seg["provenance"]}
        elif t == "scorecard":
            path, info = seg_scorecard(seg, work, i)
        else:
            raise SystemExit(f"unknown segment type: {t}")
        parts.append(path)
        manifest_segs.append({"index": i, "type": t, **info})
    # Join with the concat FILTER (re-encode), not the concat demuxer with
    # stream copy: claim segments cut from remote sources can carry a
    # 30000/1001 timebase, and stream-copy concatenation then stretches
    # them ~9% against the 30 fps card segments (found on the Jul 13,
    # 2026 two-step rebuild: parts summed to 232.7s, output ran 253.4s).
    joined = os.path.join(work, "joined.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    for p in parts:
        cmd += ["-i", p]
    streams = "".join(f"[{i}:v][{i}:a]" for i in range(len(parts)))
    cmd += ["-filter_complex",
            f"{streams}concat=n={len(parts)}:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac",
            joined, "-y"]
    run(cmd, timeout=1800)
    out_mp4 = os.path.join(args.outdir, job["job_id"] + ".mp4")
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", joined,
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:v", "copy",
         "-c:a", "aac", out_mp4, "-y"])
    probe = run(["ffprobe", "-v", "error", "-show_entries",
                 "format=duration,size", "-of", "json", out_mp4])
    fmt = json.loads(probe.stdout)["format"]
    manifest = {
        "job_id": job["job_id"],
        "renderer": "render_clip.py (Cheyenne Pilot, DESIGN.md S5.3)",
        "canvas": {"w": W, "h": H, "fps": FPS},
        "audio_normalization": "loudnorm I=-14 LUFS, TP=-1.5, LRA=11",
        "pii_mutes": mutes,
        "segments": manifest_segs,
        "output": {"path": out_mp4, "duration_sec": float(fmt["duration"]),
                   "size_bytes": int(fmt["size"]),
                   "sha256": sha256_of(out_mp4)},
    }
    mpath = os.path.join(args.outdir, job["job_id"] + ".manifest.json")
    with open(mpath, "w") as f:
        json.dump(manifest, f, indent=2)
    print(json.dumps({"output": out_mp4, "manifest": mpath,
                      "duration_sec": manifest["output"]["duration_sec"],
                      "size_bytes": manifest["output"]["size_bytes"]}))


if __name__ == "__main__":
    main()
