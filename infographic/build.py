"""인포그래픽 렌더 + 품질게이트.

HTML(+tokens.css) → 1920x1080 PNG → 자동 검수 10항목.
Canvas/JS 금지, HTML+CSS+인라인 SVG만 (스크린샷 선명도·인쇄 친화).

품질게이트는 "세는 규칙"이다. 복잡도 알고리즘은 인포그래픽에서 사람 판단과
상관이 낮다는 연구 결과(Savoias)를 반영해, 요소 개수·글자 수·색 종류를
직접 세어 상한을 건다.

Usage:
    python3 infographic/build.py <input.html> [-o out.png] [--check-only]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
PLAYWRIGHT_PY = (Path.home() / "Desktop/Claude Code/03.콘텐츠자동화/"
                 "18.강의자료제작자동화/.venv/bin/python")

# 허용 색 — 3색 + 알파 파생만
ALLOWED_HEX = {"#000000", "#ffffff", "#d0fe18", "#000", "#fff"}

# 레이아웃별 블록 수 허용 범위 — layouts.yaml과 함께 자란다
LAYOUT_BLOCKS = {
    "binary-comparison": (2, 2),     # A vs B
    "stat-anchor": (0, 3),           # 숫자 하나 + 보조 최대 2
    "funnel": (3, 4),
    "hierarchical-layers": (3, 4),
    "linear-progression": (3, 5),
    "hub-spoke": (4, 7),             # 중심 1 + 위성 3~6
    "comparison-matrix": (0, 6),
    "bento-grid": (3, 6),
    "dense-modules": (6, 7),         # 의도적 고밀도 (구체 숫자 필수)
}

CAPS = {
    "blocks": (3, 6),        # 기본값 — 레이아웃 미선언 시
    "total_chars": 180,      # 텍스트 총 글자 수
    "title_chars": 18,
    "line_chars": 22,        # 블록당 설명 1줄
    "accent_uses": 2,        # 라임 강조 요소
    "font_sizes": 4,         # 폰트 크기 종류
    "min_font_px": 28,
}


def render(html: Path, out: Path) -> None:
    script = f'''
import asyncio
from playwright.async_api import async_playwright
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={{"width":1920,"height":1080}},
                              device_scale_factor=2)
        await pg.goto("file://{html.resolve()}")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path="{out.resolve()}")
        await b.close()
asyncio.run(main())
'''
    r = subprocess.run([str(PLAYWRIGHT_PY), "-c", script],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"렌더 실패:\n{r.stderr[-600:]}")


def qc(html_text: str) -> list[str]:
    """10항목 자동 검수. 위반 목록을 돌려준다 (빈 리스트 = 통과)."""
    fails: list[str] = []
    body = re.sub(r"<style.*?</style>|<script.*?</script>", "", html_text,
                  flags=re.S)
    texts = [t.strip() for t in re.findall(r">([^<>]+)<", body) if t.strip()]
    total = sum(len(t) for t in texts)

    # 1) 색 — 3색+알파 파생만
    hexes = {h.lower() for h in re.findall(r"#[0-9a-fA-F]{3,6}", html_text)}
    bad = hexes - ALLOWED_HEX
    if bad:
        fails.append(f"허용 외 색 사용: {sorted(bad)}")

    # 2) 라임 면 위 글자는 검정
    if re.search(r"background:\s*var\(--accent\)(?![^}]*--on-accent)"
                 r"[^}]*color:\s*var\(--ink\)", html_text):
        fails.append("라임 배경 위에 흰색 글자 (대비 1.2:1 — 판독 불가)")

    # 3) 최소 폰트
    px = [int(m) for m in re.findall(r"font-size:\s*(\d+)px", html_text)]
    if px and min(px) < CAPS["min_font_px"]:
        fails.append(f"최소 폰트 {min(px)}px < {CAPS['min_font_px']}px")

    # 4) 폰트 크기 종류
    if len(set(px)) > CAPS["font_sizes"]:
        fails.append(f"폰트 크기 {len(set(px))}종 > {CAPS['font_sizes']}종 (위계 붕괴)")

    # 5) 총 글자 수
    if total > CAPS["total_chars"]:
        fails.append(f"총 글자 {total}자 > {CAPS['total_chars']}자 (3~5초 판독 불가)")

    # 6) 블록 수 — 레이아웃별 허용 범위 (layout: <id> 주석으로 선언)
    blocks = len(re.findall(r'class="[^"]*\bcard\b', body))
    m = re.search(r"layout:\s*([a-z-]+)", html_text)
    layout = m.group(1) if m else ""
    lo, hi = LAYOUT_BLOCKS.get(layout, CAPS["blocks"])
    if blocks and not (lo <= blocks <= hi):
        fails.append(f"블록 {blocks}개 (레이아웃 '{layout or '기본'}' 허용 {lo}~{hi})")

    # 7) 라임 강조 개수
    acc = len(re.findall(r"is-accent|is-solid|<em>", body))
    if acc > CAPS["accent_uses"]:
        fails.append(f"라임 강조 {acc}개 > {CAPS['accent_uses']}개 (앵커 소실)")

    # 8) 절대좌표 금지
    if re.search(r"position:\s*absolute", html_text):
        fails.append("절대좌표 사용 — Flexbox/Grid만 허용")

    # 9) 래스터 아이콘 금지
    if re.search(r"<img[^>]+\.(png|jpg|jpeg)", html_text, re.I):
        fails.append("래스터 이미지 — 1080p에서 뭉갬. 인라인 SVG를 쓸 것")

    # 10) 안전영역 (stage 클래스 사용 여부)
    if 'class="stage"' not in html_text:
        fails.append("stage 컨테이너 없음 — 안전영역(상96/하140) 미적용")

    return fails


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("html", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--check-only", action="store_true")
    args = ap.parse_args()

    text = args.html.read_text(encoding="utf-8")
    fails = qc(text)

    print("=== 품질게이트 ===")
    if fails:
        for f in fails:
            print(f"  ❌ {f}")
    else:
        print("  ✅ 10항목 통과")

    if args.check_only:
        sys.exit(1 if fails else 0)

    out = args.out or args.html.with_suffix(".png")
    render(args.html, out)
    print(f"\n렌더 완료: {out}")
    print("→ Read 툴로 PNG를 직접 보고 글자 깨짐·잘림을 육안 확인할 것")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
