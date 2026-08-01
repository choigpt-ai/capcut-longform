"""인포그래픽 배치 — 저자가 캡컷에서 직접 맞춘 클립 하나를 기준으로 전부 통일.

카드를 내가 구워서 넣는 방식은 260727에 계속 실패했다. 캡컷이 소재 파일이
바뀔 때마다 배율을 자동 보정해 클립마다 값이 제각각(100%/51%/215%)이 됐다.

그래서 방식을 바꾼다 — **원본 pilot PNG를 그대로 쓰고, 크기·위치는 캡컷의
배율·위치 값으로 준다.** 저자가 한 장만 원하는 대로 맞춰두면 그 값을 읽어
나머지에 퍼뜨린다 (소제목 때와 같은 방식: 눈은 사람이, 반복은 코드가).

기준값 예 (260727 저자 실측)
    파일 3840x2160 · 소재 선언 3840x2160 · scale 0.4586 · transform x -0.5342

배치 시각은 시각이 아니라 **말**로 찾는다 — manifest의 타임코드는 컷 전
원본 기준이라 그대로 쓰면 어긋난다. `source_quote`를 현재 자막에서 찾는다.

Usage:
    python3 helpers/apply_infographics.py <프로젝트명> [--ref p1-gemini] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
PILOT = Path(__file__).resolve().parents[1] / "infographic/pilot"
RENDER_INDEX = 14501        # 자막(15000)·소제목(15600)보다 아래, 본편보다 위
MAX_WINDOW, MIN_SCORE = 14, 0.30
IG_MARK = re.compile(r"^ig\d*-")


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def norm(s: str) -> str:
    return re.sub(r"[^가-힣0-9a-zA-Z]", "", s)


def fragments(quote: str) -> list[str]:
    parts = re.split(r"[…\.\n]|\(\+|\)", quote)
    return sorted((norm(p) for p in parts if len(norm(p)) >= 8), key=len, reverse=True)


def find_anchor(frag: str, subs: list[tuple[float, str]]) -> tuple[float, float]:
    best, at = 0.0, subs[0][0]
    for i in range(len(subs)):
        acc = ""
        for k in range(MAX_WINDOW):
            if i + k >= len(subs):
                break
            acc += norm(subs[i + k][1])
            if len(acc) < len(frag) * 0.6:
                continue
            r = SequenceMatcher(None, frag, acc).ratio()
            if r > best:
                best, at = r, subs[i][0]
            if len(acc) > len(frag) * 1.6:
                break
    return at, best


def card_names(d: dict, vm: dict) -> set[str]:
    """지금 프로젝트에 들어가 있는 인포그래픽 파일명(내가 구운 것 + 원본)."""
    pilot = {p.name for p in PILOT.glob("*.png")}
    out = set()
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            m = vm.get(s.get("material_id"))
            if not m:
                continue
            nm = str(m.get("path", "")).split("/")[-1]
            if IG_MARK.match(nm) or nm in pilot:
                out.add(nm)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--ref", default=None,
                    help="기준 클립 파일명 일부. 생략하면 pilot 원본을 쓰는 클립 아무거나")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    pdir = DRAFT_ROOT / args.project
    info = pdir / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    man = json.loads((PILOT / "manifest.json").read_text(encoding="utf-8"))
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    pilot_names = {p.name for p in PILOT.glob("*.png")}

    # ── 기준 클립에서 크기·위치를 읽는다 ────────────────
    ref = None
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            m = vm.get(s.get("material_id"))
            if not m:
                continue
            nm = str(m.get("path", "")).split("/")[-1]
            if nm in pilot_names and (not args.ref or args.ref in nm):
                ref = (s, m, nm)
    if ref is None:
        sys.exit("기준 클립을 찾지 못했습니다 — 캡컷에서 pilot 카드 한 장을 "
                 "원하는 크기·위치로 놓아두고 다시 실행하세요")
    r_seg, r_mat, r_name = ref
    scale = r_seg["clip"]["scale"]["x"]
    tx, ty = r_seg["clip"]["transform"]["x"], r_seg["clip"]["transform"]["y"]
    print(f"기준: {r_name}  확대 {scale*100:.1f}%  위치 ({tx:+.4f}, {ty:+.4f})  "
          f"소재 선언 ({r_mat.get('width')},{r_mat.get('height')})\n")

    # ── 배치 시각을 '말'로 찾는다 ──────────────────────
    subs = sorted((s["target_timerange"]["start"] / 1e6,
                   json.loads(tmap[s["material_id"]]["content"])["text"])
                  for tr in d["tracks"] for s in tr.get("segments", [])
                  if tmap.get(s.get("material_id"), {}).get("font_size") == 7.0)
    plan = []
    print("카드                        원본TC  →  찾은 자리  일치도")
    for c in man["cards"]:
        cand = [find_anchor(f, subs) for f in fragments(c["source_quote"])[:3]]
        at, sc = max(cand, key=lambda x: x[1]) if cand else (0.0, 0.0)
        plan.append({**c, "at": at, "score": sc})
        print(f"{'  ' if sc >= MIN_SCORE else '⚠️'}{c['file'][:26]:26s} {c['timecode']:>6s}"
              f"  →  {int(at//60):2d}:{int(at%60):02d}    {sc:.2f}")

    if args.dry_run:
        print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    # ── 기존 인포그래픽 전부 제거 (내가 구운 것 + 기준 클립 포함) ──
    drop = card_names(d, vm)
    removed = 0
    for tr in d["tracks"]:
        keep = []
        for s in tr.get("segments", []):
            m = vm.get(s.get("material_id"))
            if m and str(m.get("path", "")).split("/")[-1] in drop:
                removed += 1
                continue
            keep.append(s)
        tr["segments"] = keep
    d["tracks"] = [tr for tr in d["tracks"] if tr.get("segments")]
    for p in (pdir / "assets/video").glob("ig*-*.png"):   # 내가 구웠던 파일 정리
        p.unlink()
    print(f"\n기존 인포그래픽 {removed}개 제거 (구운 파일도 삭제)")

    # ── 원본 pilot PNG를 기준 크기·위치로 배치 ──────────
    segs = []
    for p in plan:
        src = PILOT / p["file"]
        mat = json.loads(json.dumps(r_mat))
        mat.update(id=nid(), path=str(src), material_name=src.name,
                   duration=int(p["durationSec"] * 1e6))
        d["materials"]["videos"].append(mat)
        seg = json.loads(json.dumps(r_seg))
        seg.update(id=nid(), material_id=mat["id"], render_index=RENDER_INDEX,
                   target_timerange={"start": int(p["at"] * 1e6),
                                     "duration": int(p["durationSec"] * 1e6)},
                   source_timerange={"start": 0,
                                     "duration": int(p["durationSec"] * 1e6)})
        seg["clip"]["scale"] = {"x": scale, "y": scale}
        seg["clip"]["transform"] = {"x": tx, "y": ty}
        segs.append(seg)

    segs.sort(key=lambda s: s["target_timerange"]["start"])
    d["tracks"].append({"attribute": 0, "flag": 0, "id": nid(),
                        "is_default_name": True, "name": "",
                        "segments": segs, "type": "video"})
    print(f"인포그래픽 {len(segs)}장 배치 — 전부 같은 크기·위치 (기준 클립과 동일)")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
