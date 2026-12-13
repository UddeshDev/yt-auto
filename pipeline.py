#!/usr/bin/env python3
"""
YT Auto — ek free, cloud-only YouTube automation pipeline.

Ek run = ek video:
  topic -> script -> voice -> captions -> visuals -> render -> thumbnail -> upload

Sab kuch GitHub Actions par chalta hai (free runner), aapke PC ki zaroorat nahi.
State state/state.json mein rehta hai, isliye har topic ek hi baar banta hai.

Commands:
  python pipeline.py --all                # pura run (upload tabhi jab YouTube secrets hon)
  python pipeline.py --all --dry-run      # render tak, upload nahi
  python pipeline.py --demo               # bina API key ke chhota test video
  python pipeline.py --stage script       # sirf ek stage (debug ke liye)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
ASSETS = ROOT / "assets"
STATE_FILE = ROOT / "state" / "state.json"
CFG_FILE = ROOT / "config.yaml"
PLAN_FILE = ROOT / "content_plan.json"


# ---------------------------------------------------------------- helpers

def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def load_config() -> dict:
    with open(CFG_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f)


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:60] or "video"


def sh(cmd: list[str], cwd: Path | None = None) -> None:
    log("$ " + " ".join(cmd[:6]) + (" ..." if len(cmd) > 6 else ""))
    subprocess.run(cmd, check=True, cwd=cwd)


def ffmpeg(*args: str, cwd: Path | None = None) -> None:
    sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], cwd=cwd)


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out or 0)


# ---------------------------------------------------------------- state

def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"used_topics": [], "videos": []}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def pick_topic(state: dict, topic_id: str | None) -> dict:
    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    videos = plan["videos"]
    if topic_id:
        for v in videos:
            if v["id"] == topic_id:
                return v
        raise SystemExit(f"Topic '{topic_id}' content_plan.json mein nahi mila.")
    for v in videos:
        if v["id"] not in state["used_topics"]:
            return v
    raise SystemExit("Saare 30 topics use ho gaye — content_plan.json mein naye add karein.")


# ---------------------------------------------------------------- script

PROMPT = """Tum ek Hinglish YouTube scriptwriter ho. Channel: {channel}.
Niche: {niche}. Aaj ka topic: {title}
Video ka promise: {promise}

Ek screen-tutorial video ka script likho jo 5-7 minute ka ho, madhur neural voice se bole jane wale Hinglish (Roman script) mein.
Niyam:
- Hinglish natural bolein jaane wali bhasha ho, kitaabi Hindi nahi. Short sentences.
- {sections} sections. Har section 2-4 sentences ka narration, aur screen par kya dikhega uska hint.
- Pehle section mein 5 second ka hook. Aakhri section mein clear call-to-action.
- Koi fake number ya fake client ka naam mat banao; dummy example theek hai.
- Har section ke liye "broll" mein aise English keywords do jo stock footage sites par milte hain (office, laptop, money, meeting, city, cafe, notebook, calculator, handshake, charts).
- Sirf JSON do, koi extra text nahi.

