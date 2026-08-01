"""챕터(좌상단 소주제) 위치를 기준 챕터 하나에 맞춰 전부 정렬한다.

저자가 캡컷에서 **첫 챕터 하나만** 원하는 자리로 옮겨두면, 그 좌측 끝·윗변을
읽어 나머지 챕터를 같은 자리에 붙인다. 좌표를 코드에 박아두지 않는 이유 —
눈으로 맞추는 건 사람이 빠르고, 그걸 퍼뜨리는 건 코드가 빠르다.

폭·좌표 계산은 전부 `capcut_text`가 한다. 여기서 다시 추정하지 않는다
(260726: 배치와 검증이 따로 추정하다 19개 중 16개가 화면 밖으로 잘렸다).

Usage:
    python3 helpers/align_chapters.py <프로젝트명> [--anchor "하이라이트"]
    python3 helpers/align_chapters.py <프로젝트명> --left -0.94   # 좌측 끝 직접 지정
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import capcut_text as ct

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
CHAP_SIZE = 5.0
LEFT_PX = 64                # 왼쪽 여백 — "왼쪽에서 조금 간격을 두고" (저자 260726)
TOP_PX = 56                 # 위쪽 여백
SAFE_MARGIN_PX = 48         # 오른쪽으로 넘치는지 판단할 때 쓰는 최소 여백


def collect(d: dict) -> list[tuple[dict, dict, str]]:
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    out = []
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if t and t.get("font_size") == CHAP_SIZE:
                out.append((s, t, json.loads(t["content"])["text"]))
    out.sort(key=lambda r: r[0]["target_timerange"]["start"])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--anchor", default=None, help="기준 챕터 텍스트(부분일치)")
    ap.add_argument("--left", type=float, default=None,
                    help="좌측 끝을 캡컷 x단위로 직접 지정 (기준 챕터 대신)")
    args = ap.parse_args()

    if subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    if not info.exists():
        sys.exit(f"프로젝트 없음: {info}")

    d = json.loads(info.read_text(encoding="utf-8"))
    chaps = collect(d)
    if not chaps:
        sys.exit("챕터를 찾지 못했습니다 (font_size 5.0)")

    def wh(mat: dict, text: str) -> tuple[float, float]:
        w, h, _ = ct.measure(text, CHAP_SIZE, mat.get("letter_spacing", 0.0))
        return w, h

    # ── 기준 여백을 정한다 ───────────────────────────────
    if args.anchor:      # 캡컷에서 직접 옮겨둔 챕터가 있으면 그 자리를 따른다
        a_seg, a_mat, a_text = next(c for c in chaps if args.anchor in c[2])
        aw, ah = wh(a_mat, a_text)
        left_px, top_px = ct.box_px(a_seg["clip"]["transform"]["x"],
                                    a_seg["clip"]["transform"]["y"], aw, ah)
        src = f"기준 챕터 {a_text.splitlines()[0]!r}"
    else:
        left_px, top_px = LEFT_PX, TOP_PX
        src = "기본 여백"
    if args.left is not None:
        left_px = ct.x_to_px(args.left)

    if left_px < SAFE_MARGIN_PX:
        print(f"⚠️ 좌측 여백이 {left_px:.0f}px으로 너무 좁아 {SAFE_MARGIN_PX}px로 당깁니다")
        left_px = SAFE_MARGIN_PX

    print(f"{src} → 왼쪽 여백 {left_px:.0f}px / 위쪽 여백 {top_px:.0f}px\n")

    print("좌측끝  우측끝  화면밖  텍스트")
    clipped = 0
    for seg, mat, text in chaps:
        w, h = wh(mat, text)
        seg["clip"]["transform"]["x"] = round(ct.px_to_x(left_px + w / 2), 4)
        seg["clip"]["transform"]["y"] = round(ct.px_to_y(top_px + h / 2), 4)
        r = left_px + w
        over = r > ct.CANVAS_W - SAFE_MARGIN_PX
        clipped += over
        print(f"{left_px:6.0f} {r:7.0f}  {'❌' if over else '  '}     "
              f"{text.splitlines()[0][:34]}")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 챕터 {len(chaps)}개 정렬 → {args.project}")
    if clipped:
        print(f"⚠️ {clipped}개가 오른쪽으로 넘칩니다 — 문구를 줄이세요")
    print(f"   백업: draft_info.json.bak_{stamp}")


if __name__ == "__main__":
    main()
