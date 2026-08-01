"""줌 배치 — "여기서 왜 당기는지" 말할 수 있는 자리에만.

⚠️ ep1(승인본)엔 줌이 0개다. 전례가 없는 요소라 절제해서 쓴다. 예전에 넣었던
219개는 근거 없이 뿌린 것이고 진폭도 24%까지 갔다 — 전부 걷어내고 다시 깐다.

베이스가 정확히 1920x1080이므로 확대는 곧 화질 손실이다. 그래서 8%까지만.

두 가지 자리에만 쓴다 (`config/rhythm_channel.yaml`의 zoom)
    · 챕터 시작 — 살짝 당긴 채 시작해 서서히 풀린다 (새 장이 열리는 느낌)
    · 강조 문장 — "제일 중요한 건" 같은 말이 나올 때 당겼다 놓는다

⚠️ 점프컷 뒤라 조각이 잘게 쪼개져 있다(462개). 줌 하나가 여러 조각에 걸치므로
   **조각마다** 경계값을 보간해 넣어야 한다. 안 그러면 컷이 바뀌는 순간
   배율이 1.0으로 튀어 화면이 덜컥거린다.

Usage:
    python3 helpers/place_zoom.py <프로젝트명> [--dry-run]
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
from pathlib import Path

import yaml

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
RHYTHM = Path(__file__).resolve().parents[1] / "config/rhythm_channel.yaml"
BASE_HINT = "full-longform-base"
NUM = r"\d+\s*(명|억|만|천|개|퍼센트|%|배|시간|분|일|주|개월|년|원)"


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def curve_at(points: list[tuple[float, float]], t: float) -> float:
    """(시각, 배율) 꺾은선에서 t의 배율. 바깥이면 양 끝값."""
    if t <= points[0][0]:
        return points[0][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= t <= t1:
            return v0 if t1 == t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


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
    z = yaml.safe_load(RHYTHM.read_text(encoding="utf-8"))["zoom"]

    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    total = d["duration"] / 1e6

    def texts(size):
        out = []
        for tr in d["tracks"]:
            for s in tr.get("segments", []):
                t = tmap.get(s.get("material_id"))
                if t and t.get("font_size") == size:
                    r = s["target_timerange"]
                    out.append((r["start"] / 1e6, (r["start"] + r["duration"]) / 1e6,
                                json.loads(t["content"])["text"]))
        return sorted(out)

    subs, chaps = texts(7.0), texts(5.0)
    overlays = [(s["target_timerange"]["start"] / 1e6,
                 (s["target_timerange"]["start"] + s["target_timerange"]["duration"]) / 1e6)
                for tr in d["tracks"] for s in tr.get("segments", [])
                if s.get("material_id") in vm
                and str(vm[s["material_id"]].get("path", "")).split("/")[-1].startswith("ig")]

    def blocked(t0, t1):
        return z["block_on_overlay"] and any(a < t1 and t0 < b for a, b in overlays)

    # ── 후보 모으기 ───────────────────────────────────
    cands = []
    for st, _, text in chaps[1:]:
        cands.append({"t0": st, "t1": st + z["chapter_release_sec"], "kind": "챕터 시작",
                      "why": text.splitlines()[0][:24], "score": 10,
                      "pts": [(st, z["amp_chapter"]), (st + z["chapter_release_sec"], 1.0)]})
    for st, en, text in subs:
        hit = next((p for p in z["emphasis"] if p in text), None)
        kind, score = "강조", 12
        if not hit:
            hit = next((p for p in z.get("board", []) if p in text), None)
            if hit:
                kind, score = "칠판", 9
        if not hit and re.search(NUM, text):
            hit, kind, score = "수치", "수치", 8
        if not hit:
            continue
        r = z["ramp_sec"]
        end = min(en + r, st + z["hold_max_sec"] + 2 * r)
        cands.append({"t0": st - r, "t1": end, "kind": kind, "why": f"{hit} ←{text[:18]}",
                      "score": score,
                      "pts": [(st - r, 1.0), (st, z["amp_in"]),
                              (end - r, z["amp_in"]), (end, 1.0)]})

    # ── 밀도·간격·인포그래픽 제약 ──────────────────────
    kept = []
    for c in sorted(cands, key=lambda c: -c["score"]):
        if len(kept) >= round(z["per_min_max"] * total / 60):
            break
        if blocked(c["t0"], c["t1"]):
            continue
        if all(abs(c["t0"] - k["t0"]) >= z["min_gap_sec"] for k in kept):
            kept.append(c)
    kept.sort(key=lambda c: c["t0"])

    print(f"영상 {total/60:.1f}분 · 후보 {len(cands)}개 → 채택 {len(kept)}개 "
          f"({len(kept)/(total/60):.1f}회/분, 상한 {z['per_min_max']})")
    from collections import Counter
    print(f"  종류: {dict(Counter(c['kind'] for c in kept))}  진폭 {z['amp_in']}")
    for c in kept[:12]:
        print(f"  {int(c['t0']//60):2d}:{int(c['t0']%60):02d}  {c['kind']:6s} {c['why']}")
    if len(kept) > 12:
        print(f"  … 외 {len(kept)-12}개")

    if args.dry_run:
        print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    # ── 기존 줌 제거 ──────────────────────────────────
    old = 0
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            ck = s.get("common_keyframes") or []
            new = [c for c in ck if "SCALE" not in str(c.get("property_type", "")).upper()]
            old += len(ck) - len(new)
            s["common_keyframes"] = new
    print(f"\n기존 줌 {old}개 제거 (근거 없이 뿌려져 있던 것)")

    # ── 조각마다 경계값을 보간해 넣는다 ────────────────
    track = next(tr for tr in d["tracks"] if tr.get("type") == "video" and any(
        BASE_HINT in str(vm.get(s["material_id"], {}).get("path", ""))
        for s in tr.get("segments", [])))
    written = 0
    for s in track["segments"]:
        r = s["target_timerange"]
        a, b = r["start"] / 1e6, (r["start"] + r["duration"]) / 1e6
        if b - a < 0.1:
            continue
        marks: set[float] = set()
        for c in kept:
            if c["t1"] <= a or c["t0"] >= b:
                continue
            marks |= {t for t, _ in c["pts"] if a < t < b} | {a, b}
        if not marks:
            continue
        pts = sorted(marks)
        kfs = []
        for t in pts:
            v = 1.0
            for c in kept:
                if c["t0"] <= t <= c["t1"]:
                    v = max(v, curve_at(c["pts"], t))
            kfs.append({"id": nid(), "curveType": "FreeCurveInOut", "graphID": "",
                        "left_control": {"x": -84000.0, "y": 0.0},
                        "right_control": {"x": 84000.0, "y": 0.0},
                        "time_offset": int((t - a) * 1e6), "values": [round(v, 4)]})
        s.setdefault("common_keyframes", []).append(
            {"id": nid(), "keyframe_list": kfs, "material_id": "",
             "property_type": "UNIFORM_SCALE"})
        written += 1
    print(f"줌 {len(kept)}회 → 조각 {written}개에 배율 기록 (컷 경계에서 안 튀도록 보간)")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
