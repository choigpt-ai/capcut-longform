"""자막이 비어 있는 구간을 전사해서 채운다.

다른 카메라 촬영본을 끼워 넣으면(260726: 갤럭시 65컷, 94초) 그 구간엔 자막이
없다. 원본 전사에 없던 소리이기 때문이다. 편집된 타임라인의 소리를 그대로
복원해 전사하고, 기존 자막과 같은 규칙(18자 상한·의미 단위)으로 잘라 넣는다.

캡션 소재는 **기존 자막을 템플릿째 복제**한다 — type=subtitle 이어야 배경이
승인본처럼 렌더된다 (260726 교훈).

Usage:
    python3 helpers/fill_subs.py <프로젝트명> --from 6:12 --to 7:46
    python3 helpers/fill_subs.py <프로젝트명> --auto        # 빈 구간 자동 탐지
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from timeline_audio import build as build_audio, mmss  # noqa: E402

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
WHISPER_PY = (Path.home() / "Desktop/Claude Code/03.콘텐츠자동화"
              "/17.영상편집자동화/.venv/bin/python")
SUB_SIZE, SUB_MAX, SUB_IDEAL = 7.0, 18, 16
SUB_GAP, MIN_HOLE = 0.45, 8.0

TRANSCRIBE = r'''
import json, sys
from faster_whisper import WhisperModel
m = WhisperModel("small", device="cpu", compute_type="int8")
segs, _ = m.transcribe(sys.argv[1], language="ko", vad_filter=True,
                       word_timestamps=True)
out = []
for s in segs:
    for w in (s.words or []):
        t = w.word.strip()
        if t:
            out.append([t, w.start, w.end])
print(json.dumps(out, ensure_ascii=False))
'''


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def chunk(run: list) -> list[list]:
    """길이보다 의미 경계를 우선하는 DP 분할 (resplit_subs와 같은 규칙)."""
    n = len(run)
    wl = [len(w[0]) for w in run]
    INF = float("inf")
    best, back = [0.0] + [INF] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        length = 0
        for i in range(j - 1, -1, -1):
            length += wl[i] + (1 if i < j - 1 else 0)
            if length > SUB_MAX:
                break
            if best[i] == INF:
                continue
            gap = 1.0 if j == n else run[j][1] - run[j - 1][2]
            cost = best[i] + (length - SUB_IDEAL) ** 2 - 25.0 * min(gap, SUB_GAP) / SUB_GAP
            if cost < best[j]:
                best[j], back[j] = cost, i
    out, j = [], n
    while j > 0:
        out.append(run[back[j]:j])
        j = back[j]
    return out[::-1]


def subtitles(d: dict) -> list[tuple[float, float, dict, dict]]:
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    out = []
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if t and t.get("font_size") == SUB_SIZE:
                r = s["target_timerange"]
                out.append((r["start"] / 1e6, (r["start"] + r["duration"]) / 1e6, t, s))
    out.sort(key=lambda r: r[0])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--from", dest="t_from")
    ap.add_argument("--to", dest="t_to")
    ap.add_argument("--auto", action="store_true", help="빈 구간 자동 탐지")
    args = ap.parse_args()

    if subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    subs = subtitles(d)

    if args.auto:
        holes = [(a[1], b[0]) for a, b in zip(subs, subs[1:])
                 if b[0] - a[1] > MIN_HOLE]
    else:
        holes = [(mmss(args.t_from), mmss(args.t_to))]
    if not holes:
        print("채울 구간이 없습니다")
        return
    print(f"채울 구간 {len(holes)}개: " +
          ", ".join(f"{int(a//60)}:{int(a%60):02d}~{int(b//60)}:{int(b%60):02d}"
                    for a, b in holes))

    proto_mat, proto_seg = subs[0][2], subs[0][3]
    sub_track = next(tr for tr in d["tracks"]
                     if any(s is proto_seg for s in tr.get("segments", [])))

    added = 0
    with tempfile.TemporaryDirectory() as td:
        for a, b in holes:
            wav = Path(td) / f"{int(a)}.wav"
            build_audio(args.project, a, b, wav)
            r = subprocess.run([str(WHISPER_PY), "-c", TRANSCRIBE, str(wav)],
                               capture_output=True, text=True)
            if r.returncode != 0:
                print(f"   ⚠️ 전사 실패: {r.stderr[-200:]}")
                continue
            words = [(w, s, e) for w, s, e in json.loads(r.stdout.strip().splitlines()[-1])]
            if not words:
                print(f"   말소리 없음 — 건너뜀")
                continue

            runs, cur = [], [words[0]]
            for w in words[1:]:
                if w[1] - cur[-1][2] > SUB_GAP:
                    runs.append(cur)
                    cur = []
                cur.append(w)
            runs.append(cur)

            for run in runs:
                for c in chunk(run):
                    text = " ".join(x[0] for x in c)
                    st, en = a + c[0][1], a + c[-1][2]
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
                               target_timerange={"start": int(st * 1e6),
                                                 "duration": max(int((en - st) * 1e6),
                                                                 300_000)})
                    sub_track["segments"].append(seg)
                    added += 1
            print(f"   {int(a//60)}:{int(a%60):02d}~ 자막 생성 (단어 {len(words)}개)")

    sub_track["segments"].sort(key=lambda s: s["target_timerange"]["start"])
    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 자막 {added}개 추가 → {args.project} (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
