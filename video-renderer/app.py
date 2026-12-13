import math, os, subprocess, tempfile, textwrap, uuid
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageDraw, ImageFont

app = FastAPI()
OUTPUT_DIR = "/tmp/videos"
os.makedirs(OUTPUT_DIR, exist_ok=True)
W, H, FPS = 540, 960, 4


def get_font(size):
  for p in [
      "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
      "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
  ]:
    if os.path.exists(p):
      return ImageFont.truetype(p, size)
  return ImageFont.load_default()


def draw_frame(scene, idx, total, t_norm, f_ost, f_nar):
  visual = scene.get("visual", "default")
  colors = {
      "gaming": (24, 18, 52),
      "road": (55, 42, 68),
      "music": (45, 20, 80),
      "movie": (28, 20, 46),
      "city": (22, 32, 66),
  }
  img = Image.new("RGB", (W, H), colors.get(visual, (24, 34, 62)))
  draw = ImageDraw.Draw(img)
  bob = int(10 * math.sin(t_norm * 4 * math.pi))
  cx, cy = W // 2, 480 + bob
  draw.ellipse([cx - 34, cy - 75, cx + 34, cy - 7], fill=(255, 205, 168))
  draw.rounded_rectangle(
      [cx - 42, cy - 5, cx + 42, cy + 68], radius=16, fill=(78, 124, 255)
  )
  draw.multiline_text(
      (45, 130),
      textwrap.fill(scene.get("on_screen_text", ""), 24),
      fill=(255, 90, 145),
      font=f_ost,
  )
  draw.rounded_rectangle(
      [24, H - 220, W - 24, H - 55], radius=16, fill=(12, 15, 28)
  )
  draw.multiline_text(
      (40, H - 200),
      textwrap.fill(scene.get("narration", ""), 36),
      fill=(245, 248, 255),
      font=f_nar,
  )
  return img


@app.post("/render")
async def render_video(req: Request):
  body = await req.json()
  scenes = body.get("scenes", [])
  vid_id = uuid.uuid4().hex[:10]
  mp4_path = os.path.join(OUTPUT_DIR, f"{vid_id}.mp4")
  f_ost, f_nar = get_font(26), get_font(20)
  with tempfile.TemporaryDirectory() as tmp:
    idx_frame = 0
    for i, sc in enumerate(scenes):
      secs = max(3, min(7, int(sc.get("seconds", 6))))
      n_frames = max(1, secs * FPS)
      for f in range(n_frames):
        draw_frame(sc, i, len(scenes), f / n_frames, f_ost, f_nar).save(
            os.path.join(tmp, f"f_{idx_frame:05d}.png")
        )
        idx_frame += 1
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            str(FPS),
            "-i",
            os.path.join(tmp, "f_%05d.png"),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            mp4_path,
        ],
        check=True,
    )
  base_url = str(req.base_url).rstrip("/")
  return {"video_url": f"{base_url}/video/{vid_id}.mp4"}


@app.get("/video/{filename}")
def get_video(filename: str):
  path = os.path.join(OUTPUT_DIR, filename)
  if not os.path.exists(path):
    return JSONResponse({"error": "not found"}, status_code=404)
  return FileResponse(path, media_type="video/mp4")
