"""챕터 위치 검증용 미리보기 — 실제 프레임에 챕터를 합성해 PNG로 뽑는다.

캡컷을 열지 않고도 "소주제가 잘리는지 / 전부 같은 자리에 붙는지"를 눈으로
확인할 수 있어야 한다. 폭·좌표는 `capcut_text`가 계산한다 — 배치 스크립트와
같은 계산을 써야 검증이 의미가 있다.

Usage:
    python3 helpers/preview_chapters.py <프로젝트명>              # 전 챕터 + 대조표
    python3 helpers/preview_chapters.py <프로젝트명> --calibrate  # 글자크기 후보 비교
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import capcut_text as ct

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
OUT = Path(__file__).resolve().parents[1] / "output/chapter_preview"

CHAP_SIZE = 5.0
LIME = (208, 254, 24)
STROKE_PX = 5
SHEET_COLS, SHEET_W = 3, 640     # 대조표 격자


def chapters(d: dict) -> list[dict]:
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    out = []
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if t and t.get("font_size") == CHAP_SIZE:
                out.append({"t": s["target_timerange"]["start"] / 1e6,
                            "text": json.loads(t["content"])["text"],
                            "x": s["clip"]["transform"]["x"],
                            "y": s["clip"]["transform"]["y"],
                            "ls": t.get("letter_spacing", 0.0)})
    out.sort(key=lambda c: c["t"])
    return out


def grab(video: Path, t: float) -> Image.Image:
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
         "-frames:v", "1", "-vf", f"scale={ct.CANVAS_W}:{ct.CANVAS_H}",
         "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode()[:300])
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def draw_chapter(img: Image.Image, c: dict, px: int | None = None) -> tuple[float, float]:
    """캡컷 좌표대로 얹고 (좌측끝px, 우측끝px)을 돌려준다."""
    size = CHAP_SIZE if px is None else px / ct.PX_PER_SIZE
    w, h, lh = ct.measure(c["text"], size, c["ls"])
    x0, y0 = ct.box_px(c["x"], c["y"], w, h)

    font = ImageFont.truetype(str(ct.FONT_SUB), ct.font_px(size))
    track = c["ls"] * ct.font_px(size)
    dr = ImageDraw.Draw(img)
    for i, line in enumerate(c["text"].split("\n")):
        cx, cy = x0, y0 + i * lh
        for ch in line:                      # 자간을 직접 먹여야 캡컷과 같아진다
            dr.text((cx, cy), ch, font=font, fill=LIME,
                    stroke_width=STROKE_PX, stroke_fill=(0, 0, 0))
            cx += font.getlength(ch) + track
    return x0, x0 + w


def sheet(paths: list[Path], dest: Path) -> None:
    """전 챕터를 한 장에 모아 좌측 정렬을 한눈에 보게 한다."""
    thumbs = [Image.open(p) for p in paths]
    tw, th = SHEET_W, round(SHEET_W * ct.CANVAS_H / ct.CANVAS_W)
    rows = -(-len(thumbs) // SHEET_COLS)
    out = Image.new("RGB", (SHEET_COLS * tw, rows * th), (12, 12, 12))
    for i, im in enumerate(thumbs):
        out.paste(im.resize((tw, th), Image.LANCZOS),
                  ((i % SHEET_COLS) * tw, (i // SHEET_COLS) * th))
    dr = ImageDraw.Draw(out)
    for cidx in range(SHEET_COLS):           # 좌측 기준선 — 어긋나면 바로 보인다
        gx = cidx * tw + round(48 / ct.CANVAS_W * tw)
        dr.line([(gx, 0), (gx, out.height)], fill=(255, 60, 60), width=2)
    out.save(dest)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--calibrate", action="store_true")
    args = ap.parse_args()

    proj = DRAFT_ROOT / args.project
    d = json.loads((proj / "draft_info.json").read_text(encoding="utf-8"))
    video = proj / "assets/video/full-longform-base.mp4"
    if not video.exists():
        sys.exit(f"베이스 영상 없음: {video}")

    OUT.mkdir(parents=True, exist_ok=True)
    chaps = chapters(d)

    if args.calibrate:
        base = grab(video, chaps[0]["t"] + 22)
        for cand in (27, 38, 48, 58):
            img = base.copy()
            draw_chapter(img, chaps[0], cand)
            ImageDraw.Draw(img).text(
                (30, 1010), f"font px = {cand}",
                font=ImageFont.truetype(str(ct.FONT_SUB), 36),
                fill=(255, 80, 80), stroke_width=3, stroke_fill=(0, 0, 0))
            img.save(OUT / f"calibrate_{cand}px.png")
        print(f"✅ 후보 4장 → {OUT}")
        return

    for p in OUT.glob("*.png"):
        p.unlink()

    print(f"글자 크기 {ct.font_px(CHAP_SIZE)}px\n")
    print("시각    좌측끝  우측끝  화면밖  텍스트")
    paths, bad = [], 0
    for i, c in enumerate(chaps):
        img = grab(video, c["t"] + 4)        # 챕터 시작 4초 뒤 (전환 프레임 회피)
        l, r = draw_chapter(img, c)
        over = l < 0 or r > ct.CANVAS_W
        bad += over
        print(f"{int(c['t']//60):2d}:{int(c['t']%60):02d}  {l:6.0f} {r:7.0f}  "
              f"{'❌ 잘림' if over else '      '}  {c['text'].splitlines()[0][:32]}")
        p = OUT / f"{i:02d}_{int(c['t']//60):02d}m{int(c['t']%60):02d}s.png"
        img.save(p)
        paths.append(p)

    sheet(paths, OUT / "_전체대조표.png")
    print(f"\n{'✅ 잘림 없음' if not bad else f'❌ {bad}개 잘림'} — {len(paths)}장 + 대조표 → {OUT}")


if __name__ == "__main__":
    main()
