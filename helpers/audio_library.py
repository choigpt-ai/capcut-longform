"""음원 라이브러리 — 받아둔 BGM·효과음을 색인해 편집에 바로 쓰게 만든다.

지금 효과음은 ep1(승인본)에 들어 있던 12종이 전부다. 같은 소리만 돌려쓰니
회차가 쌓일수록 뻔해진다. 저자가 아트리스트를 1년 결제해 뒀고 **받아두면
저작권까지 넘어오므로 쓸수록 자산이 쌓인다** — 그러니 받은 걸 놀리지 않는
구조가 필요하다.

받아서 폴더에 넣기만 하면 여기서 색인한다.

    ~/Music/Artlist/
        bgm/         배경음악 (길이 30초 이상)
        sfx/         효과음   (길이 10초 미만)

역할은 **파일명에서 읽는다.** 아트리스트 파일명은 대개 영어 설명이 붙어 있어
(예: `Whoosh Transition Fast.wav`) 그걸로 어디 쓸지 정할 수 있다.
못 읽으면 길이로 짐작한다 — 1초 미만은 타격음, 1~3초는 전환음.

Usage:
    python3 helpers/audio_library.py            # 색인
    python3 helpers/audio_library.py --list     # 역할별로 보기
"""

from __future__ import annotations

import argparse
import json
import subprocess
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "config" / "audio_library.json"
LIBS = [Path.home() / "Music/Artlist", Path.home() / "Downloads/Artlist"]
EXTS = (".wav", ".mp3", ".aiff", ".aif", ".m4a", ".flac")

# 역할 → 파일명에 나올 만한 말. rhythm_channel.yaml 의 트리거와 짝을 맞춘다.
ROLES = {
    "transition": ("whoosh", "swoosh", "transition", "swipe", "pass by", "riser",
                   "sweep", "휙", "전환"),
    "impact":     ("impact", "hit", "punch", "boom", "slam", "stab", "타격"),
    "notify":     ("notification", "ui ", "beep", "ping", "pop", "click", "alert",
                   "bell", "알림"),
    "positive":   ("success", "correct", "win", "achieve", "cheer", "magic",
                   "sparkle", "정답", "마법"),
    "tension":    ("tension", "suspense", "drone", "dark", "riser long", "긴장"),
    "typing":     ("typewriter", "keyboard", "typing", "타자"),
}


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def duration(p: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(p)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def role_of(name: str, dur: float) -> str:
    low = nfc(name).lower()
    for role, words in ROLES.items():
        if any(w in low for w in words):
            return role
    # 이름으로 못 읽으면 길이로 짐작한다
    if dur >= 30:
        return "bgm"
    if dur < 1.0:
        return "impact"
    if dur < 3.0:
        return "transition"
    return "sfx"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="색인 결과만 보기")
    args = ap.parse_args()

    if args.list and INDEX.exists():
        items = json.loads(INDEX.read_text(encoding="utf-8"))
        by = defaultdict(list)
        for x in items:
            by[x["role"]].append(x)
        for role, xs in sorted(by.items(), key=lambda r: -len(r[1])):
            print(f"\n■ {role} — {len(xs)}개")
            for x in xs[:8]:
                print(f"   {x['dur']:5.1f}초  {x['name'][:52]}")
        return

    found = []
    for root in LIBS:
        if not root.exists():
            continue
        for p in sorted(root.rglob("*")):
            if p.suffix.lower() not in EXTS:
                continue
            d = duration(p)
            found.append({"path": str(p), "name": nfc(p.stem),
                          "dur": round(d, 2), "role": role_of(p.stem, d)})

    if not found:
        print("받아둔 음원이 없습니다.")
        print("아트리스트에서 내려받아 아래에 넣어주세요 (하위 폴더 자유):")
        for r in LIBS:
            print(f"   {r}")
        for r in LIBS:
            (r / "bgm").mkdir(parents=True, exist_ok=True)
            (r / "sfx").mkdir(parents=True, exist_ok=True)
        print("\n폴더는 만들어 뒀습니다.")
        return

    INDEX.parent.mkdir(exist_ok=True)
    INDEX.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"음원 {len(found)}개 색인 → {INDEX.name}")
    print(f"  역할별: {dict(Counter(x['role'] for x in found))}")


if __name__ == "__main__":
    main()