JSON shape:
{{"title": "60 chars tak ka clickable title (Hinglish)",
  "hook": "ek line hook",
  "sections": [{{"heading": "2-4 word heading", "narration": "bolne wala text", "screen": "screen par kya dikhe", "broll": "2-4 English stock-footage keywords (e.g. office desk laptop)"}}],
  "description": "YouTube description, 3-4 lines, Hinglish",
  "tags": ["8 tags"],
  "thumbnail_text": "3-4 word bada text"}}"""


def demo_script(topic: dict, cfg: dict) -> dict:
    n = 3
    return {
        "title": f"{topic['title']} — test run",
        "hook": "Ye ek test video hai, pipeline check karne ke liye.",
        "sections": [
            {"heading": "Test shuru", "narration": "Namaste doston, ye hamare pipeline ka test video hai. Aaj hum sirf check kar rahe hain ki script se lekar video tak sab kaam kar raha hai.", "screen": "Title card"},
            {"heading": "Beech ka hissa", "narration": "Agar aap ye video dekh rahe hain to iska matlab render, captions aur voiceover teeno theek chal rahe hain. Ab bas asli topic par kaam karna baaki hai.", "screen": "Section card"},
            {"heading": "Aakhir", "narration": "Test poora hua. Agli baar yahan asli tutorial hoga, poora kaam karke dikhane wala. Tab tak ke liye subscribe kar lijiye.", "screen": "Outro card"},
        ][:n],
        "description": "Pipeline test video.",
        "tags": ["test"],
        "thumbnail_text": "TEST RUN",
    }


def gemini_script(topic: dict, cfg: dict) -> dict | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        log("GEMINI_API_KEY nahi mila — demo script use hoga")
        return None
    import requests

    plan = json.loads(PLAN_FILE.read_text(encoding="utf-8"))
    prompt = PROMPT.format(
        channel=cfg["channel"]["name"], niche=plan["niche"],
        title=topic["title"], promise=topic.get("promise", ""),
        sections=cfg["script"]["sections"],
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.85},
    }
    for model in cfg["script"]["models"]:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": key}, json=payload, timeout=180,
            )
            if r.status_code != 200:
                log(f"{model} -> HTTP {r.status_code}: {r.text[:160]}")
                continue
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(text)
            if data.get("sections"):
                log(f"Script mil gaya ({model}), {len(data['sections'])} sections")
                return data
        except Exception as exc:  # noqa: BLE001
            log(f"{model} fail: {exc}")
    log("Gemini se script nahi aayi — demo script use hoga")
    return None


def clean_script(data: dict, topic: dict) -> dict:
    sections = []
    for s in data.get("sections", []):
        narration = (s.get("narration") or "").strip()
        if narration:
            sections.append({
                "heading": (s.get("heading") or "").strip() or "Aage",
                "narration": narration,
                "screen": (s.get("screen") or "").strip(),
                "broll": (s.get("broll") or "").strip(),
            })
    if not sections:
        raise SystemExit("Script khali hai.")
    return {
        "title": (data.get("title") or topic["title"]).strip()[:95],
        "hook": (data.get("hook") or "").strip(),
        "sections": sections,
        "description": (data.get("description") or "").strip(),
        "tags": [t for t in (data.get("tags") or []) if isinstance(t, str)][:15],
        "thumbnail_text": (data.get("thumbnail_text") or topic["title"].split()[0]).strip()[:40],
    }


# ---------------------------------------------------------------- voice

def synth(text: str, out: Path, cfg: dict) -> None:
    import asyncio
    import edge_tts

    voice = cfg["voice"]["primary"]

    async def _run() -> None:
        comm = edge_tts.Communicate(
            text, voice, rate=cfg["voice"]["rate"], pitch=cfg["voice"]["pitch"],
        )
        with open(out, "wb") as f:
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])

    asyncio.run(_run())
    if not out.exists() or out.stat().st_size < 1000:
        raise SystemExit(f"Voice file khali aayi: {out}")


# ---------------------------------------------------------------- captions

def split_lines(text: str, max_words: int = 7, max_chars: int = 40) -> list[str]:
    words = re.sub(r"\s+", " ", text).strip().split(" ")
    lines, cur = [], []
    for w in words:
        candidate = cur + [w]
        if len(candidate) > max_words or len(" ".join(candidate)) > max_chars:
            if cur:
                lines.append(" ".join(cur))
                cur = [w]
            else:
                lines.append(w)
        else:
            cur = candidate
        if w.endswith((".", "?", "!", ":")) and cur:
            lines.append(" ".join(cur))
            cur = []
    if cur:
        lines.append(" ".join(cur))
    return [line for line in lines if line.strip()]


def ass_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def build_captions(sections: list[dict], out: Path, cfg: dict) -> None:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},58,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,0,2,90,90,80,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""".format(font=Path(cfg["render"]["caption_font"]).stem.replace("DejaVuSans-Bold", "DejaVu Sans"))
    events = []
    t = 0.0
    for sec in sections:
        lines = split_lines(sec["narration"])
        total_chars = sum(len(line) for line in lines) or 1
        sec_dur = float(sec.get("duration") or 0)
        for line in lines:
            share = len(line) / total_chars
            dur = max(0.9, sec_dur * share)
            events.append(
                f"Dialogue: 0,{ass_time(t)},{ass_time(t + dur)},Cap,,0,0,0,,{line}"
            )
            t += dur
    out.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- visuals

