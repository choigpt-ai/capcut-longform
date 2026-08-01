"""음원 수집 — 어떤 소리가 부족한지 알려주고, 받은 건 바로 쓰게 만든다.

저자가 아트리스트를 1년 결제해 뒀고 **받아두면 저작권까지 넘어온다.**
그러니 목표는 "많이 받는 것"이 아니라 **빈 역할을 메우는 것**이다.
전환음만 50개 있고 타격음이 0개면 편집은 여전히 뻔하다.

이 스크립트가 하는 일
    1. 지금 라이브러리를 역할별로 세어 **모자란 역할**을 뽑는다
    2. 역할마다 아트리스트에서 검색할 말을 만들어 준다 (영어)
    3. 받아온 파일을 색인한다 (audio_library.py 호출)

■ 왜 받는 것까지 자동화하지 않는가 (260801 실측)
   · 아트리스트 **커넥터**는 AI 생성 도구(generate_image/video/voiceover)만 연다.
     스톡 카탈로그를 검색하거나 내려받는 도구가 아예 없다.
   · **크롬 자동화**로는 카탈로그가 보이고 다운로드 버튼도 눌린다(아트리스트 쪽에
     '받음' 표시까지 남는다). 그런데 **파일이 디스크에 안 떨어진다.** 몇 번 반복하니
     사이트가 목록 렌더링을 멈췄다 — 봇 감지로 보인다. 계정이 걸릴 일이라 멈췄다.
   → 그래서 **고르는 일**(무엇이 부족한지, 뭐라고 검색할지)만 자동화하고
     **받는 클릭**은 사람이 한다. 아래 링크를 열면 검색 결과가 바로 뜬다.

Usage:
    python3 helpers/collect_audio.py            # 부족한 역할 보고
    python3 helpers/collect_audio.py --target 10
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "config" / "audio_library.json"
OUT = ROOT / "output"

# 역할별로 아트리스트에서 뭘 찾아야 하는지. 편집에서 쓰는 자리와 짝이 맞는다.
WANT = {
    "transition": ("장면·소제목이 바뀔 때", "whoosh transition, swoosh sweep, riser short"),
    "impact":     ("열거·강한 포인트를 찍을 때", "impact hit short, punch stab, boom short"),
    "notify":     ("수치·도구 이름이 나올 때", "ui notification, soft beep ping, pop click"),
    "positive":   ("정의·핵심 주장을 못박을 때", "success chime, positive confirm, magic sparkle"),
    "typing":     ("자료·카드가 뜰 때", "typewriter keys, keyboard typing short"),
    "tension":    ("긴장을 만들 때", "tension drone, suspense riser"),
    "bgm":        ("오프닝·챕터 스팅", "cinematic short sting, corporate uplifting instrumental"),
}
NEED_PER_ROLE = 8          # 역할당 이만큼은 있어야 소리가 안 겹친다

# 검색어를 아트리스트 링크로 바꾼다 — 열면 결과가 바로 뜨고, ⬇만 누르면 된다.
# 효과음과 음악은 카탈로그가 갈려 있어 경로가 다르다.
def links(role: str, query: str) -> list[str]:
    base = "https://artlist.io/royalty-free-music/search" if role == "bgm" \
        else "https://artlist.io/sfx/search"
    return [f"{base}?terms={quote(t.strip())}" for t in query.split(",")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=NEED_PER_ROLE,
                    help="역할당 목표 개수")
    args = ap.parse_args()

    # 색인을 먼저 갱신한다 — 손으로 받아 넣었을 수 있다
    subprocess.run([sys.executable, str(Path(__file__).parent / "audio_library.py")],
                   capture_output=True)

    have = Counter()
    if INDEX.exists():
        for x in json.loads(INDEX.read_text(encoding="utf-8")):
            if Path(x["path"]).exists():
                have[x["role"]] += 1

    print(f"음원 라이브러리 — 총 {sum(have.values())}개 (목표: 역할당 {args.target}개)\n")
    print("역할          가진 것  더 필요  쓰이는 자리")
    gaps = []
    for role, (where, query) in WANT.items():
        n = have.get(role, 0)
        need = max(args.target - n, 0)
        bar = "■" * min(n, 10) + "·" * min(need, 10)
        print(f"{role:11s} {n:5d}개 {need:5d}개  {bar}  {where}")
        if need:
            gaps.append({"role": role, "need": need, "query": query,
                         "where": where, "links": links(role, query)})

    if not gaps:
        print("\n✅ 모든 역할이 충분합니다.")
        return

    OUT.mkdir(exist_ok=True)
    dest = OUT / "음원_장바구니.json"
    dest.write_text(json.dumps(gaps, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n■ 이 링크를 열고 ⬇만 누르세요 (부족한 순)")
    for g in sorted(gaps, key=lambda x: -x["need"]):
        print(f"\n   [{g['role']}] {g['need']}개 — {g['where']}")
        for url in g["links"]:
            print(f"      {url}")
    print(f"\n받은 파일은 여기에 넣어주세요:")
    print(f"   ~/Music/Artlist/sfx/   (효과음)")
    print(f"   ~/Music/Artlist/bgm/   (배경음악)")
    print(f"넣고 나서 다시 실행하면 색인까지 끝납니다.\n   장바구니: {dest.name}")


if __name__ == "__main__":
    main()
