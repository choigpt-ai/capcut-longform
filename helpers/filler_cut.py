"""군말·맞장구 컷 — 저자가 손으로 걷어내던 것.

내 점프컷(무음 제거)만으로는 13.7컷/분에 그치는데 저자는 28.8컷/분이다.
차이는 **말이 있는데도 잘라낸 것** — 맞장구와 군말이다.

저자 최종본과 내 판의 어휘를 대조해 유독 많이 사라진 말을 뽑았다 (260731):
    그쵸 -11 · 아 -8 · 맞아요 -6 · 저도 -4 · 아니 -6   ← 듣는 쪽 맞장구
    그러니까 -8 · 이게 -8 · 지금 -21                   ← 군말
    기덕은 -7 · 재미나이를 -6                          ← 전사 오류 구간

대담물에서 상대방의 짧은 리액션을 들어내면 화자에 집중되고 속도가 붙는다.

⚠️ 내용이 있는 말은 건드리지 않는다. **자막 하나가 통째로 맞장구일 때만** 자른다.

Usage:
    python3 helpers/filler_cut.py <프로젝트명> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ripple import apply_cuts  # noqa: E402

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
SUB_SIZE = 7.0
MAX_LEN = 10            # 이보다 길면 내용이 있다고 본다
MAX_DUR = 2.0           # 이보다 길면 자르지 않는다
PAD = 0.06              # 앞뒤로 조금 남겨 말이 뭉개지지 않게

# 통째로 이것뿐이면 잘라낸다 (저자 어휘 대조에서 뽑음)
FILLER = {
    "그쵸", "그죠", "맞아요", "맞습니다", "맞아", "네", "예", "아", "어", "음",
    "저도", "그니까", "그러니까", "아니", "아니요", "응", "오", "와", "허",
    "그렇죠", "그러네요", "그렇구나", "그쵸그쵸", "네네", "아아", "어어",
    "하하", "허허", "웃음", "아하", "오오", "음음", "그램", "그래요",
}
# 이런 게 섞여 있으면 내용이 있는 말이다 — 자르지 않는다
KEEP = re.compile(r"[0-9A-Za-z]|[가-힣]{4,}")


def mmss(t: float) -> str:
    return f"{int(t//60)}:{int(t%60):02d}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-ratio", type=float, default=0.12,
                    help="전체 길이에서 잘라낼 수 있는 최대 비율 (안전장치)")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    total = d["duration"] / 1e6

    subs = sorted((s["target_timerange"]["start"] / 1e6,
                   (s["target_timerange"]["start"] + s["target_timerange"]["duration"]) / 1e6,
                   json.loads(tmap[s["material_id"]]["content"])["text"])
                  for tr in d["tracks"] for s in tr.get("segments", [])
                  if tmap.get(s.get("material_id"), {}).get("font_size") == SUB_SIZE)

    holes, rows = [], []
    for st, en, text in subs:
        clean = re.sub(r"[^가-힣0-9A-Za-z ]", "", text).strip()
        if not clean or len(clean) > MAX_LEN or en - st > MAX_DUR:
            continue
        toks = clean.split()
        if not toks or not all(t in FILLER for t in toks):
            continue
        if KEEP.search(clean) and len(clean) > 3:
            continue
        holes.append((st + PAD, en - PAD))
        rows.append((st, en - st, text))

    cut = sum(b - a for a, b in holes)
    print(f"영상 {total/60:.1f}분 · 자막 {len(subs)}개")
    print(f"맞장구·군말 자막 {len(rows)}개 · 잘라낼 시간 {cut:.0f}초 "
          f"({cut/total*100:.1f}%)")
    if cut > total * args.max_ratio:
        print(f"⚠️ 상한({args.max_ratio*100:.0f}%) 초과 — 안전장치로 중단합니다")
        return
    print(f"길이 {total/60:.1f}분 → {(total-cut)/60:.1f}분\n")
    for st, du, t in rows[:16]:
        print(f"   {mmss(st)} {du:4.2f}초  '{t}'")
    if len(rows) > 16:
        print(f"   … 외 {len(rows)-16}개")

    if args.dry_run or not holes:
        if args.dry_run:
            print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    moved = apply_cuts(d, holes)
    print(f"\n따라 옮긴 것: {dict(moved)}")
    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
