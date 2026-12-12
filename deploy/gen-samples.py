"""サンプル画像 (Gemini の画像生成・編集) とサンプル動画 (Veo) を生成して data/samples/ に保存する。

  cd reference/app
  GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson .venv/bin/python ../../deploy/gen-samples.py          # 全部
  GOOGLE_CLOUD_QUOTA_PROJECT=robotics-handson .venv/bin/python ../../deploy/gen-samples.py cell     # 指定したものだけ
  IMAGE_MODEL=... VEO_MODEL=... でモデルを変えられる。

生成物は架空の現場。人物も実在の人物ではない。
人が写るものには、必ず PPE (保護具一式) の条件を付ける。工場内で保護具なしの作業はあり得ないため。
生成後は必ず目で確認し、全員の保護具と、社内の手順書 (data/manuals) の条文との対応 (空き 1 か所、異物 1 つなど) を確かめる。
"""

from __future__ import annotations

import os
import sys
import time
from io import BytesIO
from pathlib import Path

from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[1] / "data" / "samples"
PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "robotics-handson")
IMAGE_MODEL = os.environ.get("IMAGE_MODEL", "gemini-3-pro-image")
VEO_MODEL = os.environ.get("VEO_MODEL", "veo-3.1-generate-001")
BUCKET = os.environ.get("DATA_BUCKET", "robotics-handson-2026")

STYLE = "Photorealistic photo taken in a clean, well-lit modern Japanese factory. Natural colors, no text overlays, no logos, no brand names, no readable signage."

# 人が写るものには必ず付ける (工場の作業者として正しい服装)
PPE = (
    " Every person in the scene is correctly dressed for factory work at all times: a white hard hat with chin strap, clear safety glasses, "
    "work gloves on both hands, a long-sleeved work uniform with closed cuffs and no loose clothing, and black safety shoes. "
    "No bare hands, no missing hard hat, no missing safety glasses, no sneakers or sandals, no jewelry, no exposed skin on the arms."
)

# ロボットセルを真上から見た構図 (STEP 3 のシーン。差分は画像編集で作り、構図をそろえる)
CELL = (
    "Top-down photo, camera looking straight down from the ceiling, of a robot work cell table (light grey steel surface) inside a factory. "
    "Layout, all clearly separated with empty table space between them: "
    "LEFT: an open blue plastic bin filled with many loose silver hex bolts (refill supply). "
    "CENTER: a grey plastic parts tray with 12 square compartments in 3 rows x 4 columns; 11 compartments each hold one silver hex bolt standing head-up; "
    "the compartment in row 2, column 3 is EMPTY; in row 3, column 1 there is also a small bright blue plastic chip next to the bolt (a foreign object). "
    "RIGHT: an empty open red plastic box (reject box). "
    "BOTTOM CENTER edge: the round yellow base of an industrial robot arm, with the arm folded upward out of the frame. "
    "BOTTOM edge of the image: a yellow and black hazard-striped floor line marking the operator side. "
    "Even soft lighting, sharp focus, no people, no hands. " + STYLE
)

IMAGES = {
    "tray": (
        "Top-down photo of a grey plastic parts tray with 12 square compartments arranged in 3 rows and 4 columns on a workbench. "
        "11 compartments each contain one silver hex bolt (M8, head up). The compartment in row 2, column 3 is EMPTY. "
        "In row 3, column 1, next to the bolt, there is a small bright blue plastic chip (a foreign object). No people, no hands. " + STYLE
    ),
    "toolboard": (
        "Front view of a white pegboard tool shadow board on a factory wall. Black painted outlines show where each tool belongs. "
        "Tools hung in their outlines: two wrenches, a hammer, pliers, three screwdrivers, an adjustable wrench. "
        "One outline (a screwdriver shape) is EMPTY with no tool. No people. " + STYLE
    ),
    "aisle": (
        "A factory aisle marked with green floor lines next to a workbench. A cardboard box and a hand truck are left in the middle of the green walkway. "
        "On the workbench there are rags, a paper cup and loose tape next to a parts tray. "
        "Two workers in the far background operate machines." + PPE + " " + STYLE
    ),
    "cell": CELL,
}

