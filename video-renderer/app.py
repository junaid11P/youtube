import base64
import hashlib
import math
import os
import re
import subprocess
import tempfile
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont
import requests

app = FastAPI()
OUTPUT_DIR = "/tmp/videos"
BG_CACHE_DIR = "/tmp/bg_cache"
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(BG_CACHE_DIR, exist_ok=True)

W, H, FPS = 540, 960, 6

ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
ELEVENLABS_VOICE_ID = os.getenv(
    "ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"
).strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()


def get_font(size, bold=True):
  paths = (
      [
          "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
          "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
      ]
      if bold
      else [
          "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
          "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
      ]
  )
  for p in paths:
    if os.path.exists(p):
      return ImageFont.truetype(p, size)
  return ImageFont.load_default()


def safe_seconds(val, default=5):
  try:
    return max(3, min(7, int(float(val))))
  except (TypeError, ValueError):
    return default


def clean_text_for_speech(text: str) -> str:
  if not text:
    return ""
  text = re.sub(r"[*`_#\"']", "", str(text))
  return re.sub(r"\s+", " ", text).strip()


def synthesize_scene_mp3(
    text: str, out_mp3: str, voice_gender: str = "male"
) -> bool:
  cleaned = clean_text_for_speech(text)
  if not cleaned:
    return False
  snippet = cleaned[:280]

  if ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID:
    try:
      url = (
          f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVENLABS_VOICE_ID}"
          "?output_format=mp3_44100_128"
      )
      resp = requests.post(
          url,
          headers={
              "xi-api-key": ELEVENLABS_API_KEY,
              "Content-Type": "application/json",
          },
          json={
              "text": snippet,
              "model_id": "eleven_multilingual_v2",
              "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
          },
          timeout=20,
      )
      if resp.status_code == 200 and resp.content:
        with open(out_mp3, "wb") as f:
          f.write(resp.content)
        if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0:
          return True
      print(f"[tts] ElevenLabs status {resp.status_code}, fallback to gTTS")
    except Exception as exc:
      print(f"[tts] ElevenLabs error: {exc}")

  try:
    gTTS(text=snippet, lang="en", slow=False).save(out_mp3)
    return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0
  except Exception as exc:
    print(f"[tts] gTTS error: {exc}")
    return False


def get_scene_background(scene: dict, scene_idx: int) -> Image.Image:
  visual_desc = str(
      scene.get("visual") or scene.get("scene_description") or "indian street"
  ).strip()
  cache_key = hashlib.md5(
      f"{scene_idx}:{visual_desc}".encode("utf-8")
  ).hexdigest()
  cached_path = os.path.join(BG_CACHE_DIR, f"{cache_key}.png")

  if os.path.exists(cached_path):
    return Image.open(cached_path).convert("RGB").resize((W, H))

  if GEMINI_API_KEY:
    try:
      prompt = (
          "Detailed cinematic 3D-lit background environment only, NO characters, "
          "NO text, NO watermark, vertical 9:16 framing. Scene: "
          f"{visual_desc}, warm golden sunlight, soft shadows, rich depth."
      )
      url = (
          "https://generativelanguage.googleapis.com/v1beta/models/"
          f"gemini-2.5-flash-image:generateContent?key={GEMINI_API_KEY}"
      )
      resp = requests.post(
          url,
          json={
              "contents": [{"parts": [{"text": prompt}]}],
              "generationConfig": {"responseModalities": ["IMAGE"]},
          },
          timeout=25,
      )
      if resp.status_code == 200:
        candidates = resp.json().get("candidates") or []
        parts = (
            (candidates[0].get("content") or {}).get("parts") or []
            if candidates
            else []
        )
        for p in parts:
          inline = p.get("inlineData") or p.get("inline_data")
          if inline and inline.get("data"):
            raw_bytes = base64.b64decode(inline["data"])
            with open(cached_path, "wb") as f:
              f.write(raw_bytes)
            return Image.open(cached_path).convert("RGB").resize((W, H))
      else:
        print(f"[bg] Gemini image status {resp.status_code}, using local backdrop")
    except Exception as exc:
      print(f"[bg] background generation fallback: {exc}")

  bg = Image.new("RGB", (W, H), (165, 138, 102))
  draw = ImageDraw.Draw(bg)
  draw.rectangle([0, 0, W, 520], fill=(176, 154, 122))
  draw.rectangle([0, 520, W, H], fill=(148, 116, 78))
  draw.rectangle([0, 120, 190, 540], fill=(138, 86, 62))
  draw.rectangle([340, 210, W, 530], fill=(146, 122, 92))
  bg.save(cached_path)
  return bg


