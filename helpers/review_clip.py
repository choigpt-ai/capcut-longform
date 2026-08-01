"""효과음 몰아보기 — 34분을 3분으로 줄여 검수한다.

감을 말로 설명하긴 어렵지만 O/X는 빠르다. 그래서 효과음이 터지는 자리
앞뒤 1.5초만 잘라 이어붙인다. 저자는 이 클립만 보고 번호에 O/X를 찍고,
X는 이유를 한 단어로 남긴다(잦다 / 자리 / 소리). 그 판정이 다음 회차의
`config/rhythm_channel.yaml`을 고치는 근거가 된다.

Usage:
    python3 helpers/review_clip.py <프로젝트명>
    python3 helpers/review_clip.py <프로젝트명> --pad 2.0 --limit 20
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
REF = DRAFT_ROOT / "260627(토)ep1.바이브코딩으로 AI 자동화/draft_info.json"
ROOT = Path(__file__).resolve().parents[1]
RHYTHM = ROOT / "config/rhythm_channel.yaml"
OUT = ROOT / "output"
FONT = Path.home() / ("Library/Containers/com.lemon.lvoverseas/Data"
                      "/Library/Fonts/GmarketSansBold.otf")


def sound_paths() -> dict[str, str]:
    d = json.loads(REF.read_text(encoding="utf-8"))
    out = {}
    for a in d["materials"].get("audios", []):
        if a.get("name") and Path(a.get("path", "")).exists():
            out.setdefault(a["name"], a["path"])
    return out


def cut(base: Path, sfx: Path, item: dict, pad: float, label: str,
        dest: Path, tmp: Path) -> bool:
    """한 조각: 효과음 자리 앞뒤 pad초 + 실제 효과음 소리 + 라벨."""
    start = max(item["t"] - pad, 0)
    lab = tmp / f"{dest.stem}.txt"
    lab.write_text(label, encoding="utf-8")

    # 효과음은 조각 안에서 pad초 지점에 떨어진다
    delay = int(pad * 1000)
    fc = (f"[1:a]adelay={delay}|{delay},volume={item['volume']}[s];"
          f"[0:a][s]amix=inputs=2:duration=first:normalize=0[a];"
          f"[0:v]scale=1280:-2,"
          f"drawtext=fontfile='{FONT}':textfile='{lab}':x=24:y=24:"
          f"fontsize=34:fontcolor=white:borderw=4:bordercolor=black,"
          f"drawbox=x=0:y=0:w=6:h=ih:color=red@0.9:t=fill:"
          f"enable='between(t,{pad},{pad + 0.4})'[v]")
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-loglevel", "error", "-y",
         "-ss", f"{start:.3f}", "-t", f"{pad * 2:.2f}", "-i", str(base),
         "-i", str(sfx), "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
         "-r", "30", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(dest)],
        capture_output=True)
    if r.returncode != 0:
        print(f"   ⚠️ {dest.name}: {r.stderr.decode()[-160:]}")
    return r.returncode == 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--pad", type=float, default=1.5, help="효과음 앞뒤 초")
    ap.add_argument("--limit", type=int, default=0, help="앞에서 N개만")
    args = ap.parse_args()

    plan_f = OUT / "audio_plan.json"
    if not plan_f.exists():
        sys.exit("배치안이 없습니다 — 먼저 place_audio.py 를 실행하세요")
    plan = json.loads(plan_f.read_text(encoding="utf-8"))
    g = yaml.safe_load(RHYTHM.read_text(encoding="utf-8"))
    labels = {t["id"]: t["label"] for t in g["triggers"]}

    base = DRAFT_ROOT / args.project / "assets/video/full-longform-base.mp4"
    if not base.exists():
        sys.exit(f"베이스 영상 없음: {base}")
    paths = sound_paths()

    items = plan["sfx"]
    if args.limit:
        items = items[:args.limit]

    OUT.mkdir(exist_ok=True)
    made, rows = [], []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for i, it in enumerate(items, 1):
            src = paths.get(it["sound"])
            if not src:
                print(f"   ⚠️ 소재 없음: {it['sound']}")
                continue
            mm, ss = int(it["t"] // 60), int(it["t"] % 60)
            label = f"{i:02d}/{len(items)}   {mm:02d}m{ss:02d}s   {labels.get(it['trigger'], it['trigger'])}"
            dest = tmp / f"c{i:03d}.mp4"
            if cut(base, Path(src), it, args.pad, label, dest, tmp):
                made.append(dest)
                rows.append(f"| {i:02d} | {mm:02d}:{ss:02d} | "
                            f"{labels.get(it['trigger'], it['trigger'])} | "
                            f"{it['why'].replace('|', '/')} |  |  |")
            if i % 10 == 0:
                print(f"   … {i}/{len(items)}")

        lst = tmp / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in made), encoding="utf-8")
        final = OUT / f"효과음_몰아보기_{args.project}.mp4"
        r = subprocess.run(
            ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-f", "concat",
             "-safe", "0", "-i", str(lst), "-c", "copy", str(final)],
            capture_output=True)
        if r.returncode != 0:
            sys.exit(f"이어붙이기 실패: {r.stderr.decode()[-300:]}")

    sheet = OUT / f"효과음_검수표_{args.project}.md"
    sheet.write_text(
        "# 효과음 검수표\n\n"
        "몰아보기 클립을 보며 O/X만 찍어주세요. X면 이유를 한 단어로 —\n"
        "`잦다`(밀도) / `자리`(타이밍) / `소리`(소재가 안 어울림)\n\n"
        "| # | 시각 | 종류 | 근거 | O/X | 이유 |\n"
        "|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n",
        encoding="utf-8")

    dur = len(made) * args.pad * 2
    print(f"\n✅ 몰아보기 {len(made)}개 · {dur/60:.1f}분 → {final.name}")
    print(f"   검수표 → {sheet.name}")


if __name__ == "__main__":
    main()
