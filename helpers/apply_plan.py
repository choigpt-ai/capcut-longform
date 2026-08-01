"""편집안 적용 — `plan_edit.py`가 낸 판단을 프로젝트에 넣는다.

    1. 자막 손질   — 텍스트만 갈아끼운다 (시각·스타일은 그대로)
    2. 곁가지 컷   — 구간을 들어내고 뒤를 당긴다 (ripple)
    3. 이미지      — 라이브러리에 있으면 배치, 없으면 '만들 목록'으로 뺀다

이미지 조달은 3단 폭포다.
    ① 라이브러리(697장)에서 찾기      → 바로 배치
    ② 개념·수치면 인포그래픽 렌더      → infographic/build.py
    ③ 실물·비유면 AI 생성             → output/<프로젝트>_생성목록.json 으로 빼고
                                        세션에서 이미지 생성 도구로 채운다

⚠️ 곁가지 컷은 타임라인을 바꾼다. 자막 손질을 **먼저** 하고 컷을 낸다.

Usage:
    python3 helpers/apply_plan.py <프로젝트명> [--no-cut] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ripple import apply_cuts  # noqa: E402

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
LIBS = [Path.home() / "Downloads/펌 or Ai이미지", Path("/Volumes/파워SSD/02.Choigpt_ai")]
EXTS = (".png", ".jpg", ".jpeg", ".webp", ".avif")
SUB_SIZE = 7.0
IMG_DUR = 4.0               # 이미지 기본 노출 시간
CUT_PAD = 0.08
MAX_CUT_RATIO = 0.25        # 곁가지 컷 상한 (안전장치)

# 인포그래픽 카드가 이미 쓰는 자리 — 저자 실측
IMG_SCALE, IMG_X = 0.48, -0.51


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def library() -> list[tuple[str, Path]]:
    out = []
    for root in LIBS:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if p.suffix.lower() in EXTS:
                out.append((nfc(p.stem).lower(), p))
    return out


# '스타벅스 로고'에서 실제 단서는 '스타벅스'다. 이런 꼬리말에 걸리면
# 엉뚱한 파일이 온다 (260801: '스타벅스 로고' → '라인로고.png').
GENERIC = {"로고", "사진", "이미지", "아이콘", "개념도", "화면", "그림",
           "logo", "image", "photo", "icon", "스크린샷"}


def find_image(query: str, lib) -> Path | None:
    """검색어의 **핵심어**가 파일명에 든 것만. 없으면 없다고 답한다."""
    words = [w for w in nfc(query).lower().split() if len(w) >= 2]
    core = [w for w in words if w not in GENERIC] or words
    if not core:
        return None
    key = max(core, key=len)                 # 가장 긴 말이 가장 구체적이다
    if len(key) < 2:
        return None
    hits = [(len(stem), p) for stem, p in lib if key in stem]
    if not hits and len(key) > 3:            # 조사가 붙었을 수 있다
        hits = [(len(stem), p) for stem, p in lib if key[:-1] in stem]
    return min(hits)[1] if hits else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--no-cut", action="store_true", help="곁가지 컷은 건너뛴다")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    plan_f = OUT / f"{args.project}_편집안.json"
    if not plan_f.exists():
        sys.exit(f"편집안이 없습니다 — 먼저 plan_edit.py 를 실행하세요\n  {plan_f}")
    plan = json.loads(plan_f.read_text(encoding="utf-8"))

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    total = d["duration"] / 1e6

    subs = sorted(((s["target_timerange"]["start"] / 1e6, s)
                   for tr in d["tracks"] for s in tr.get("segments", [])
                   if tmap.get(s.get("material_id"), {}).get("font_size") == SUB_SIZE),
                  key=lambda r: r[0])

    def at(t: float):
        """시각으로 자막을 찾는다 — 번호가 밀려도 시각은 안 밀린다."""
        best = min(subs, key=lambda r: abs(r[0] - t)) if subs else None
        return best if best and abs(best[0] - t) < 0.6 else None

    # ── 1) 자막 손질 ──────────────────────────────────
    edited = 0
    for e in plan.get("subtitle_edits", []):
        hit = at(e.get("t") or -1)
        if not hit:
            continue
        _, seg = hit
        mat = tmap[seg["material_id"]]
        cur = json.loads(mat["content"])
        if e.get("was") and cur["text"].strip() != e["was"].strip():
            continue                       # 그 사이 바뀐 자막은 건드리지 않는다
        text = e["text"][:29]
        cur["text"] = text
        cur["styles"][0]["range"] = [0, len(text)]
        mat["content"] = json.dumps(cur, ensure_ascii=False)
        mat["base_content"] = mat["content"]
        mat["recognize_text"] = text
        edited += 1
    print(f"1) 자막 손질 {edited}/{len(plan.get('subtitle_edits', []))}개 적용")

    # ── 2) 이미지 ────────────────────────────────────
    lib = library()
    placed, need = [], []
    proto = next((s for tr in d["tracks"] for s in tr.get("segments", [])
                  if s.get("material_id") in vm
                  and vm[s["material_id"]].get("type") == "photo"), None)
    # 이미 만들어 둔 것이 있으면 그걸 먼저 쓴다 (gen_images.py 결과)
    made_f = OUT / f"{args.project}_생성완료.json"
    made = {}
    if made_f.exists():
        for m in json.loads(made_f.read_text(encoding="utf-8")):
            if Path(m["path"]).exists():
                made[round(m["t"], 1)] = Path(m["path"])
    for c in plan.get("image_cues", []):
        t = c.get("t")
        if t is None:
            continue
        p = made.get(round(t, 1))
        if p is None and c.get("kind") != "infographic":
            p = find_image(c.get("query", ""), lib)
        (placed if p else need).append((t, c, p))
    print(f"2) 이미지 {len(plan.get('image_cues', []))}건 — "
          f"라이브러리에서 찾음 {len(placed)} · 만들어야 함 {len(need)}")

    if proto is not None and placed:
        segs = []
        for t, c, p in placed:
            mat = json.loads(json.dumps(vm[proto["material_id"]]))
            mat.update(id=nid(), path=str(p), material_name=p.name,
                       duration=int(IMG_DUR * 1e6))
            d["materials"]["videos"].append(mat)
            seg = json.loads(json.dumps(proto))
            seg.update(id=nid(), material_id=mat["id"], render_index=14501,
                       target_timerange={"start": int(t * 1e6),
                                         "duration": int(IMG_DUR * 1e6)},
                       source_timerange={"start": 0, "duration": int(IMG_DUR * 1e6)})
            seg["clip"]["scale"] = {"x": IMG_SCALE, "y": IMG_SCALE}
            seg["clip"]["transform"] = {"x": IMG_X, "y": 0.0}
            segs.append(seg)
        if not args.dry_run:
            d["tracks"].append({"attribute": 0, "flag": 0, "id": nid(),
                                "is_default_name": False, "name": "auto-image",
                                "segments": sorted(segs, key=lambda s: s["target_timerange"]["start"]),
                                "type": "video"})
        for t, c, p in placed[:8]:
            print(f"   {int(t//60):2d}:{int(t%60):02d} {p.name[:34]:34s} ←'{c.get('query','')}'")

    if need:
        OUT.mkdir(exist_ok=True)
        gen = OUT / f"{args.project}_생성목록.json"
        gen.write_text(json.dumps(
            [{"t": t, "kind": c.get("kind"), "query": c.get("query"),
              "prompt": c.get("prompt"), "card": c.get("card"),
              "said": c.get("said")} for t, c, _ in need],
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"   → 만들 목록 {gen.name} ({len(need)}건)")

    # ── 3) 곁가지 컷 ─────────────────────────────────
    holes = []
    for c in plan.get("tangent_cuts", []):
        a, b = c.get("t0"), c.get("t1")
        if a is None or b is None or b - a < 0.3:   # 길이 없는 구간은 무시
            continue
        holes.append((a - CUT_PAD, b + CUT_PAD))
    cut = sum(b - a for a, b in holes)
    print(f"3) 곁가지 컷 {len(holes)}구간 · {cut:.0f}초 ({cut/total*100:.1f}%)")
    if args.no_cut or not holes:
        holes = []
    elif cut > total * MAX_CUT_RATIO:
        print(f"   ⚠️ 상한 {MAX_CUT_RATIO*100:.0f}% 초과 — 안전장치로 컷 생략")
        holes = []
    else:
        for a, b in holes[:6]:
            print(f"   {int(a//60):2d}:{int(a%60):02d}~{int(b//60):2d}:{int(b%60):02d}")

    if args.dry_run:
        print("\n(적용하지 않았습니다 — --dry-run 을 빼고 실행)")
        return

    if holes:
        moved = apply_cuts(d, holes)
        print(f"   따라 옮김: {dict(moved)} · 길이 {total/60:.1f} → {d['duration']/6e7:.1f}분")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


def nid() -> str:
    import random
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


if __name__ == "__main__":
    main()
