"""컷편집에 맞춰 자막·소제목·효과음·오버레이를 전부 다시 붙인다.

저자가 캡컷에서 베이스 영상을 직접 잘라내면(260726: 303컷, 39% 삭제)
그 위에 얹혀 있던 것들은 따라 움직이지 않는다. 자막은 원본 시각에 그대로
남아 말과 어긋나고, 소제목·효과음도 마찬가지가 된다.

해법 — 베이스 세그먼트가 곧 **컷 지도**다.
    각 세그먼트는 "원본 어디를(source) 타임라인 어디에(target) 놓았는지"를
    들고 있다. 이걸 모으면 원본시각 → 타임라인시각 함수가 된다.
    잘려나간 구간으로 떨어지는 요소는 버린다 — 그 말은 영상에 없다.

⚠️ 제자리 수정 — 실행 전 자동 백업.

Usage:
    python3 helpers/resync_to_cuts.py <프로젝트명> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
BASE_HINT = "full-longform-base"
EPS = 0.02


class CutMap:
    """원본 시각 → 타임라인 시각. 잘려나갔으면 None."""

    def __init__(self, spans: list[tuple[float, float, float]]):
        # (소스시작, 소스끝, 타임라인시작) — 타임라인 순
        self.spans = sorted(spans, key=lambda s: s[2])

    def to_timeline(self, t: float) -> float | None:
        for s0, s1, t0 in self.spans:
            if s0 - EPS <= t < s1 + EPS:
                return t0 + (t - s0)
        return None

    def clamp_end(self, t0_src: float, t1_src: float) -> float:
        """구간 끝이 컷을 넘어가면 그 컷 안까지만 살린다."""
        for s0, s1, t0 in self.spans:
            if s0 - EPS <= t0_src < s1 + EPS:
                return t0 + (min(t1_src, s1) - s0)
        return t0_src

    @property
    def end(self) -> float:
        return max(t0 + (s1 - s0) for s0, s1, t0 in self.spans)


def build_map(d: dict) -> tuple[CutMap, str]:
    """컷 지도와, 그 지도가 놓인 '컷 트랙' id를 돌려준다.

    ⚠️ 컷 트랙 위의 것은 **하나도 건드리면 안 된다.** 베이스 말고도 다른
    카메라 촬영본이 끼워져 있고(260726: 갤럭시 65컷) 그것들도 저자가 손으로
    맞춰놓은 편집이다. 파일명으로 걸러내려 하면 macOS 한글 파일명 정규화
    (NFD/NFC) 때문에 새는 수가 있다 — 트랙 단위로 통째 보호한다.
    """
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    spans, track_id = [], None
    for tr in d["tracks"]:
        if tr.get("type") != "video":
            continue
        for s in tr.get("segments", []):
            m = vm.get(s["material_id"], {})
            if BASE_HINT not in str(m.get("path", "")):
                continue
            track_id = tr["id"]
            sr = s.get("source_timerange") or {}
            tt = s["target_timerange"]
            s0 = sr.get("start", 0) / 1e6
            s1 = s0 + sr.get("duration", tt["duration"]) / 1e6
            spans.append((s0, s1, tt["start"] / 1e6))
    if not spans:
        sys.exit("베이스 영상 세그먼트를 찾지 못했습니다")
    return CutMap(spans), track_id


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
    cm, cut_track = build_map(d)
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    tmap = {t["id"]: t for t in d["materials"]["texts"]}

    src_total = sum(s1 - s0 for s0, s1, _ in cm.spans)
    print(f"컷 지도: 조각 {len(cm.spans)}개 · 원본 {src_total:.0f}초 → "
          f"타임라인 {cm.end:.0f}초 ({(1-cm.end/src_total)*100:.0f}% 덜어냄)\n")

    def kind(seg: dict) -> str:
        if seg["material_id"] in tmap:
            t = tmap[seg["material_id"]]
            return {7.0: "자막", 5.0: "소제목"}.get(t.get("font_size"), "텍스트")
        if seg["material_id"] in vm:
            return "영상"
        return "오디오"

    from collections import Counter
    moved, dropped = Counter(), Counter()

    for tr in d["tracks"]:
        if tr["id"] == cut_track:                # 컷 트랙 전체가 저자의 편집이다
            continue
        keep = []
        for s in tr.get("segments", []):
            k = kind(s)
            r = s["target_timerange"]
            s0 = r["start"] / 1e6
            s1 = s0 + r["duration"] / 1e6
            t0 = cm.to_timeline(s0)
            if t0 is None:                       # 잘려나간 구간의 말이다
                dropped[k] += 1
                continue
            t1 = cm.clamp_end(s0, s1)
            r["start"] = int(t0 * 1e6)
            r["duration"] = max(int((t1 - t0) * 1e6), 200_000)
            keep.append(s)
            moved[k] += 1
        tr["segments"] = keep

    print("종류        옮김   버림(잘린 구간)")
    for k in sorted(set(moved) | set(dropped)):
        print(f"{k:10s} {moved[k]:6d} {dropped[k]:8d}")

    # 색보정은 영상 전체를 덮어야 한다
    fixed_adjust = 0
    for tr in d["tracks"]:
        if tr.get("type") != "adjust":
            continue
        for s in tr.get("segments", []):
            s["target_timerange"] = {"start": 0, "duration": int(cm.end * 1e6)}
            fixed_adjust += 1
    print(f"\n색보정(LUT) {fixed_adjust}개 → 0~{cm.end:.0f}초 전 구간 적용")

    old = d["duration"] / 1e6
    d["duration"] = int(cm.end * 1e6)
    print(f"프로젝트 길이 {old:.0f}초 → {cm.end:.0f}초")

    if args.dry_run:
        return
    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project}  (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
