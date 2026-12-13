import math, os, subprocess, tempfile, textwrap, uuid
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFilter, ImageFont

app = FastAPI()
OUTPUT_DIR = "/tmp/videos"
os.makedirs(OUTPUT_DIR, exist_ok=True)

W, H, FPS = 540, 960, 5


def get_font(size, bold=True):
  candidates = (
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
  for p in candidates:
    if os.path.exists(p):
      return ImageFont.truetype(p, size)
  return ImageFont.load_default()


THEMES = {
    "gaming": {
        "top": (14, 8, 36),
        "bottom": (58, 14, 92),
        "accent": (0, 245, 212),
        "secondary": (255, 42, 133),
        "badge": "LEVEL UP",
    },
    "road": {
        "top": (22, 16, 44),
        "bottom": (140, 46, 38),
        "accent": (255, 190, 11),
        "secondary": (251, 86, 7),
        "badge": "ON THE ROAD",
    },
    "music": {
        "top": (20, 9, 48),
        "bottom": (98, 22, 128),
        "accent": (247, 37, 133),
        "secondary": (76, 201, 240),
        "badge": "BEAT DROP",
    },
    "movie": {
        "top": (12, 15, 28),
        "bottom": (38, 24, 64),
        "accent": (255, 183, 3),
        "secondary": (230, 57, 70),
        "badge": "SCENE CUT",
    },
    "city": {
        "top": (10, 22, 48),
        "bottom": (24, 78, 112),
        "accent": (56, 189, 248),
        "secondary": (168, 85, 247),
        "badge": "LIVE WIRE",
    },
}


def make_gradient_bg(top_rgb, bottom_rgb):
  bg = Image.new("RGB", (W, H), top_rgb)
  draw = ImageDraw.Draw(bg)
  for y in range(H):
    t = y / max(1, H - 1)
    r = int(top_rgb[0] * (1 - t) + bottom_rgb[0] * t)
    g = int(top_rgb[1] * (1 - t) + bottom_rgb[1] * t)
    b = int(top_rgb[2] * (1 - t) + bottom_rgb[2] * t)
    draw.line([(0, y), (W, y)], fill=(r, g, b))
  return bg


def draw_stylized_frame(
    scene, idx, total, t_norm, global_progress, f_badge, f_ost, f_nar
):
  visual = (scene.get("visual") or "default").lower()
  theme = THEMES.get(
      visual,
      {
          "top": (15, 23, 42),
          "bottom": (49, 27, 92),
          "accent": (56, 189, 248),
          "secondary": (244, 63, 94),
          "badge": f"PART {idx + 1}",
      },
  )

  img = make_gradient_bg(theme["top"], theme["bottom"])
  draw = ImageDraw.Draw(img, "RGBA")

  # Perspective synthwave grid lines in lower half
  horizon_y = 610
  for i in range(-6, 7):
    x_top = W // 2 + i * 26
    x_bot = W // 2 + i * 115 + int(20 * math.sin(t_norm * 2 * math.pi))
    draw.line(
        [(x_top, horizon_y), (x_bot, H)],
        fill=(theme["accent"][0], theme["accent"][1], theme["accent"][2], 55),
        width=2,
    )
  for row in range(1, 7):
    frac = ((row / 7.0) + t_norm * (1.0 / 7.0)) % 1.0
    y_line = int(horizon_y + (H - horizon_y) * (frac**1.6))
    draw.line(
        [(0, y_line), (W, y_line)],
        fill=(
            theme["secondary"][0],
            theme["secondary"][1],
            theme["secondary"][2],
            65,
        ),
        width=2,
    )

  # Glowing aura behind center focal emblem
  glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
  gdraw = ImageDraw.Draw(glow)
  pulse = int(14 * math.sin(t_norm * 2 * math.pi))
  cx, cy = W // 2, 435 + int(12 * math.cos(t_norm * 2 * math.pi))
  gdraw.ellipse(
      [cx - 125 - pulse, cy - 125 - pulse, cx + 125 + pulse, cy + 125 + pulse],
      fill=(
          theme["accent"][0],
          theme["accent"][1],
          theme["accent"][2],
          75,
      ),
  )
  glow = glow.filter(ImageFilter.GaussianBlur(28))
  img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
  draw = ImageDraw.Draw(img, "RGBA")

  # Rotating geometric frame & stylized character silhouette
  angle = t_norm * 360.0
  for k in range(8):
    ang = math.radians(angle + k * 45)
    r_in, r_out = 96, 114
    x1, y1 = cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)
    x2, y2 = cx + r_out * math.cos(ang), cy + r_out * math.sin(ang)
    draw.line(
        [(x1, y1), (x2, y2)],
        fill=(theme["accent"][0], theme["accent"][1], theme["accent"][2], 190),
        width=3,
    )

  # Stylized character figure with visor/headphones vibe
  bob = int(8 * math.sin(t_norm * 4 * math.pi))
  hy = cy - 28 + bob
  draw.ellipse(
      [cx - 38, hy - 38, cx + 38, hy + 38],
      fill=(255, 214, 178, 255),
      outline=theme["accent"],
      width=3,
  )
  # Visor / shades
  draw.rounded_rectangle(
      [cx - 32, hy - 12, cx + 32, hy + 10],
      radius=6,
      fill=(15, 23, 42, 245),
      outline=theme["secondary"],
      width=2,
  )
  # Torso jacket
  draw.rounded_rectangle(
      [cx - 52, hy + 42, cx + 52, hy + 118],
      radius=20,
      fill=(24, 28, 48, 255),
      outline=theme["secondary"],
      width=3,
  )

  # Top badge (e.g., SCENE 1/8 · LEVEL UP)
  badge_label = f"SCENE {idx + 1}/{max(1, total)}  •  {theme['badge']}"
  draw.rounded_rectangle(
      [32, 48, W - 32, 92],
      radius=14,
      fill=(10, 12, 24, 215),
      outline=theme["accent"],
      width=2,
  )
  draw.text(
      (50, 58), badge_label, fill=theme["accent"], font=f_badge
  )

  # Hook / On-screen text card
  ost_wrapped = textwrap.fill((scene.get("on_screen_text") or "").strip(), 22)
  if ost_wrapped:
    draw.rounded_rectangle(
        [28, 114, W - 28, 255],
        radius=18,
        fill=(10, 12, 24, 210),
        outline=theme["secondary"],
        width=2,
    )
    draw.multiline_text(
        (46, 130),
        ost_wrapped,
        fill=(255, 255, 255, 255),
        font=f_ost,
        spacing=6,
    )

  # Lower caption / narration card
  nar_wrapped = textwrap.fill((scene.get("narration") or "").strip(), 34)
  draw.rounded_rectangle(
      [24, H - 255, W - 24, H - 56],
      radius=20,
      fill=(8, 10, 20, 235),
      outline=theme["accent"],
      width=2,
  )
  draw.multiline_text(
      (42, H - 235),
      nar_wrapped,
      fill=(248, 250, 252, 255),
      font=f_nar,
      spacing=6,
  )

  # Progress bar along very bottom
  bar_w = int((W - 48) * max(0.0, min(1.0, global_progress)))
  draw.rounded_rectangle([24, H - 30, W - 24, H - 18], radius=6, fill=(255, 255, 255, 50))
  if bar_w > 6:
    draw.rounded_rectangle(
        [24, H - 30, 24 + bar_w, H - 18], radius=6, fill=theme["accent"]
    )

  return img