def make_card(path: Path, heading: str, kicker: str, cfg: dict,
              big: str | None = None, w: int = 1920, h: int = 1080) -> None:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (w, h), "#0b1220")
    draw = ImageDraw.Draw(img)
    # simple vertical gradient
    top, bottom = (14, 22, 40), (4, 8, 16)
    for y in range(h):
        k = y / max(1, h - 1)
        draw.line([(0, y), (w, y)], fill=(
            int(top[0] + (bottom[0] - top[0]) * k),
            int(top[1] + (bottom[1] - top[1]) * k),
            int(top[2] + (bottom[2] - top[2]) * k),
        ))
    # accent bar
    draw.rectangle([0, 0, w, int(h * 0.012)], fill=(255, 176, 32))

    font_path = cfg["render"]["caption_font"]
    try:
        f_kick = ImageFont.truetype(font_path, int(h * 0.035))
        f_head = ImageFont.truetype(font_path, int(h * 0.075))
        f_big = ImageFont.truetype(font_path, int(h * 0.30))
    except OSError:
        f_kick = f_head = f_big = ImageFont.load_default()

    if big:
        bbox = draw.textbbox((0, 0), big, font=f_big)
        draw.text(((w - (bbox[2] - bbox[0])) / 2, h * 0.30), big, font=f_big,
                  fill=(255, 176, 32))
    draw.text((w * 0.08, h * 0.20), kicker.upper(), font=f_kick, fill=(255, 176, 32))

    # wrap heading
    words, lines, cur = heading.split(), [], ""
    for word in words:
        test = f"{cur} {word}".strip()
        if draw.textlength(test, font=f_head) > w * 0.84 and cur:
            lines.append(cur)
            cur = word
        else:
            cur = test
    if cur:
        lines.append(cur)
    y = h * 0.52 if big else h * 0.42
    for line in lines[:4]:
        draw.text((w * 0.08, y), line, font=f_head, fill=(240, 244, 250))
        y += h * 0.095
    img.save(path)



def _pexels_clips(queries: list[str], work: Path, cfg: dict, per_query: int) -> list[Path]:
    key = os.environ.get("PEXELS_KEY", "").strip()
    if not key:
        return []
    import requests

    out_dir = work / "stock"
    out_dir.mkdir(parents=True, exist_ok=True)
    extra = (cfg.get("visual", {}).get("stock_query_extra") or "").strip()
    min_len = float(cfg.get("visual", {}).get("min_seconds", 3))
    found: list[Path] = []
    seen: set[str] = set()

    for q in queries:
        query = f"{q} {extra}".strip() if extra else q
        try:
            r = requests.get("https://api.pexels.com/videos/search",
                             headers={"Authorization": key},
                             params={"query": query, "per_page": 15,
                                     "orientation": "landscape", "size": "medium"},
                             timeout=60)
            if r.status_code != 200:
                log(f"Pexels '{query}' -> HTTP {r.status_code}")
                continue
            vids = r.json().get("videos", [])
        except Exception as exc:  # noqa: BLE001
            log(f"Pexels fail '{query}': {exc}")
            continue

        taken = 0
        for vid in vids:
            if taken >= per_query:
                break
            if float(vid.get("duration", 0) or 0) < min_len:
                continue
            files = sorted(
                [f for f in vid.get("video_files", []) if f.get("link")],
                key=lambda f: abs((f.get("width") or 0) - 1920),
            )
            if not files:
                continue
            url = files[0]["link"]
            if url in seen:
                continue
            seen.add(url)
            dest = out_dir / f"pexels_{vid.get('id')}.mp4"
            if not dest.exists():
                try:
                    with requests.get(url, stream=True, timeout=180) as resp:
                        resp.raise_for_status()
                        with open(dest, "wb") as f:
                            for chunk in resp.iter_content(chunk_size=1 << 16):
                                f.write(chunk)
                except Exception as exc:  # noqa: BLE001
                    log(f"clip download fail: {exc}")
                    dest.unlink(missing_ok=True)
                    continue
            found.append(dest)
            taken += 1
        if taken:
            log(f"Pexels '{query}': {taken} clip")
    return found


