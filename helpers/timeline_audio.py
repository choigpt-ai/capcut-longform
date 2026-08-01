"""편집된 타임라인의 소리를 그대로 복원한다.

캡컷을 내보내지 않고도 "지금 이 시각에 실제로 무슨 말이 나오는가"를 확인해야
자막이 맞는지 알 수 있다. 컷 트랙의 세그먼트들은 각자 어느 원본의 어느 구간을
타임라인 어디에 놓았는지 알고 있으니, 그대로 이어붙이면 편집본의 소리가 된다.

베이스 말고 다른 촬영본(갤럭시 등)이 끼어 있어도 그 세그먼트의 소재 경로를
따라가므로 함께 복원된다 — 자막이 비어 있는 구간이 바로 그런 곳이다.

Usage:
    python3 helpers/timeline_audio.py <프로젝트명> --from 6:12 --to 7:46 -o gap.wav
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
BASE_HINT = "full-longform-base"


def mmss(v: str) -> float:
    if ":" in v:
        m, s = v.split(":")
        return int(m) * 60 + float(s)
    return float(v)


def resolve(path: str, project_dir: Path) -> str:
    """캡컷은 프로젝트 안 파일을 ##_draftpath_placeholder_<UUID>_##로 적는다."""
    if path.startswith("##_draftpath_placeholder_"):
        return str(project_dir / path.split("_##/", 1)[-1])
    return path


def cut_segments(d: dict, project_dir: Path) -> list[tuple[float, float, float, str]]:
    """(타임라인시작, 소스시작, 길이, 파일경로) — 컷 트랙 전체."""
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    track = None
    for tr in d["tracks"]:
        if tr.get("type") == "video" and any(
                BASE_HINT in str(vm.get(s["material_id"], {}).get("path", ""))
                for s in tr.get("segments", [])):
            track = tr
            break
    if track is None:
        sys.exit("컷 트랙을 찾지 못했습니다")

    out = []
    for s in track["segments"]:
        m = vm.get(s["material_id"], {})
        p = resolve(m.get("path", ""), project_dir)
        if not p or not Path(p).exists():
            continue
        tt, sr = s["target_timerange"], (s.get("source_timerange") or {})
        out.append((tt["start"] / 1e6, sr.get("start", 0) / 1e6,
                    tt["duration"] / 1e6, p))
    out.sort()
    return out


def build(project: str, t_from: float, t_to: float, dest: Path) -> None:
    pdir = DRAFT_ROOT / project
    d = json.loads((pdir / "draft_info.json").read_text(encoding="utf-8"))
    segs = [s for s in cut_segments(d, pdir) if s[0] + s[2] > t_from and s[0] < t_to]
    if not segs:
        sys.exit("해당 구간에 세그먼트가 없습니다")

    with tempfile.TemporaryDirectory() as td:
        tmp, parts = Path(td), []
        for i, (t0, s0, dur, path) in enumerate(segs):
            # 요청 구간과 겹치는 부분만 잘라온다
            head = max(t_from - t0, 0)
            tail = max((t0 + dur) - t_to, 0)
            take = dur - head - tail
            if take <= 0.02:
                continue
            w = tmp / f"{i:04d}.wav"
            r = subprocess.run(
                ["ffmpeg", "-nostdin", "-loglevel", "error", "-y",
                 "-ss", f"{s0 + head:.3f}", "-t", f"{take:.3f}", "-i", path,
                 "-vn", "-ac", "1", "-ar", "16000", str(w)], capture_output=True)
            if r.returncode == 0 and w.exists():
                parts.append(w)
        if not parts:
            sys.exit("추출된 오디오가 없습니다")
        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts), encoding="utf-8")
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "concat",
                        "-safe", "0", "-i", str(lst), "-c", "copy", str(dest)],
                       check=True, capture_output=True)
    srcs = {Path(p).name for *_, p in segs}
    print(f"✅ {dest.name} — 조각 {len(segs)}개 / 소재 {', '.join(sorted(srcs))}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--from", dest="t_from", required=True, help="mm:ss 또는 초")
    ap.add_argument("--to", dest="t_to", required=True)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    build(a.project, mmss(a.t_from), mmss(a.t_to), Path(a.out))


if __name__ == "__main__":
    main()
