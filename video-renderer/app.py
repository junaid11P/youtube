import base64
import math
import os
import re
import subprocess
import tempfile
import textwrap
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont
import requests

app = FastAPI()
OUTPUT_DIR = "/tmp/videos"
os.makedirs(OUTPUT_DIR, exist_ok=True)

W, H, FPS = 540, 960, 4

TIKTOK_VOICES = {
    "male": "en_us_006",
    "female": "en_us_001",
}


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


SCENES_STYLE = {
    "gaming": {
        "wall_top": (18, 12, 42),
        "wall_bot": (36, 18, 72),
        "floor_a": (28, 16, 58),
        "floor_b": (16, 10, 36),
        "rim": (0, 245, 212),
        "accent": (255, 56, 136),
        "mood": "hyped",
    },
    "road": {
        "wall_top": (28, 20, 48),
        "wall_bot": (78, 36, 46),
        "floor_a": (52, 34, 44),
        "floor_b": (26, 18, 28),
        "rim": (255, 190, 11),
        "accent": (251, 86, 7),
        "mood": "curious",
    },
    "music": {
        "wall_top": (24, 10, 52),
        "wall_bot": (68, 20, 102),
        "floor_a": (48, 16, 82),
        "floor_b": (22, 9, 44),
        "rim": (247, 37, 133),
        "accent": (76, 201, 240),
        "mood": "hyped",
    },
    "movie": {
        "wall_top": (14, 16, 28),
        "wall_bot": (32, 24, 54),
        "floor_a": (24, 20, 42),
        "floor_b": (12, 12, 24),
        "rim": (255, 183, 3),
        "accent": (230, 57, 70),
        "mood": "serious",
    },
    "city": {
        "wall_top": (12, 24, 48),
        "wall_bot": (22, 54, 92),
        "floor_a": (20, 42, 72),
        "floor_b": (10, 22, 42),
        "rim": (56, 189, 248),
        "accent": (168, 85, 247),
        "mood": "smirk",
    },
}


def safe_seconds(val, default=5):
  try:
    n = int(float(val))
    return max(3, min(7, n))
  except (TypeError, ValueError):
    return default


def clean_text_for_speech(text: str) -> str:
  if not text:
    return ""
  text = re.sub(r"[*`_#\"']", "", str(text))
  text = re.sub(r"\s+", " ", text).strip()
  return text


def synthesize_scene_mp3(
    text: str, out_mp3: str, voice_gender: str = "male"
) -> bool:
  cleaned = clean_text_for_speech(text)
  if not cleaned:
    return False
  snippet = cleaned[:280]

  voice_id = TIKTOK_VOICES.get(voice_gender, "en_us_006")
  try:
    resp = requests.post(
        "https://tiktok-tts.weilnet.workers.dev/api/generation",
        json={"text": snippet, "voice": voice_id},
        timeout=15,
    )
    if resp.status_code == 200:
      data = resp.json() if resp.content else {}
      b64_audio = data.get("data")
      if b64_audio:
        audio_bytes = base64.b64decode(b64_audio)
        with open(out_mp3, "wb") as f:
          f.write(audio_bytes)
        if os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0:
          return True
  except Exception as exc:
    print(f"[tts] TikTok TTS failed ({voice_id}), falling back to gTTS: {exc}")

  try:
    gTTS(text=snippet, lang="en", slow=False).save(out_mp3)
    return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 0
  except Exception as exc:
    print(f"[tts] gTTS fallback failed: {exc}")
    return False


def project_3d(x, y, z, cam_x, cam_y, fov=420.0):
  dz = max(120.0, z)
  sx = (W / 2.0) + ((x - cam_x) * fov) / dz
  sy = (H * 0.46) + ((y - cam_y) * fov) / dz
  return int(sx), int(sy)