def _pixabay_clips(queries: list[str], work: Path, cfg: dict, per_query: int) -> list[Path]:
    key = os.environ.get("PIXABAY_KEY", "").strip()
    if not key:
        return []
    import requests

    out_dir = work / "stock"
    out_dir.mkdir(parents=True, exist_ok=True)
    extra = (cfg.get("visual", {}).get("stock_query_extra") or "").strip()
    min_len = float(cfg.get("visual", {}).get("min_seconds", 3))
    found: list[Path] = []
    seen: set[str] = set()

    for q in queries:
        query = f"{q} {extra}".strip() if extra else q
        try:
            r = requests.get("https://pixabay.com/api/videos/", params={
                "key": key, "q": query, "per_page": 15, "safesearch": "true",
                "video_type": "film", "orientation": "horizontal",
            }, timeout=60)
            if r.status_code != 200:
                log(f"Pixabay '{query}' -> HTTP {r.status_code}")
                continue
            hits = r.json().get("hits", [])
        except Exception as exc:  # noqa: BLE001
            log(f"Pixabay fail '{query}': {exc}")
            continue

        taken = 0
        for hit in hits:
            if taken >= per_query:
                break
            if float(hit.get("duration", 0) or 0) < min_len:
                continue
            vids = hit.get("videos") or {}
            url = None
            for size in ("large", "medium", "small"):
                url = (vids.get(size) or {}).get("url")
                if url:
                    break
            if not url or url in seen:
                continue
            seen.add(url)
            dest = out_dir / f"pixabay_{hit.get('id')}.mp4"
            if not dest.exists():
                try:
                    with requests.get(url, stream=True, timeout=180) as resp:
                        resp.raise_for_status()
                        with open(dest, "wb") as f:
                            for chunk in resp.iter_content(chunk_size=1 << 16):
                                f.write(chunk)
                except Exception as exc:  # noqa: BLE001
                    log(f"clip download fail: {exc}")
                    dest.unlink(missing_ok=True)
                    continue
            found.append(dest)
            taken += 1
        if taken:
            log(f"Pixabay '{query}': {taken} clip")
    return found


def fetch_stock_clips(queries: list[str], work: Path, cfg: dict, per_query: int = 1) -> list[Path]:
    """Stock clips laao — Pexels (PEXELS_KEY) ya Pixabay (PIXABAY_KEY), jo mile."""
    found: list[Path] = []
    if os.environ.get("PEXELS_KEY", "").strip():
        found = _pexels_clips(queries, work, cfg, per_query)
    if not found and os.environ.get("PIXABAY_KEY", "").strip():
        found = _pixabay_clips(queries, work, cfg, per_query)
    if not found:
        log("Stock clips nahi mile (key missing ya results khali) — cards use honge")
    else:
        log(f"Stock clips total: {len(found)}")
    return found


def section_media(media_dir: Path, idx: int) -> list[Path]:
    exts = {".mp4", ".mov", ".mkv", ".webm", ".png", ".jpg", ".jpeg"}
    if not media_dir.exists():
        return []
    found = [p for p in sorted(media_dir.rglob("*")) if p.suffix.lower() in exts]
    return found