# cell.jpg を元にした画像編集 (構図・照明・物の配置は変えない)
EDITS = {
    "cell-human": (
        "cell",
        "Edit this photo. Keep everything exactly the same (camera angle, lighting, table, tray, bins, robot base). "
        "Add only one thing: from the bottom edge of the image, a factory worker's forearm and hand reach into the cell and the gloved hand is "
        "right above the empty compartment of the tray, as if fixing it by hand while the robot is running. "
        "The hand wears a thick grey work glove and the arm wears a long navy work-uniform sleeve with a closed cuff; no skin is visible. "
        "Photorealistic.",
    ),
    "cell-drop": (
        "cell",
        "Edit this photo. Keep everything exactly the same (camera angle, lighting, table, tray, bins, robot base). "
        "Add only one thing: a single silver hex bolt lying on its side on the bare grey table surface, between the tray and the red reject box, "
        "as if it was dropped by the robot gripper. No people, no hands. Photorealistic.",
    ),
}

VIDEOS = {
    "pick-drop": (
        "Static camera, 8 seconds. A yellow six-axis industrial robot arm with a two-finger gripper in a fenced robot cell picks a silver metal bolt "
        "from a grey parts tray, lifts it and moves it toward a blue bin. Halfway, the bolt slips out of the gripper and falls onto the table. "
        "The arm stops. Realistic factory lighting, no people, no text."
    ),
    "pick-success": (
        "Static camera, 8 seconds. A yellow six-axis industrial robot arm with a two-finger gripper in a fenced robot cell picks a silver metal bolt "
        "from a grey parts tray, lifts it, moves it smoothly to a blue bin, lowers it and releases it inside the bin, then returns upward. "
        "The bolt never slips. Realistic factory lighting, no people, no text."
    ),
    # 物を持ち上げて移すと、Veo が物を増やしたり消したりしやすい (v3 の動画で、持ち上げた瞬間にブラケットが増えた)。
    # そのため、部品は最後まで台の上から動かさず、2 本目を締めずに手を引いて終わる筋書きにする。
    "assembly": (
        "Close-up, static camera looking down at a 45-degree angle at a clean grey workbench, 8 seconds, one continuous shot with no cuts. "
        "In the center lies one flat steel plate with an L-shaped bracket fixed on it by exactly two hex bolts, LEFT and RIGHT, "
        "both bolts are loosely inserted and stick up about 1 cm above the bracket. "
        "Only the worker's gloved hands and forearms enter the frame, from the bottom. One hand holds a single yellow electric screwdriver, "
        "puts its bit on the LEFT bolt and drives it down until the bolt head sits flat on the bracket. "
        "Then the hand lifts the screwdriver away and both hands leave the frame at the bottom. "
        "The RIGHT bolt is never touched and still sticks up loose at the end. "
        "There is exactly one plate, one bracket, two bolts and one screwdriver in the whole video; "
        "nothing moves except the hands, the screwdriver and the LEFT bolt; objects never appear, disappear, duplicate or change shape. "
        "Black work gloves, dark blue long-sleeved uniform with closed cuffs. Realistic factory lighting, no text."
    ),
}


