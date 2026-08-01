"""자막을 **문장 단위**로 다시 끊는다.

저자 목표(260727): "시청자가 한 문장, 한 문장씩 자막을 보면서 이해하게."
글자수만 보고 18자에서 끊으면 "요리사죠 요리사 얘네는 막 / 요리하는 거예요"처럼
문장 한가운데가 잘려 읽는 흐름이 끊긴다.

그래서 끊을 자리를 **어미**로 고른다.
    · 마침표·물음표·느낌표 → 가장 강한 경계
    · `~요` `~다` `~죠` `~까` `~네` 로 끝나는 말 → 문장 끝
    · 침묵이 길수록 좋은 자리 (사람이 실제로 쉰 곳)
길이는 상한만 지킨다 — 저자 편집분 실측 최대 26자.

시각은 기존 자막에서 그대로 가져온다(자막 안에서만 보간). 침묵을 가로질러
보간하지 않는다 — 그러면 말보다 자막이 앞선다.

Usage:
    python3 helpers/resplit_subs.py <프로젝트명> --from 3:00 [--dry-run]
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
from typing import NamedTuple

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
SUB_SIZE = 7.0
SUB_MAX = 26            # 저자 편집분 실측 최대
SUB_IDEAL = 20          # 문장이 통째로 들어가도록 넉넉히 (실측 최적)
SUB_MIN = 5             # 이보다 짧은 조각은 만들지 않는다
GAP_SPLIT = 0.55        # 이보다 긴 침묵이면 무조건 끊는다

END_PUNCT = 60.0        # 마침표·물음표에서 끊을 때 보상
END_ENDING = 90.0       # 종결어미에서 끊을 때 보상 — 길이보다 세게 준다
GAP_BONUS = 20.0        # 침묵 길이 보상

# 종결어미 — 뒤에 문장부호가 없어도 문장이 끝났다고 본다
ENDING = re.compile(
    r"(습니다|입니다|합니다|됩니다|드립니다|"
    r"거든요|잖아요|는데요|더라고요|네요|군요|세요|게요|까요|나요|죠|"
    r"어요|아요|에요|예요|해요|와요|봐요|요|"
    r"한다|된다|이다|같다|보다|아니다|든다|는다|았다|었다|겠다|다)$")


class Word(NamedTuple):
    text: str
    t0: float
    t1: float
    hard: bool          # 마침표 등 강한 경계
    soft: bool          # 종결어미


def to_words(subs: list[tuple[float, float, str]]) -> list[Word]:
    """기존 자막 → 단어별 시각. 자막 구간 안에서만 보간한다."""
    out: list[Word] = []
    for st, en, text in subs:
        n = len(text)
        if not n:
            continue
        per = (en - st) / n
        pos = 0
        for w in text.split():
            i = text.index(w, pos)
            bare = w.rstrip(".?!…\"')]}")
            out.append(Word(w, st + i * per, st + (i + len(w)) * per,
                            bool(re.search(r"[.?!…]$", w)),
                            bool(ENDING.search(bare)) and len(bare) >= 2))
            pos = i + len(w)
    return out


def chunk(run: list[Word]) -> list[list[Word]]:
    """어미를 우선하고 길이는 상한만 지키는 DP 분할."""
    n = len(run)
    wl = [len(w.text) for w in run]
    INF = float("inf")
    best, back = [0.0] + [INF] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        length = 0
        for i in range(j - 1, -1, -1):
            length += wl[i] + (1 if i < j - 1 else 0)
            if length > SUB_MAX:
                break
            if best[i] == INF or (length < SUB_MIN and j < n):
                continue
            w = run[j - 1]
            bonus = END_PUNCT if w.hard else (END_ENDING if w.soft else 0.0)
            if j == n:
                bonus = max(bonus, END_PUNCT)
            else:
                gap = run[j].t0 - w.t1
                bonus += GAP_BONUS * min(gap, GAP_SPLIT) / GAP_SPLIT
            cost = best[i] + (length - SUB_IDEAL) ** 2 * 0.20 - bonus
            if cost < best[j]:
                best[j], back[j] = cost, i
    out, j = [], n
    while j > 0:
        out.append(run[back[j]:j])
        j = back[j]
    return out[::-1]


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def mmss(v: str) -> float:
    if ":" in v:
        m, s = v.split(":")
        return int(m) * 60 + float(s)
    return float(v)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--from", dest="t_from", default="0",
                    help="이 시각부터 다시 끊는다 (앞은 손대지 않는다)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    t_from = mmss(args.t_from)

    keep_segs, redo, proto_mat, proto_seg, host = [], [], None, None, None
    for tr in d["tracks"]:
        rest = []
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if not t or t.get("font_size") != SUB_SIZE:
                rest.append(s)
                continue
            host = host or tr
            proto_mat = proto_mat or t
            proto_seg = proto_seg or s
            r = s["target_timerange"]
            st, en = r["start"] / 1e6, (r["start"] + r["duration"]) / 1e6
            (redo if st >= t_from else keep_segs).append(
                (st, en, json.loads(t["content"])["text"], s))
        tr["segments"] = rest
    if not redo:
        sys.exit("다시 끊을 자막이 없습니다")
    redo.sort()

    words = to_words([(a, b, c) for a, b, c, _ in redo])
    runs, cur = [], [words[0]]
    for w in words[1:]:
        if w.t0 - cur[-1].t1 > GAP_SPLIT or cur[-1].hard:
            runs.append(cur)
            cur = []
        cur.append(w)
    runs.append(cur)
    pieces = [(" ".join(x.text for x in c), c[0].t0, c[-1].t1)
              for run in runs for c in chunk(run)]
    pieces.sort(key=lambda p: p[1])

    import statistics as st_
    L = [len(t) for t, _, _ in pieces]
    end_ok = sum(1 for t, _, _ in pieces
                 if re.search(r"[.?!]$", t) or ENDING.search(t.rstrip(".?!").split()[-1]))
    print(f"{args.t_from} 이후 자막 {len(redo)}개 → {len(pieces)}개")
    print(f"  길이 평균 {st_.mean(L):.1f}자 (최대 {max(L)}) · "
          f"문장 끝으로 끝나는 비율 {end_ok/len(pieces)*100:.0f}%")
    print(f"  (이전: 평균 {st_.mean([len(c) for _,_,c,_ in redo]):.1f}자)\n")
    for t, a, b in pieces[:14]:
        print(f"  {int(a//60):2d}:{a%60:05.2f} +{b-a:4.2f}  {t}")

    if args.dry_run:
        print("\n(제안만 출력했습니다 — 적용하려면 --dry-run 을 빼고 실행)")
        return

    new = [s for _, _, _, s in keep_segs]
    for i, (text, a, b) in enumerate(pieces):
        if i + 1 < len(pieces):
            b = min(max(b, b), pieces[i + 1][1] - 0.03)
        mat = json.loads(json.dumps(proto_mat))
        mat["id"] = nid()
        content = {"styles": [{
            "fill": {"content": {"solid": {"color": [1, 1, 1]},
                                 "render_type": "solid"}},
            "range": [0, len(text)], "size": SUB_SIZE,
            "font": {"path": mat["font_path"], "id": ""}}], "text": text}
        mat["content"] = json.dumps(content, ensure_ascii=False)
        mat["base_content"] = mat["content"]
        mat.update(recognize_task_id="", recognize_text=text, group_id="",
                   words={"start_time": [], "end_time": [], "text": []},
                   current_words={"start_time": [], "end_time": [], "text": []})
        d["materials"]["texts"].append(mat)
        seg = json.loads(json.dumps(proto_seg))
        seg.update(id=nid(), material_id=mat["id"],
                   target_timerange={"start": int(a * 1e6),
                                     "duration": max(int((b - a) * 1e6), 300_000)})
        new.append(seg)
    new.sort(key=lambda s: s["target_timerange"]["start"])
    host["segments"] = new
    d["tracks"] = [tr for tr in d["tracks"] if tr.get("segments")]

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