def build_segment(seg_path: Path, sec: dict, sec_dur: float, clips: list[Path],
                  idx: int, cfg: dict, work: Path) -> None:
    v = cfg["video"]
    w, h, fps = v["width"], v["height"], v["fps"]
    dur = max(2.0, sec_dur + v["pad_seconds"])
    scale = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
             f"crop={w}:{h},fps={fps},format=yuv420p")

    if clips:
        clip = clips[idx % len(clips)]
        if clip.suffix.lower() in {".png", ".jpg", ".jpeg"}:
            ffmpeg("-loop", "1", "-framerate", str(fps), "-i", str(clip), "-t", f"{dur:.2f}",
                   "-vf", f"{scale}", "-c:v", "libx264", "-crf", str(cfg["render"]["crf"]),
                   "-preset", cfg["render"]["preset"], str(seg_path))
        else:
            ffmpeg("-stream_loop", "-1", "-i", str(clip), "-t", f"{dur:.2f}",
                   "-vf", scale, "-an", "-c:v", "libx264",
                   "-crf", str(cfg["render"]["crf"]), "-preset", cfg["render"]["preset"],
                   str(seg_path))
        return

    card = work / f"card_{idx:02d}.png"
    make_card(card, sec["heading"], f"{cfg['channel']['name']} · part {idx + 1}", cfg)
    zoom = (f"scale={w}:{h},zoompan=z='min(1.0+0.0009*on,1.12)'"
            f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={w}x{h}:fps={fps},"
            f"format=yuv420p")
    ffmpeg("-loop", "1", "-framerate", str(fps), "-i", str(card), "-t", f"{dur:.2f}",
           "-vf", zoom, "-c:v", "libx264", "-crf", str(cfg["render"]["crf"]),
           "-preset", cfg["render"]["preset"], str(seg_path))


# ---------------------------------------------------------------- render