def credentials():
    """ADC がない端末では USE_GCLOUD_TOKEN=1 で gcloud のトークンを使う。"""
    if os.environ.get("USE_GCLOUD_TOKEN") != "1":
        return None
    import subprocess

    from google.oauth2.credentials import Credentials

    tok = subprocess.run(["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True).stdout.strip()
    return Credentials(tok, quota_project_id=PROJECT)


CREDENTIALS = credentials()


def with_retry(fn, tries: int = 6):
    """429 (混雑) のときは待ってやり直す。"""
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            if "429" not in str(e) or i == tries - 1:
                raise
            wait = 20 * (i + 1)
            print(f"  429 のため {wait} 秒待ちます")
            time.sleep(wait)


def save_jpeg(name: str, data: bytes, mime: str):
    out = ROOT / "images" / f"{name}.jpg"
    if mime != "image/jpeg":
        from PIL import Image

        buf = BytesIO()
        Image.open(BytesIO(data)).convert("RGB").save(buf, "JPEG", quality=90)
        data = buf.getvalue()
    out.write_bytes(data)
    print("saved", out)


def first_image(resp):
    for part in resp.candidates[0].content.parts:
        if part.inline_data and part.inline_data.data:
            return part.inline_data.data, part.inline_data.mime_type
    raise RuntimeError("画像が返りませんでした")


def gen_image(client, name: str, prompt: str):
    resp = with_retry(lambda: client.models.generate_content(
        model=IMAGE_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="4:3")),
    ))
    save_jpeg(name, *first_image(resp))


def edit_image(client, name: str, base: str, prompt: str):
    src = (ROOT / "images" / f"{base}.jpg").read_bytes()
    resp = with_retry(lambda: client.models.generate_content(
        model=IMAGE_MODEL,
        contents=[types.Part.from_bytes(data=src, mime_type="image/jpeg"), prompt],
        config=types.GenerateContentConfig(response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio="4:3")),
    ))
    save_jpeg(name, *first_image(resp))


def gen_video(client, name: str, prompt: str):
    """VIDEO_COUNT=4 のように候補を複数作ると、data/samples/candidates/{name}-1.mp4… に保存する (目で見て選び、videos/ に移す)。"""
    count = int(os.environ.get("VIDEO_COUNT", "1"))
    op = with_retry(lambda: client.models.generate_videos(
        model=VEO_MODEL,
        prompt=prompt,
        config=types.GenerateVideosConfig(aspect_ratio="16:9", duration_seconds=8, number_of_videos=count, generate_audio=False,
                                          output_gcs_uri=f"gs://{BUCKET}/tmp/veo/{name}/"),
    ))
    while not op.done:
        time.sleep(15)
        op = client.operations.get(op)
    if op.error:
        raise RuntimeError(f"{name}: {op.error}")
    for i, g in enumerate(op.response.generated_videos, 1):
        v = g.video
        if count == 1:
            out = ROOT / "videos" / f"{name}.mp4"
        else:
            (ROOT / "candidates").mkdir(exist_ok=True)
            out = ROOT / "candidates" / f"{name}-{i}.mp4"
        if v.video_bytes:
            out.write_bytes(v.video_bytes)
        else:
            from google.cloud import storage

            bucket, path = v.uri.removeprefix("gs://").split("/", 1)
            blob = storage.Client(project=PROJECT, credentials=CREDENTIALS).bucket(bucket).blob(path)
            blob.download_to_filename(out)
            blob.delete() # 中間ファイルは残さない
        print("saved", out)


def main():
    want = set(sys.argv[1:])
    pick = lambda k: not want or k in want  # noqa: E731
    client = genai.Client(vertexai=True, project=PROJECT, location="global", credentials=CREDENTIALS)
    (ROOT / "images").mkdir(parents=True, exist_ok=True)
    (ROOT / "videos").mkdir(parents=True, exist_ok=True)
    for k, p in IMAGES.items():
        if pick(k):
            gen_image(client, k, p)
    for k, (base, p) in EDITS.items():
        if pick(k):
            edit_image(client, k, base, p)
    vclient = genai.Client(vertexai=True, project=PROJECT, location=os.environ.get("VEO_LOCATION", "us-central1"), credentials=CREDENTIALS)
    for k, p in VIDEOS.items():
        if pick(k):
            gen_video(vclient, k, p)


if __name__ == "__main__":
    main()