def draw_3d_room(draw, style, t_norm, scene_idx):
  cam_x = 45.0 * math.sin(t_norm * 2 * math.pi + scene_idx)
  cam_y = -18.0 + 10.0 * math.cos(t_norm * 2 * math.pi)

  draw.rectangle([0, 0, W, H], fill=style["wall_top"])

  room_w = 340.0
  room_h = 220.0
  z_near = 190.0
  z_far = 920.0

  tl = project_3d(-room_w, -room_h, z_far, cam_x, cam_y)
  tr = project_3d(room_w, -room_h, z_far, cam_x, cam_y)
  br = project_3d(room_w, room_h * 0.55, z_far, cam_x, cam_y)
  bl = project_3d(-room_w, room_h * 0.55, z_far, cam_x, cam_y)
  draw.polygon([tl, tr, br, bl], fill=style["wall_bot"])

  ntl = project_3d(-room_w, -room_h, z_near, cam_x, cam_y)
  ntr = project_3d(room_w, -room_h, z_near, cam_x, cam_y)
  nbr = project_3d(room_w, room_h * 0.55, z_near, cam_x, cam_y)
  nbl = project_3d(-room_w, room_h * 0.55, z_near, cam_x, cam_y)

  draw.polygon([ntl, tl, bl, nbl], fill=style["floor_b"])
  draw.polygon([ntr, tr, br, nbr], fill=style["floor_b"])
  draw.polygon([bl, br, nbr, nbl], fill=style["floor_a"])

  num_z_lines = 10
  for i in range(num_z_lines + 1):
    frac = ((i / num_z_lines) + t_norm * (1.0 / num_z_lines)) % 1.0
    z_val = z_far - frac * (z_far - z_near)
    p1 = project_3d(-room_w, room_h * 0.55, z_val, cam_x, cam_y)
    p2 = project_3d(room_w, room_h * 0.55, z_val, cam_x, cam_y)
    alpha = int(45 + 135 * (1.0 - frac))
    draw.line(
        [p1, p2],
        fill=(style["rim"][0], style["rim"][1], style["rim"][2], alpha),
        width=2,
    )

  for gx in range(-5, 6):
    x_world = gx * 68.0
    p_back = project_3d(x_world, room_h * 0.55, z_far, cam_x, cam_y)
    p_front = project_3d(x_world, room_h * 0.55, z_near, cam_x, cam_y)
    draw.line(
        [p_back, p_front],
        fill=(style["accent"][0], style["accent"][1], style["accent"][2], 95),
        width=2,
    )

  plat_w = 135.0
  plat_z1, plat_z2 = 340.0, 520.0
  plat_y = room_h * 0.55
  c1 = project_3d(-plat_w, plat_y, plat_z2, cam_x, cam_y)
  c2 = project_3d(plat_w, plat_y, plat_z2, cam_x, cam_y)
  c3 = project_3d(plat_w, plat_y, plat_z1, cam_x, cam_y)
  c4 = project_3d(-plat_w, plat_y, plat_z1, cam_x, cam_y)
  draw.polygon(
      [c1, c2, c3, c4],
      fill=(style["rim"][0], style["rim"][1], style["rim"][2], 45),
      outline=(style["rim"][0], style["rim"][1], style["rim"][2], 210),
  )


