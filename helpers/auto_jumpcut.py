"""말 사이 공백을 잘라내는 점프컷 — 저자의 컷 습관을 그대로 흉내낸다.

저자가 앞부분을 손으로 편집한 걸 역산하면 225컷 중 154개가 1초 미만이다.
말과 말 사이 죽은 시간을 걷어내는 작업이고, 이건 기계가 더 잘한다.
(5초 이상 큰 컷 9개 = 곁가지 통째 삭제는 판단이 필요하니 여기서 하지 않는다.)

무음 판정은 방의 소음 바닥에서 잡는다 — 260726 실측 mean -20.9dB이라
-30dB이 저자의 컷 개수와 맞아떨어졌다.

컷을 내면 뒤가 전부 당겨진다. 자막·소제목·효과음도 같이 당겨야 하므로
**옛 타임라인 → 새 타임라인** 매핑을 만들어 한 번에 옮긴다.

Usage:
    python3 helpers/auto_jumpcut.py <프로젝트명> --from 7:47 --dry-run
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

sys.path.insert(0, str(Path(__file__).parent))
from timeline_audio import cut_segments, mmss, resolve  # noqa: E402

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
NOISE_DB = -30          # 방 소음 바닥(-20.9dB) 기준 실측 보정값
MIN_SILENCE = 0.35      # 이보다 짧은 공백은 말의 호흡이다 — 놔둔다
KEEP_PAD = 0.12         # 잘라내되 앞뒤로 이만큼은 남긴다 (말이 잘리지 않게)


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def detect_silence(path: str, s0: float, dur: float) -> list[tuple[float, float]]:
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-ss", f"{s0:.3f}", "-t", f"{dur:.3f}",
         "-i", path, "-af", f"silencedetect=noise={NOISE_DB}dB:d={MIN_SILENCE}",
         "-f", "null", "-"], capture_output=True, text=True)
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start:\s*([\d.]+)", line)
        if m:
            start = float(m.group(1))
        m = re.search(r"silence_end:\s*([\d.]+)", line)
        if m and start is not None:
            out.append((s0 + start, s0 + float(m.group(1))))
            start = None
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--from", dest="t_from", required=True,
                    help="이 타임라인 시각부터 (mm:ss) — 손편집 구간은 건드리지 않는다")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    pdir = DRAFT_ROOT / args.project
    info = pdir / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    t_from = mmss(args.t_from)

    vm = {v["id"]: v for v in d["materials"]["videos"]}
    track = next(tr for tr in d["tracks"] if tr.get("type") == "video" and any(
        "full-longform-base" in str(vm.get(s["material_id"], {}).get("path", ""))
        for s in tr.get("segments", [])))
    track["segments"].sort(key=lambda s: s["target_timerange"]["start"])

    # ── 대상 구간의 무음을 '옛 타임라인' 좌표로 모은다 ──────
    holes: list[tuple[float, float]] = []
    for s in track["segments"]:
        tt, sr = s["target_timerange"], (s.get("source_timerange") or {})
        t0, dur = tt["start"] / 1e6, tt["duration"] / 1e6
        if t0 + dur <= t_from or dur < 1.0:
            continue
        path = resolve(vm[s["material_id"]].get("path", ""), pdir)
        if not Path(path).exists():
            continue
        s0 = sr.get("start", 0) / 1e6
        off = t0 - s0                                    # 소스 → 옛 타임라인
        for a, b in detect_silence(path, s0, dur):
            a, b = a + KEEP_PAD, b - KEEP_PAD
            if b - a < MIN_SILENCE:
                continue
            holes.append((max(a + off, t_from), b + off))
    holes = [(a, b) for a, b in sorted(holes) if b > a]

    total = sum(b - a for a, b in holes)
    end = max(s["target_timerange"]["start"] + s["target_timerange"]["duration"]
              for s in track["segments"]) / 1e6
    span = end - t_from
    print(f"대상 {t_from/60:.1f}~{end/60:.1f}분 ({span:.0f}초)")
    print(f"잘라낼 공백 {len(holes)}개 · {total:.0f}초 ({total/span*100:.0f}%) "
          f"— 1초 미만 {sum(1 for a,b in holes if b-a<1)}개")
    print(f"영상 길이 {end/60:.1f}분 → {(end-total)/60:.1f}분")
    print(f"\n표본 10개:")
    for a, b in holes[:10]:
        print(f"   {int(a//60):2d}:{int(a%60):02d}  {b-a:.2f}초")

    if args.dry_run:
        print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    # ── 옛 타임라인 → 새 타임라인 ────────────────────────
    def shift(t: float, snap: bool = True) -> float | None:
        """옛 타임라인 → 새 타임라인.

        잘려나간 공백 안으로 떨어지면 그 공백이 끝나는 자리로 당긴다.
        자막 시작이 침묵에 0.1초 걸쳤다고 자막을 통째로 버리면 말이 사라진다
        (260726: 그렇게 35개를 잃었다 — '클로드가 이제 디자인을 하는 거죠').
        """
        cut = 0.0
        for a, b in holes:
            if t >= b:
                cut += b - a
            elif t > a:
                if not snap:
                    return None
                return b - (cut + (b - a))               # 공백 직후로
            else:
                break
        return t - cut

    # 컷 트랙: 무음을 빼고 조각을 다시 만든다
    new_segs = []
    for s in track["segments"]:
        tt, sr = s["target_timerange"], (s.get("source_timerange") or {})
        t0, dur = tt["start"] / 1e6, tt["duration"] / 1e6
        s0 = sr.get("start", 0) / 1e6
        pieces, cur = [], t0
        for a, b in holes:
            if b <= t0 or a >= t0 + dur:
                continue
            if a > cur:
                pieces.append((cur, min(a, t0 + dur)))
            cur = max(cur, b)
        if cur < t0 + dur:
            pieces.append((cur, t0 + dur))
        for p0, p1 in pieces:
            if p1 - p0 < 0.08:
                continue
            n = json.loads(json.dumps(s))
            n["id"] = nid()
            n["target_timerange"] = {"start": int(shift(p0, snap=False) * 1e6),
                                     "duration": int((p1 - p0) * 1e6)}
            n["source_timerange"] = {"start": int((s0 + (p0 - t0)) * 1e6),
                                     "duration": int((p1 - p0) * 1e6)}
            new_segs.append(n)
    track["segments"] = sorted(new_segs,
                               key=lambda s: s["target_timerange"]["start"])

    # 나머지 트랙: 같이 당긴다
    from collections import Counter
    moved, dropped = Counter(), Counter()
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    for tr in d["tracks"]:
        if tr["id"] == track["id"]:
            continue
        keep = []
        for s in tr.get("segments", []):
            r = s["target_timerange"]
            a = r["start"] / 1e6
            k = {7.0: "자막", 5.0: "소제목"}.get(
                tmap.get(s.get("material_id"), {}).get("font_size"), tr.get("type"))
            nt = shift(a)
            if nt is None:
                dropped[k] += 1
                continue
            nb = shift(a + r["duration"] / 1e6)
            r["start"] = int(nt * 1e6)
            if nb is not None:
                r["duration"] = max(int((nb - nt) * 1e6), 200_000)
            keep.append(s)
            moved[k] += 1
        tr["segments"] = keep
    print("\n종류        옮김   버림")
    for k in sorted(set(moved) | set(dropped), key=str):
        print(f"{str(k):10s} {moved[k]:6d} {dropped[k]:6d}")

    d["duration"] = int((end - total) * 1e6)
    for tr in d["tracks"]:
        if tr.get("type") == "adjust":
            for s in tr["segments"]:
                s["target_timerange"] = {"start": 0, "duration": d["duration"]}

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