def build_voice_track(scenes, tmp_dir):
  voice_wav = os.path.join(tmp_dir, "voice.wav")
  silence_wav = os.path.join(tmp_dir, "silence.wav")
  total_sec = sum(max(3, min(7, int(sc.get("seconds", 6)))) for sc in scenes)
  total_sec = max(3, total_sec)

  # Base silent track matching exact video duration
  subprocess.run(
      [
          "ffmpeg",
          "-y",
          "-f",
          "lavfi",
          "-i",
          f"anullsrc=r=44100:cl=mono:d={total_sec}",
          "-c:a",
          "pcm_s16le",
          silence_wav,
      ],
      check=True,
      stdout=subprocess.DEVNULL,
      stderr=subprocess.DEVNULL,
  )

  voice_clips = []
  offset_sec = 0.0
  for i, sc in enumerate(scenes):
    secs = float(max(3, min(7, int(sc.get("seconds", 6)))))
    narration = (sc.get("narration") or sc.get("on_screen_text") or "").strip()
    if narration:
      mp3_part = os.path.join(tmp_dir, f"tts_{i}.mp3")
      wav_part = os.path.join(tmp_dir, f"tts_{i}.wav")
      try:
        gTTS(text=narration, lang="en").save(mp3_part)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                mp3_part,
                "-af",
                "apad",
                "-t",
                str(secs),
                "-ar",
                "44100",
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                wav_part,
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        voice_clips.append((wav_part, int(offset_sec * 1000)))
      except Exception:
        pass
    offset_sec += secs

  if not voice_clips:
    return silence_wav, total_sec

  # Mix delayed TTS clips over silence
  inputs = ["-i", silence_wav]
  filter_parts = []
  mix_labels = ["[0:a]"]
  for idx, (wav_path, delay_ms) in enumerate(voice_clips, start=1):
    inputs.extend(["-i", wav_path])
    label = f"[v{idx}]"
    filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}{label}")
    mix_labels.append(label)

  filter_parts.append(
      f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0[aout]"
  )
  subprocess.run(
      [
          "ffmpeg",
          "-y",
          *inputs,
          "-filter_complex",
          ";".join(filter_parts),
          "-map",
          "[aout]",
          "-c:a",
          "pcm_s16le",
          voice_wav,
      ],
      check=True,
      stdout=subprocess.DEVNULL,
      stderr=subprocess.DEVNULL,
  )
  return voice_wav, total_sec