def draw_outlined_text(draw, xy, text, font, fill=(255, 255, 255), stroke=5):
  x, y = xy
  for dx in range(-stroke, stroke + 1):
    for dy in range(-stroke, stroke + 1):
      if dx * dx + dy * dy <= stroke * stroke:
        draw.text((x + dx, y + dy), text, font=font, fill=(10, 10, 12))
  draw.text((x, y), text, font=font, fill=fill)


def draw_rick_clips_character(draw, t_norm, frame_idx):
  bob = int(7 * abs(math.sin(t_norm * 3 * math.pi)))
  sway = int(6 * math.sin(t_norm * 2 * math.pi))
  cx = W // 2 + sway
  cy = 515 - bob

  draw.ellipse([cx - 85, 725, cx + 85, 765], fill=(45, 34, 22))

  draw.line([(cx - 18, cy + 85), (cx - 42, 735)], fill=(15, 15, 18), width=11)
  draw.line([(cx + 18, cy + 85), (cx + 46, 725)], fill=(15, 15, 18), width=11)
  draw.ellipse([cx - 64, 724, cx - 22, 748], fill=(15, 15, 18))
  draw.ellipse([cx + 30, 714, cx + 70, 738], fill=(15, 15, 18))

  draw.rounded_rectangle(
      [cx - 36, cy + 12, cx + 36, cy + 96],
      radius=14,
      fill=(218, 206, 182),
      outline=(15, 15, 18),
      width=4,
  )
  draw.rounded_rectangle(
      [cx - 42, cy + 14, cx - 8, cy + 94],
      radius=10,
      fill=(92, 134, 68),
      outline=(15, 15, 18),
      width=4,
  )
  draw.rounded_rectangle(
      [cx + 8, cy + 14, cx + 42, cy + 94],
      radius=10,
      fill=(92, 134, 68),
      outline=(15, 15, 18),
      width=4,
  )

  gesture = int(18 * math.sin(t_norm * 4 * math.pi))
  draw.line(
      [(cx - 40, cy + 28), (cx - 108, cy + 145 + gesture)],
      fill=(15, 15, 18),
      width=9,
  )
  draw.line(
      [(cx + 40, cy + 28), (cx + 112, cy + 135 - gesture)],
      fill=(15, 15, 18),
      width=9,
  )
  draw.ellipse(
      [cx - 128, cy + 134 + gesture, cx - 86, cy + 166 + gesture],
      fill=(248, 250, 252),
      outline=(15, 15, 18),
      width=4,
  )
  draw.ellipse(
      [cx + 92, cy + 124 - gesture, cx + 134, cy + 156 - gesture],
      fill=(248, 250, 252),
      outline=(15, 15, 18),
      width=4,
  )

  hx, hy, hr = cx + sway // 2, cy - 48, 62
  draw.ellipse(
      [hx - hr, hy - hr, hx + hr, hy + hr],
      fill=(246, 247, 249),
      outline=(15, 15, 18),
      width=5,
  )
  draw.rounded_rectangle(
      [hx - 54, hy - 74, hx + 54, hy - 34],
      radius=16,
      fill=(176, 162, 138),
      outline=(15, 15, 18),
      width=4,
  )
  draw.ellipse(
      [hx - 20, hy - 44, hx + 68, hy - 26],
      fill=(164, 150, 126),
      outline=(15, 15, 18),
      width=3,
  )

  blinking = (frame_idx % 18) == 0
  for ex in (hx - 20, hx + 22):
    if blinking:
      draw.line([(ex - 12, hy - 6), (ex + 12, hy - 6)], fill=(15, 15, 18), width=4)
    else:
      draw.ellipse(
          [ex - 15, hy - 22, ex + 15, hy + 12],
          fill=(255, 255, 255),
          outline=(15, 15, 18),
          width=3,
      )
      draw.ellipse([ex - 5, hy - 10, ex + 5, hy + 2], fill=(15, 15, 18))
    draw.arc(
        [ex - 16, hy - 36, ex + 16, hy - 14],
        start=190,
        end=350,
        fill=(15, 15, 18),
        width=4,
    )

  mouth_open = abs(math.sin(t_norm * 12 * math.pi)) > 0.35
  if mouth_open:
    draw.rounded_rectangle(
        [hx - 14, hy + 18, hx + 18, hy + 38],
        radius=8,
        fill=(195, 72, 82),
        outline=(15, 15, 18),
        width=3,
    )
  else:
    draw.line([(hx - 10, hy + 26), (hx + 14, hy + 26)], fill=(15, 15, 18), width=4)


