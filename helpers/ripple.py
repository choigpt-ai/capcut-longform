"""컷을 내고 뒤를 당기는 일 — 한 곳에서만 한다.

점프컷(무음 제거)과 군말컷(맞장구 제거)이 각자 이 로직을 갖고 있으면
반드시 어긋난다. 260726에 계측을 두 군데 두었다가 소제목 16/19개를 잃은
전례가 있어서, 자르고 당기는 일은 여기 하나로 모은다.

핵심 규칙 두 가지 (둘 다 실제로 당하고 배웠다)
  · 자막이 잘릴 구간에 **0.1초라도 걸치면 통째로 버리지 않는다.** 구간이
    끝나는 자리로 당긴다 (260726: 그렇게 자막 35개를 잃었다).
  · 컷 트랙 조각을 만들 때는 스냅하지 않는다 — 실제로 사라진 영상이므로.
"""

from __future__ import annotations

import json
import random
from collections import Counter


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def base_track(d: dict, hint: str = "full-longform-base") -> dict:
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    return next(tr for tr in d["tracks"] if tr.get("type") == "video" and any(
        hint in str(vm.get(s["material_id"], {}).get("path", ""))
        for s in tr.get("segments", [])))


def apply_cuts(d: dict, holes: list[tuple[float, float]]) -> Counter:
    """`holes`(타임라인 좌표 구간)를 들어내고 나머지를 전부 당긴다."""
    holes = [(a, b) for a, b in sorted(holes) if b > a]
    if not holes:
        return Counter()

    def shift(t: float, snap: bool = True) -> float | None:
        cut = 0.0
        for a, b in holes:
            if t >= b:
                cut += b - a
            elif t > a:
                if not snap:
                    return None
                return b - (cut + (b - a))       # 잘린 구간 직후로
            else:
                break
        return t - cut

    track = base_track(d)
    track["segments"].sort(key=lambda s: s["target_timerange"]["start"])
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
    track["segments"] = sorted(new_segs, key=lambda s: s["target_timerange"]["start"])

    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    moved = Counter()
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
                moved[f"{k} 버림"] += 1
                continue
            nb = shift(a + r["duration"] / 1e6)
            r["start"] = int(nt * 1e6)
            if nb is not None:
                r["duration"] = max(int((nb - nt) * 1e6), 200_000)
            keep.append(s)
            moved[k] += 1
        tr["segments"] = keep

    end = max(s["target_timerange"]["start"] + s["target_timerange"]["duration"]
              for s in track["segments"])
    d["duration"] = end
    for tr in d["tracks"]:
        if tr.get("type") == "adjust":
            for s in tr["segments"]:
                s["target_timerange"] = {"start": 0, "duration": end}
    return moved