def render(work: Path, sections: list[dict], clips: list[Path], cfg: dict) -> tuple[Path, Path]:
    segments = []
    for i, sec in enumerate(sections):
        seg = work / f"seg_{i:02d}.mp4"
        build_segment(seg, sec, sec["duration"], clips, i, cfg, work)
        segments.append(seg)

    concat_txt = work / "concat.txt"
    concat_txt.write_text("".join(f"file '{s.name}'\n" for s in segments))
    joined = work / "joined.mp4"
    sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_txt), "-c", "copy", str(joined)])

    audio_list = work / "audio_list.txt"
    audio_list.write_text("".join(f"file 'voice_{i:02d}.mp3'\n" for i in range(len(sections))))
    audio = work / "voice.mp3"
    sh(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
        "-i", str(audio_list), "-c", "copy", str(audio)])

    captions = work / "captions.ass"
    build_captions(sections, captions, cfg)

    out = work / "final.mp4"
    args = ["-i", str(joined), "-i", str(audio)]
    music = sorted((ASSETS / "music").glob("*.mp3")) if (ASSETS / "music").exists() else []
    if music:
        args += ["-stream_loop", "-1", "-i", str(music[0])]
    if cfg["video"]["burn_captions"]:
        args += ["-vf", f"ass={captions.name}"]
    args += ["-map", "0:v:0", "-map", "1:a:0"]
    if music:
        args += ["-map", "2:a:0", "-filter:a",
                 f"[1:a]volume=1.0[a1];[2:a]volume={cfg['video']['music_volume']}[a2];"
                 f"[a1][a2]amix=inputs=2:duration=first:dropout_transition=2[aout]"]
        args += ["-map", "[aout]"]
    args += ["-c:v", "libx264", "-crf", str(cfg["render"]["crf"]),
             "-preset", cfg["render"]["preset"], "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "192k", "-shortest", str(out.name)]
    ffmpeg(*args, cwd=work)
    return out, captions


def thumb_card(path: Path, text: str, cfg: dict) -> None:
    """Bina recording wali video ke liye clean thumbnail (text sirf ek baar)."""
    from PIL import Image, ImageDraw, ImageFont

    w, h = 1280, 720
    img = Image.new("RGB", (w, h), "#0b1220")
    draw = ImageDraw.Draw(img)
    top, bottom = (16, 26, 46), (4, 8, 16)
    for y in range(h):
        k = y / (h - 1)
        draw.line([(0, y), (w, y)], fill=(int(top[0] + (bottom[0] - top[0]) * k),
                                         int(top[1] + (bottom[1] - top[1]) * k),
                                         int(top[2] + (bottom[2] - top[2]) * k)))
    draw.rectangle([0, 0, w, 10], fill=(255, 176, 32))
    try:
        f_kick = ImageFont.truetype(cfg["render"]["caption_font"], 30)
        f_text = ImageFont.truetype(cfg["render"]["caption_font"], 92)
    except OSError:
        f_kick = f_text = ImageFont.load_default()
    draw.text((70, 70), cfg["channel"]["name"].upper(), font=f_kick, fill=(255, 176, 32))
    words, lines, cur = text.upper().split(), [], ""
    for word in words:
        test = f"{cur} {word}".strip()
        if draw.textlength(test, font=f_text) > w - 140 and cur:
            lines.append(cur)
            cur = word
        else:
            cur = test
    if cur:
        lines.append(cur)
    y = h / 2 - len(lines[:3]) * 52
    for line in lines[:3]:
        draw.text((70, y), line, font=f_text, fill=(245, 248, 252))
        y += 104
    img.save(path, quality=92)


def make_thumb(video: Path, thumb: Path, text: str, clips: list[Path], cfg: dict) -> None:
    from PIL import Image, ImageDraw, ImageFont, ImageFilter

    if not clips:
        thumb_card(thumb, text, cfg)
        return

    tmp = video.parent / "thumbframe.jpg"
    try:
        ffmpeg("-ss", "1", "-i", str(video), "-frames:v", "1", str(tmp))
        frame = Image.open(tmp).convert("RGB").resize((1280, 720))
    except Exception:  # noqa: BLE001
        thumb_card(thumb, text, cfg)
        return

    frame = frame.filter(ImageFilter.GaussianBlur(0.4))
    draw = ImageDraw.Draw(frame, "RGBA")
    draw.rectangle([0, 470, 1280, 720], fill=(6, 10, 18, 190))
    try:
        font = ImageFont.truetype(cfg["render"]["caption_font"], 84)
    except OSError:
        font = ImageFont.load_default()
    words, lines, cur = text.upper().split(), [], ""
    for word in words:
        test = f"{cur} {word}".strip()
        if draw.textlength(test, font=font) > 1150 and cur:
            lines.append(cur)
            cur = word
        else:
            cur = test
    if cur:
        lines.append(cur)
    y = 720 - 40 - len(lines[:2]) * 92
    for line in lines[:2]:
        draw.text((60, y), line, font=font, fill=(255, 255, 255),
                  stroke_width=6, stroke_fill=(12, 18, 30))
        y += 92
    frame.save(thumb, quality=92)


# ---------------------------------------------------------------- upload

def upload(video: Path, thumb: Path, script: dict, topic: dict, cfg: dict,
           privacy: str) -> str | None:
    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    csec = os.environ.get("YT_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        log("YouTube secrets nahi mile — upload skip (video artifacts mein hai)")
        return None

    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds = Credentials(
        None, refresh_token=rtok, token_uri="https://oauth2.googleapis.com/token",
        client_id=cid, client_secret=csec,
        scopes=["https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

    body = {
        "snippet": {
            "title": script["title"][:100],
            "description": script["description"][:4900],
            "tags": (script["tags"] or cfg["upload"]["tags"])[:15],
            "categoryId": str(cfg["upload"]["category_id"]),
            "defaultLanguage": "hi",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(cfg["upload"]["made_for_kids"]),
        },
    }
    if cfg["upload"]["synthetic_media"]:
        body["status"]["containsSyntheticMedia"] = True

    media = MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True,
                            mimetype="video/mp4")
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            log(f"upload {int(status.progress() * 100)}%")
    vid = resp["id"]
    log(f"Video upload ho gaya: https://youtu.be/{vid}")
    try:
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb))).execute()
        log("Thumbnail set ho gaya")
    except Exception as exc:  # noqa: BLE001
        log(f"Thumbnail set nahi hua: {exc}")
    return vid


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="pura pipeline")
    ap.add_argument("--stage", choices=["script", "voice", "render", "thumb", "upload"],
                    help="sirf ek stage")
    ap.add_argument("--topic", help="content_plan.json ka topic id")
    ap.add_argument("--demo", action="store_true", help="bina API key ke test video")
    ap.add_argument("--dry-run", action="store_true", help="upload nahi")
    ap.add_argument("--privacy", default=None, help="private|unlisted|public")
    args = ap.parse_args()

    cfg = load_config()
    state = load_state()
    topic = pick_topic(state, args.topic)
    slug = slugify(topic["id"] + "-" + topic["title"])
    work = WORK / slug
    work.mkdir(parents=True, exist_ok=True)
    log(f"Topic: {topic['id']} — {topic['title']}")

    script_file = work / "script.json"
    if script_file.exists() and not args.demo:
        script = clean_script(json.loads(script_file.read_text(encoding="utf-8")), topic)
        log("Purana script.json mila — wahi use ho raha hai")
    else:
        data = demo_script(topic, cfg) if args.demo else (gemini_script(topic, cfg) or demo_script(topic, cfg))
        script = clean_script(data, topic)
        script_file.write_text(json.dumps(script, indent=2, ensure_ascii=False), encoding="utf-8")
    log(f"Title: {script['title']}")

    # voice
    sections = script["sections"]
    total = 0.0
    for i, sec in enumerate(sections):
        voice_file = work / f"voice_{i:02d}.mp3"
        if not voice_file.exists():
            synth(sec["narration"], voice_file, cfg)
        sec["duration"] = duration(voice_file)
        total += sec["duration"]
    log(f"Voice ready — {total/60:.1f} minute")

    # visuals
    media_dir = ASSETS / topic["id"]
    clips = section_media(media_dir, 0)
    if clips:
        log(f"Visuals: {len(clips)} recording mili ({media_dir.relative_to(ROOT)})")
    elif (cfg.get("visual", {}).get("source") == "stock") and not args.demo:
        topic_broll = " ".join(topic.get("broll") or [])
        queries = [sec.get("broll") or topic_broll or sec["heading"] for sec in sections]
        clips = fetch_stock_clips(queries, work, cfg)
        if clips:
            log(f"Visuals: {len(clips)} stock clips mile")
        else:
            log("Visuals: stock nahi mila — cards se video banega")
    if not clips:
        media_dir.mkdir(parents=True, exist_ok=True)
        (media_dir / "README.txt").write_text(
            "Yahan is topic ki screen recordings rakhein (mp4/mov/png).\n"
            "Har section ke liye alag file: 1.mp4, 2.mp4 ... ya ek hi pura demo.mp4.\n",
            encoding="utf-8")

    video, _captions = render(work, sections, clips, cfg)
    thumb = work / "thumb.jpg"
    make_thumb(video, thumb, script["thumbnail_text"], clips, cfg)
    log(f"Video ready: {video} ({video.stat().st_size/1e6:.1f} MB)")

    vid = None
    privacy = args.privacy or cfg["upload"]["privacy"]
    if not (args.dry_run or args.demo):
        vid = upload(video, thumb, script, topic, cfg, privacy)

    if not args.demo:
        state["used_topics"].append(topic["id"])
        state["videos"].append({
            "topic": topic["id"], "title": script["title"], "slug": slug,
            "youtube_id": vid, "privacy": privacy,
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        save_state(state)
        log("State save ho gaya")

    print(json.dumps({
        "ok": True, "topic": topic["id"], "title": script["title"],
        "video": str(video), "thumb": str(thumb), "youtube_id": vid,
        "minutes": round(total / 60, 2),
    }, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        print(f"command fail hua: {exc}", file=sys.stderr)
        raise