def draw_expressive_2d_character(draw, style, t_norm, frame_idx):
  mood = style["mood"]
  bounce = int(9 * abs(math.sin(t_norm * 3 * math.pi)))
  tilt = 5.0 * math.sin(t_norm * 2 * math.pi)
  cx = int(W * 0.5 + 18 * math.sin(t_norm * 2 * math.pi))
  cy = int(H * 0.54 - bounce)

  torso_box = [cx - 56, cy + 36, cx + 56, cy + 152]
  draw.rounded_rectangle(
      torso_box,
      radius=26,
      fill=(30, 34, 54, 255),
      outline=(10, 12, 20, 255),
      width=5,
  )
  draw.line([(cx, cy + 44), (cx, cy + 144)], fill=style["accent"], width=4)

  hx = cx + int(tilt * 0.8)
  hy = cy - 22
  hr = 54
  draw.ellipse(
      [hx - hr, hy - hr, hx + hr, hy + hr],
      fill=(255, 214, 176, 255),
      outline=(10, 12, 20, 255),
      width=5,
  )
  draw.pieslice(
      [hx - hr - 2, hy - hr - 8, hx + hr + 2, hy + 8],
      start=185,
      end=355,
      fill=style["accent"],
      outline=(10, 12, 20, 255),
      width=4,
  )

  is_blinking = (frame_idx % 12) == 0
  eye_y = hy - 4
  left_eye_x = hx - 20
  right_eye_x = hx + 20

  if is_blinking:
    draw.line(
        [(left_eye_x - 10, eye_y), (left_eye_x + 10, eye_y)],
        fill=(15, 18, 30, 255),
        width=4,
    )
    draw.line(
        [(right_eye_x - 10, eye_y), (right_eye_x + 10, eye_y)],
        fill=(15, 18, 30, 255),
        width=4,
    )
  else:
    for ex in (left_eye_x, right_eye_x):
      draw.ellipse(
          [ex - 11, eye_y - 13, ex + 11, eye_y + 13],
          fill=(255, 255, 255, 255),
          outline=(10, 12, 20, 255),
          width=3,
      )
      px = ex + int(3 * math.sin(t_norm * 2 * math.pi))
      py = eye_y + int(2 * math.cos(t_norm * 2 * math.pi))
      draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(15, 18, 30, 255))

  brow_offset = -5 if mood == "hyped" else (-2 if mood == "curious" else 2)
  draw.line(
      [
          (left_eye_x - 12, eye_y - 16 + brow_offset),
          (left_eye_x + 11, eye_y - 20),
      ],
      fill=(15, 18, 30, 255),
      width=4,
  )
  draw.line(
      [
          (right_eye_x - 11, eye_y - 20),
          (right_eye_x + 12, eye_y - 16 + brow_offset),
      ],
      fill=(15, 18, 30, 255),
      width=4,
  )

  mouth_y = hy + 24
  talk_open = abs(math.sin(t_norm * 10 * math.pi))
  if talk_open > 0.35:
    mh = int(5 + 11 * talk_open)
    draw.rounded_rectangle(
        [hx - 14, mouth_y - mh // 2, hx + 14, mouth_y + mh // 2],
        radius=6,
        fill=(180, 35, 65, 255),
        outline=(10, 12, 20, 255),
        width=3,
    )
  else:
    draw.arc(
        [hx - 15, mouth_y - 6, hx + 15, mouth_y + 8],
        start=10,
        end=170,
        fill=(15, 18, 30, 255),
        width=4,
    )


def render_frame(
    scene, idx, total, t_norm, progress, frame_idx, f_tag, f_ost, f_nar
):
  visual = str(scene.get("visual") or "default").lower()
  style = SCENES_STYLE.get(
      visual,
      {
          "wall_top": (15, 23, 42),
          "wall_bot": (38, 28, 74),
          "floor_a": (30, 24, 58),
          "floor_b": (14, 14, 30),
          "rim": (56, 189, 248),
          "accent": (244, 63, 94),
          "mood": "curious",
      },
  )

  base = Image.new("RGBA", (W, H), (*style["wall_top"], 255))
  draw = ImageDraw.Draw(base, "RGBA")

  draw_3d_room(draw, style, t_norm, idx)
  draw_expressive_2d_character(draw, style, t_norm, frame_idx)

  tag_txt = f"CLIP {idx + 1}/{max(1, total)}  •  {visual.upper()}"
  draw.rounded_rectangle(
      [28, 42, W - 28, 84],
      radius=12,
      fill=(10, 12, 22, 220),
      outline=style["rim"],
      width=2,
  )
  draw.text((44, 51), tag_txt, fill=style["rim"], font=f_tag)

  ost_raw = str(scene.get("on_screen_text") or "").strip()
  ost = textwrap.fill(ost_raw, 22) if ost_raw else ""
  if ost:
    draw.rounded_rectangle(
        [28, 102, W - 28, 232],
        radius=16,
        fill=(10, 12, 22, 215),
        outline=style["accent"],
        width=2,
    )
    draw.multiline_text(
        (44, 118), ost, fill=(255, 255, 255, 255), font=f_ost, spacing=6
    )

  nar_raw = str(scene.get("narration") or "").strip()
  nar = textwrap.fill(nar_raw, 34) if nar_raw else ""
  draw.rounded_rectangle(
      [24, H - 245, W - 24, H - 52],
      radius=18,
      fill=(8, 10, 20, 235),
      outline=style["rim"],
      width=2,
  )
  draw.multiline_text(
      (40, H - 226), nar, fill=(248, 250, 252, 255), font=f_nar, spacing=6
  )

  bar_w = int((W - 48) * max(0.0, min(1.0, progress)))
  draw.rounded_rectangle(
      [24, H - 28, W - 24, H - 18], radius=5, fill=(255, 255, 255, 55)
  )
  if bar_w > 6:
    draw.rounded_rectangle(
        [24, H - 28, 24 + bar_w, H - 18], radius=5, fill=style["accent"]
    )

  return base.convert("RGB")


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
              "visual": "city",
              "on_screen_text": "Ricks Clips Style",
              "narration": str(
                  body.get("title") if isinstance(body, dict) else ""
              )
              or "Short video clip",
          }
      ]

    vid_id = uuid.uuid4().hex[:10]
    mp4_path = os.path.join(OUTPUT_DIR, f"{vid_id}.mp4")

    f_tag = get_font(19, bold=True)
    f_ost = get_font(27, bold=True)
    f_nar = get_font(21, bold=False)

    with tempfile.TemporaryDirectory() as tmp:
      frame_idx = 0
      total_frames = sum(
          max(1, safe_seconds(sc.get("seconds"), 5) * FPS) for sc in scenes
      )
      for i, sc in enumerate(scenes):
        secs = safe_seconds(sc.get("seconds"), 5)
        n_frames = max(1, secs * FPS)
        for f in range(n_frames):
          t_norm = f / max(1, n_frames)
          prog = (frame_idx + 1) / max(1, total_frames)
          img = render_frame(
              sc, i, len(scenes), t_norm, prog, frame_idx, f_tag, f_ost, f_nar
          )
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
