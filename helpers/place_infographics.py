"""인포그래픽 배치 — 시각이 아니라 **말**을 기준으로 붙인다.

manifest의 타임코드는 컷 전 원본 기준이라 그대로 쓰면 어긋난다. 대신 각
카드가 들고 있는 `source_quote`를 현재 자막에서 찾아 그 자리에 붙인다.
컷을 아무리 내도 말은 그대로이므로, 이 방식은 편집이 바뀌어도 다시 돌리면
제자리를 찾는다.

낡은 인포그래픽(info_card·channel-*)은 걷어낸다 — 교체가 목적이다.

Usage:
    python3 helpers/place_infographics.py <프로젝트명> [--dry-run]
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
RENDER_INDEX = 14500        # 자막(15000)·로고보다 아래, 본편보다 위
MAX_WINDOW = 14             # 인용문 하나가 걸칠 수 있는 자막 수
MIN_SCORE = 0.30            # 이보다 낮으면 사람이 봐야 한다
OLD = ("info_card", "channel-")


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def norm(s: str) -> str:
    return re.sub(r"[^가-힣0-9a-zA-Z]", "", s)


def fragments(quote: str) -> list[str]:
    """인용문을 조각으로 나눈다 — '…'로 이어붙인 문장은 따로 찾아야 맞는다."""
    parts = re.split(r"[…\.\n]|\(\+|\)", quote)
    return sorted((norm(p) for p in parts if len(norm(p)) >= 8), key=len, reverse=True)


def find_anchor(frag: str, subs: list[tuple[float, str]]) -> tuple[float, float]:
    """(시작 시각, 일치도). 자막을 이어붙인 창을 훑어 가장 닮은 자리를 찾는다."""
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    pdir = DRAFT_ROOT / args.project
    info = pdir / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    man = json.loads((PILOT / "manifest.json").read_text(encoding="utf-8"))

    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    subs = sorted((s["target_timerange"]["start"] / 1e6,
                   json.loads(tmap[s["material_id"]]["content"])["text"])
                  for tr in d["tracks"] for s in tr.get("segments", [])
                  if tmap.get(s.get("material_id"), {}).get("font_size") == 7.0)
    if not subs:
        sys.exit("자막이 없습니다 — 인용문을 찾을 수 없습니다")

    print(f"자막 {len(subs)}개에서 인용문 {len(man['cards'])}개 찾는 중…\n")
    print("카드                        원본TC  →  찾은 자리  일치도  근거")
    plan = []
    for c in man["cards"]:
        cand = [find_anchor(f, subs) for f in fragments(c["source_quote"])[:3]]
        at, score = max(cand, key=lambda x: x[1]) if cand else (0.0, 0.0)
        plan.append({**c, "at": at, "score": score})
        flag = "  " if score >= MIN_SCORE else "⚠️"
        print(f"{flag}{c['file'][:26]:26s} {c['timecode']:>6s}  →  "
              f"{int(at//60):2d}:{int(at%60):02d}    {score:.2f}  "
              f"{c['source_quote'][:26]}")

    weak = [p for p in plan if p["score"] < MIN_SCORE]
    if weak:
        print(f"\n⚠️ 일치도 낮음 {len(weak)}개 — 자리를 눈으로 확인하세요")

    if args.dry_run:
        print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    # ── 낡은 인포그래픽 제거 ──────────────────────────
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    removed = 0
    for tr in d["tracks"]:
        keep = []
        for s in tr.get("segments", []):
            m = vm.get(s.get("material_id"), {})
            name = str(m.get("path", "")).split("/")[-1]
            if m.get("type") == "photo" and any(o in name for o in OLD):
                removed += 1
                continue
            keep.append(s)
        tr["segments"] = keep
    print(f"\n낡은 인포그래픽 {removed}개 제거")

    # ── 새 카드 복사 + 배치 ───────────────────────────
    assets = pdir / "assets/video"
    proto = next(v for v in d["materials"]["videos"] if v.get("type") == "photo")
    proto_seg = None
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            if s.get("render_index") == RENDER_INDEX:
                proto_seg = s
    if proto_seg is None:
        proto_seg = {"id": "", "material_id": "", "visible": True,
                     "target_timerange": {}, "source_timerange": None,
                     "render_index": RENDER_INDEX, "extra_material_refs": [],
                     "enable_adjust": False,
                     "clip": {"scale": {"x": 1.0, "y": 1.0}, "rotation": 0.0,
                              "transform": {"x": 0.0, "y": 0.0},
                              "flip": {"vertical": False, "horizontal": False},
                              "alpha": 1.0}}
    ph = str(proto["path"]).split("_##/")[0] + "_##"      # ##_draftpath_placeholder_…_##

    segs = []
    for p in plan:
        src = PILOT / p["file"]
        dst = assets / f"ig-{p['file']}"
        shutil.copy2(src, dst)
        mat = json.loads(json.dumps(proto))
        mat.update(id=nid(), path=f"{ph}/assets/video/{dst.name}",
                   material_name=dst.name, width=1920, height=1080,
                   duration=int(p["durationSec"] * 1e6))
        d["materials"]["videos"].append(mat)
        seg = json.loads(json.dumps(proto_seg))
        seg.update(id=nid(), material_id=mat["id"], render_index=RENDER_INDEX,
                   target_timerange={"start": int(p["at"] * 1e6),
                                     "duration": int(p["durationSec"] * 1e6)},
                   source_timerange={"start": 0,
                                     "duration": int(p["durationSec"] * 1e6)})
        seg["clip"]["scale"] = {"x": 1.0, "y": 1.0}
        seg["clip"]["transform"] = {"x": 0.0, "y": 0.0}
        segs.append(seg)

    segs.sort(key=lambda s: s["target_timerange"]["start"])
    d["tracks"].append({"attribute": 0, "flag": 0, "id": nid(),
                        "is_default_name": True, "name": "",
                        "segments": segs, "type": "video"})
    print(f"인포그래픽 {len(segs)}장 배치 (전용 트랙, render {RENDER_INDEX})")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
