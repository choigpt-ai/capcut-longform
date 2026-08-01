"""인포그래픽을 화면 한쪽에 카드로 앉힌다 — 인물을 가리지 않게.

전체화면으로 덮으면 말하는 사람이 사라져서 설명이 끊긴다. 저자가 원하는 건
"설명을 뒷받침하는 이미지" — 인물 반대편에 적당한 크기로 놓여, 말과 그림을
동시에 보게 하는 것.

인물이 어디 서 있는지는 순간마다 다르므로 프레임에서 직접 찾는다.
    · 움직임 — 방은 가만히 있고 사람만 움직인다 (프레임 차이)
    · 어두움 — 밝은 벽 앞의 인물은 어둡다 (열별 밝기)
두 신호를 합쳐 무게중심을 구하고, **반대쪽**에 카드를 놓는다.

카드는 1920x1080 투명 캔버스에 미리 앉혀서 굽는다. 캡컷에서는 그냥 전체화면
오버레이로 얹으면 되므로 transform 계산이 끼어들 여지가 없다
(260726: 캡컷 좌표 계산을 잘못해 소제목 16/19개가 잘렸던 전례).

Usage:
    python3 helpers/layout_infographics.py <프로젝트명> [--side auto|left|right]
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from timeline_audio import cut_segments  # noqa: E402

PILOT = Path(__file__).resolve().parents[1] / "infographic/pilot"

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
CANVAS = (1920, 1080)       # 좌표 기준 = 캔버스. 파일도 이 크기로 낸다.
                            # 정상 렌더되는 overlay-000-hook.png와 똑같은 규격
                            # (파일 1920x1080 · 선언 1920x1080 · scale 1.0 · transform 0)
MARGIN_X = 110              # 화면 가장자리에서 띄우는 여백
BAND = (150, 860)           # 소제목 아래 ~ 자막 위 — 이 사이에만 놓는다
MAX_W, MAX_H = 760, 610     # 카드 최대 크기 (저자 캡처 기준 + 가독성 여유)
TRIM_PAD = 26               # 카드 내용 주변에 남기는 검정 여백
PROBE = 5                   # 인물 위치를 볼 프레임 수


def frame_at(segs, t: float) -> Image.Image | None:
    for t0, s0, dur, path in segs:
        if t0 <= t < t0 + dur:
            r = subprocess.run(
                ["ffmpeg", "-nostdin", "-loglevel", "error",
                 "-ss", f"{s0 + (t - t0):.3f}", "-i", path, "-frames:v", "1",
                 "-vf", f"scale={CANVAS[0]}:{CANVAS[1]}",
                 "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True)
            if r.returncode == 0 and r.stdout:
                return Image.open(io.BytesIO(r.stdout)).convert("L")
    return None


def person_side(segs, t0: float, dur: float) -> tuple[str, float]:
    """('left'|'right', 확신도). 인물이 있는 쪽을 돌려준다."""
    ts = [t0 + dur * (i + 0.5) / PROBE for i in range(PROBE)]
    frames = [f for f in (frame_at(segs, t) for t in ts) if f is not None]
    if len(frames) < 2:
        return "right", 0.0

    w, h = frames[0].size
    cols = [0.0] * w
    # 움직임 — 사람만 움직인다
    for a, b in zip(frames, frames[1:]):
        pa, pb = a.load(), b.load()
        for x in range(0, w, 4):
            s = 0
            for y in range(0, h, 12):
                s += abs(pa[x, y] - pb[x, y])
            cols[x] += s
    # 어두움 — 밝은 벽 앞 인물은 어둡다
    mid = frames[len(frames) // 2].load()
    dark = [0.0] * w
    for x in range(0, w, 4):
        dark[x] = sum(255 - mid[x, y] for y in range(0, h, 12))

    def half(v, lo, hi):
        return sum(v[lo:hi])
    mv, dv = sum(cols) or 1, sum(dark) or 1
    left = half(cols, 0, w // 2) / mv + half(dark, 0, w // 2) / dv
    right = half(cols, w // 2, w) / mv + half(dark, w // 2, w) / dv
    side = "left" if left > right else "right"          # 인물이 있는 쪽
    return side, abs(left - right) / (left + right)


def bake(card: Path, put_left: bool, shrink: float = 1.0) -> Image.Image:
    """카드를 내용만 잘라 적당한 크기로 줄이고, 투명 캔버스 한쪽에 앉힌다."""
    im = Image.open(card).convert("RGB")
    bbox = im.point(lambda v: 255 if v > 18 else 0).convert("L").getbbox()
    if bbox:
        x0, y0, x1, y1 = bbox
        im = im.crop((max(x0 - TRIM_PAD * 2, 0), max(y0 - TRIM_PAD * 2, 0),
                      min(x1 + TRIM_PAD * 2, im.width),
                      min(y1 + TRIM_PAD * 2, im.height)))
    k = min(MAX_W * shrink / im.width, MAX_H * shrink / im.height)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)

    out = Image.new("RGBA", CANVAS, (0, 0, 0, 0))
    x = MARGIN_X if put_left else CANVAS[0] - MARGIN_X - im.width
    y = (BAND[0] + BAND[1]) // 2 - im.height // 2
    out.paste(im.convert("RGBA"), (x, y))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--side", default="auto", choices=("auto", "left", "right"),
                    help="카드를 놓을 쪽. auto면 인물 반대편을 찾는다")
    args = ap.parse_args()

    if subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    pdir = DRAFT_ROOT / args.project
    info = pdir / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    segs = cut_segments(d, pdir)
    vm = {v["id"]: v for v in d["materials"]["videos"]}

    cards = []
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            m = vm.get(s.get("material_id"))
            if m and str(m.get("path", "")).split("/")[-1].startswith(("ig-", "ig2-")):
                cards.append((s, m))
    if not cards:
        sys.exit("배치된 인포그래픽이 없습니다 — place_infographics.py 를 먼저 실행하세요")
    cards.sort(key=lambda c: c[0]["target_timerange"]["start"])

    # ⚠️ 같은 파일명에 덮어쓰면 캡컷이 "이전 크기를 유지"하려고 배율을 자동
    #    보정해버린다 (260727: 51% / 215%로 제각각 틀어졌다). 굽는 회차마다
    #    새 이름을 줘서 캡컷이 옛 상태를 물고 오지 못하게 한다.
    gen = 1 + max((int(m.group(1)) for _, mm in cards
                   for m in [re.match(r"ig(\d+)-", str(mm["path"]).split("/")[-1])] if m),
                  default=0)
    print(f"카드 {len(cards)}장 — 인물 반대편에 앉힙니다 (굽기 {gen}회차)\n")
    print("시각    인물   확신도  카드 위치  파일")
    assets = pdir / "assets/video"
    for s, m in cards:
        t0 = s["target_timerange"]["start"] / 1e6
        dur = s["target_timerange"]["duration"] / 1e6
        name = str(m["path"]).split("/")[-1]
        # 굽기는 언제나 원본 카드에서 — 이미 구운 것을 또 구우면 화질이 상한다
        src = PILOT / re.sub(r"^ig\d*-+", "", name)
        if args.side == "auto":
            who, conf = person_side(segs, t0, dur)
            put_left = (who == "right")
        else:
            who, conf, put_left = "-", 1.0, args.side == "left"
        # 양쪽 다 사람이 있으면(대담 장면) 빈 곳이 없다 — 카드를 줄여 덜 가린다
        shrink = 0.74 if (args.side == "auto" and conf < 0.12) else 1.0
        img = bake(src, put_left, shrink)
        dst = assets / f"ig{gen}-{src.name}"
        img.save(dst)
        m["path"] = str(m["path"]).replace(name, dst.name)
        m["material_name"] = dst.name
        m["width"], m["height"] = CANVAS
        # 캡컷이/손으로 바뀐 배율·위치를 원위치 — 카드 위치는 이미 그림에 구워져 있다
        s["clip"]["scale"] = {"x": 1.0, "y": 1.0}
        s["clip"]["transform"] = {"x": 0.0, "y": 0.0}
        s["clip"]["rotation"] = 0.0
        s["uniform_scale"] = {"on": True, "value": 1.0}
        print(f"{int(t0//60):2d}:{int(t0%60):02d}  {who:5s}  {conf:5.2f}   "
              f"{'왼쪽' if put_left else '오른쪽'}{'·축소' if shrink < 1 else '    '}  {dst.name}")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