def render_frame(bg_img, scene, t_norm, frame_idx, f_cap):
  zoom = 1.0 + 0.04 * math.sin(t_norm * math.pi)
  zw, zh = int(W * zoom), int(H * zoom)
  resized = bg_img.resize((zw, zh), Image.Resampling.BILINEAR)
  ox = max(0, (zw - W) // 2 + int(10 * math.sin(t_norm * 2 * math.pi)))
  oy = max(0, (zh - H) // 2)
  frame = resized.crop((ox, oy, ox + W, oy + H)).convert("RGB")
  draw = ImageDraw.Draw(frame)

  draw_rick_clips_character(draw, t_norm, frame_idx)

  caption = (
      str(scene.get("on_screen_text") or scene.get("narration") or "")
      .strip()
      .upper()
  )
  if caption:
    words = caption.split()
    lines = [" ".join(words[:4]), " ".join(words[4:8])]
    for idx_l, line in enumerate([l for l in lines if l]):
      bbox = draw.textbbox((0, 0), line, font=f_cap)
      tw = bbox[2] - bbox[0]
      x_pos = max(20, (W - tw) // 2)
      y_pos = 640 + idx_l * 58
      draw_outlined_text(
          draw, (x_pos, y_pos), line, f_cap, fill=(255, 224, 26), stroke=6
      )

  return frame


def build_audio(scenes, tmp_dir):
  total_sec = max(3, sum(safe_seconds(sc.get("seconds"), 5) for sc in scenes))
  out_wav = os.path.join(tmp_dir, "mix.wav")
  concat_txt = os.path.join(tmp_dir, "concat.txt")
  voice_wav = os.path.join(tmp_dir, "voice.wav")

  seg_paths = []
  for i, sc in enumerate(scenes):
    secs = safe_seconds(sc.get("seconds"), 5)
    raw_line = sc.get("narration") or sc.get("on_screen_text") or ""
    voice_choice = "female" if i % 2 == 1 else "male"
    mp3_p = os.path.join(tmp_dir, f"tts_{i}.mp3")
    seg_wav = os.path.join(tmp_dir, f"seg_{i}.wav")

    has_speech = synthesize_scene_mp3(
        raw_line, mp3_p, voice_gender=voice_choice
    )
    if has_speech:
      try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                mp3_p,
                "-af",
                f"apad=pad_dur={secs}",
                "-t",
                str(secs),
                "-ar",
                "44100",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                seg_wav,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
      except Exception as exc:
        print(f"[audio] ffmpeg segment {i} failed, using silence: {exc}")
        has_speech = False

    if (
        not has_speech
        or not os.path.exists(seg_wav)
        or os.path.getsize(seg_wav) == 0
    ):
      subprocess.run(
          [
              "ffmpeg",
              "-y",
              "-f",
              "lavfi",
              "-i",
              f"anullsrc=r=44100:cl=mono:d={secs}",
              "-c:a",
              "pcm_s16le",
              seg_wav,
          ],
          check=True,
          stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL,
      )
    seg_paths.append(seg_wav)

  with open(concat_txt, "w", encoding="utf-8") as f:
    for p in seg_paths:
      f.write(f"file '{p}'\n")

  subprocess.run(
      [
          "ffmpeg",
          "-y",
          "-f",
          "concat",
          "-safe",
          "0",
          "-i",
          concat_txt,
          "-ar",
          "44100",
          "-ac",
          "1",
          "-c:a",
          "pcm_s16le",
          voice_wav,
      ],
      check=True,
      stdout=subprocess.DEVNULL,
      stderr=subprocess.DEVNULL,
  )

  subprocess.run(
      [
          "ffmpeg",
          "-y",
          "-i",
          voice_wav,
          "-f",
          "lavfi",
          "-i",
          f"sine=frequency=110:duration={total_sec}",
          "-filter_complex",
          "[0:a]volume=1.4[vo];[1:a]volume=0.04[bed];[vo][bed]amix=inputs=2:duration=first[aout]",
          "-map",
          "[aout]",
          "-ar",
          "44100",
          "-ac",
          "1",
          "-c:a",
          "pcm_s16le",
          out_wav,
      ],
      check=True,
      stdout=subprocess.DEVNULL,
      stderr=subprocess.DEVNULL,
  )
  return out_wav


@app.post("/render")
async def render_video(req: Request):
  try:
    body = await req.json()
    raw_scenes = body.get("scenes") if isinstance(body, dict) else []
    scenes = (
        [s for s in raw_scenes if isinstance(s, dict)]
        if isinstance(raw_scenes, list)
        else []
    )
    if not scenes:
      scenes = [
          {
              "seconds": 5,
              "visual": "indian street",
              "on_screen_text": "RICKS CLIPS STYLE",
              "narration": (
                  str(body.get("title") if isinstance(body, dict) else "")
                  or "Short video clip"
              ),
          }
      ]

    vid_id = uuid.uuid4().hex[:10]
    mp4_path = os.path.join(OUTPUT_DIR, f"{vid_id}.mp4")
    f_cap = get_font(38, bold=True)

    with tempfile.TemporaryDirectory() as tmp:
      frame_idx = 0
      for i, sc in enumerate(scenes):
        secs = safe_seconds(sc.get("seconds"), 5)
        n_frames = max(1, secs * FPS)
        bg_img = get_scene_background(sc, i)
        for f in range(n_frames):
          t_norm = f / max(1, n_frames)
          img = render_frame(bg_img, sc, t_norm, frame_idx, f_cap)
          img.save(os.path.join(tmp, f"f_{frame_idx:05d}.png"))
          frame_idx += 1

      audio_wav = build_audio(scenes, tmp)

      subprocess.run(
          [
              "ffmpeg",
              "-y",
              "-framerate",
              str(FPS),
              "-i",
              os.path.join(tmp, "f_%05d.png"),
              "-i",
              audio_wav,
              "-c:v",
              "libx264",
              "-preset",
              "ultrafast",
              "-pix_fmt",
              "yuv420p",
              "-c:a",
              "aac",
              "-b:a",
              "128k",
              "-shortest",
              mp4_path,
          ],
          check=True,
          stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL,
      )

    base_url = str(req.base_url).rstrip("/")
    return {"video_url": f"{base_url}/video/{vid_id}.mp4"}
  except Exception as exc:
    return JSONResponse({"error": str(exc)}, status_code=500)


@app.get("/video/{filename}")
def get_video(filename: str):
  path = os.path.join(OUTPUT_DIR, filename)
  if not os.path.exists(path):
    return JSONResponse({"error": "not found"}, status_code=404)
  return FileResponse(path, media_type="video/mp4")