@app.post("/render")
async def render_video(req: Request):
  body = await req.json()
  scenes = body.get("scenes", []) or [
      {
          "seconds": 5,
          "visual": "city",
          "on_screen_text": "Quick Short",
          "narration": body.get("title", "Automated video short"),
      }
  ]
  vid_id = uuid.uuid4().hex[:10]
  mp4_path = os.path.join(OUTPUT_DIR, f"{vid_id}.mp4")

  f_badge = get_font(20, bold=True)
  f_ost = get_font(28, bold=True)
  f_nar = get_font(22, bold=False)

  with tempfile.TemporaryDirectory() as tmp:
    # 1. Render stylized frames
    idx_frame = 0
    total_frames = sum(
        max(1, max(3, min(7, int(sc.get("seconds", 6)))) * FPS) for sc in scenes
    )
    for i, sc in enumerate(scenes):
      secs = max(3, min(7, int(sc.get("seconds", 6))))
      n_frames = max(1, secs * FPS)
      for f in range(n_frames):
        t_norm = f / max(1, n_frames)
        g_prog = (idx_frame + 1) / max(1, total_frames)
        frame = draw_stylized_frame(
            sc, i, len(scenes), t_norm, g_prog, f_badge, f_ost, f_nar
        )
        frame.save(os.path.join(tmp, f"f_{idx_frame:05d}.png"))
        idx_frame += 1

    # 2. Build voiceover + subtle lo-fi pulse audio track
    voice_wav, total_sec = build_voice_track(scenes, tmp)
    beat_filter = (
        f"sine=frequency=65:duration={total_sec},volume=0.06[sub];"
        f"[1:a]volume=1.35[voice];"
        f"[voice][sub]amix=inputs=2:duration=shortest[audio_final]"
    )

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            str(FPS),
            "-i",
            os.path.join(tmp, "f_%05d.png"),
            "-i",
            voice_wav,
            "-filter_complex",
            beat_filter,
            "-map",
            "0:v:0",
            "-map",
            "[audio_final]",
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


@app.get("/video/{filename}")
def get_video(filename: str):
  path = os.path.join(OUTPUT_DIR, filename)
  if not os.path.exists(path):
    return JSONResponse({"error": "not found"}, status_code=404)
  return FileResponse(path, media_type="video/mp4")
