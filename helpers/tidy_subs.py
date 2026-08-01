"""자막 정리 — 겹침 제거 + 한 트랙으로 모으기.

캡컷에서 컷을 내면 뒤 자막의 **시작점은 당겨지지만 길이는 그대로**다.
그래서 앞 자막이 뒤 자막을 물고, 두 줄이 동시에 뜨거나 이미 지나간 말이
화면에 남아 "말과 자막이 안 맞는" 것처럼 보인다 (260726 실측 136건).

또 편집을 오래 하면 자막이 여러 트랙에 흩어지는데, 트랙이 다르면 캡컷은
둘 다 그려버린다. 그래서 한 트랙으로 모은다.

  1. 자막 전부를 한 트랙에 모아 시간순 정렬
  2. 앞 자막의 끝을 뒤 자막 시작 직전까지로 자른다
  3. 같은 말이 연달아 중복되면 하나만 남긴다

Usage:
    python3 helpers/tidy_subs.py <프로젝트명> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
SUB_SIZE = 7.0
GAP = 0.03           # 자막 사이 최소 틈 (붙어 있으면 깜빡임)
MIN_DUR = 0.30


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}

    subs, host = [], None
    for tr in d["tracks"]:
        keep = []
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if t and t.get("font_size") == SUB_SIZE:
                subs.append(s)
                host = host or tr
            else:
                keep.append(s)
        tr["segments"] = keep
    if not subs:
        sys.exit("자막을 찾지 못했습니다")

    subs.sort(key=lambda s: s["target_timerange"]["start"])
    text = lambda s: json.loads(tmap[s["material_id"]]["content"])["text"].strip()

    # 연달아 같은 말 → 하나만
    dedup, dropped = [], 0
    for s in subs:
        if dedup and text(s) == text(dedup[-1]):
            dropped += 1
            continue
        dedup.append(s)

    # 컷을 내면 여러 자막이 같은 지점으로 몰릴 수 있다. 그렇게 붙어버린 이웃은
    # 잘라도 겹침이 안 풀린다(최소 표시시간에 걸려서) — 그럴 땐 **합친다**.
    merged = 0
    i = 0
    while i < len(dedup) - 1:
        a, b = dedup[i], dedup[i + 1]
        ra, rb = a["target_timerange"], b["target_timerange"]
        room = rb["start"] - ra["start"]
        if room < int((MIN_DUR + GAP) * 1e6):
            ta, tb = text(a), text(b)
            joined = ta if tb in ta else f"{ta} {tb}".strip()
            mat = tmap[a["material_id"]]
            c = json.loads(mat["content"])
            c["text"] = joined
            c["styles"][0]["range"] = [0, len(joined)]
            mat["content"] = json.dumps(c, ensure_ascii=False)
            mat["base_content"] = mat["content"]
            ra["duration"] = max(rb["start"] + rb["duration"] - ra["start"],
                                 int(MIN_DUR * 1e6))
            dedup.pop(i + 1)
            merged += 1
            continue
        i += 1

    # 앞 자막 끝을 뒤 자막 시작 직전까지로
    trimmed = 0
    for a, b in zip(dedup, dedup[1:]):
        ra, rb = a["target_timerange"], b["target_timerange"]
        end = ra["start"] + ra["duration"]
        limit = rb["start"] - int(GAP * 1e6)
        if end > limit:
            ra["duration"] = max(limit - ra["start"], int(MIN_DUR * 1e6))
            trimmed += 1

    left = sum(1 for a, b in zip(dedup, dedup[1:])
               if a["target_timerange"]["start"] + a["target_timerange"]["duration"]
               > b["target_timerange"]["start"] + 1000)

    print(f"자막 {len(subs)}개 (트랙 여러 개에 흩어져 있던 것) → 한 트랙으로")
    print(f"  중복 제거 {dropped}개 · 붙어버린 이웃 합침 {merged}개")
    print(f"  겹침 정리 {trimmed}건 → 남은 겹침 {left}건")
    dur = [s["target_timerange"]["duration"] / 1e6 for s in dedup]
    print(f"  표시 시간 평균 {sum(dur)/len(dur):.2f}초 (최소 {min(dur):.2f})")

    if args.dry_run:
        return

    d["tracks"] = [tr for tr in d["tracks"] if tr.get("segments")]
    d["tracks"].append({"attribute": 0, "flag": 0, "id": nid(),
                        "is_default_name": True, "name": "",
                        "segments": dedup, "type": "text"})

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
