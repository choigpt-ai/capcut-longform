"""없는 이미지를 만든다 — 사진은 생성하고, 인포그래픽은 렌더한다.

`apply_plan.py`가 라이브러리에서 못 찾은 것들(`_생성목록.json`)을 채운다.
둘은 만드는 방법이 달라야 한다.

    photo / logo   → **gpt-image-2** (종량제, low 1536x1024 · 15초 · 출력토큰 158)
    infographic    → **HTML → PNG 렌더** (공짜·즉시·정확)

■ 모델 선택 (260801 실측)
   Higgsfield nano_banana_pro는 2크레딧/장 + 구독 구조라 뺐다.
   OpenAI는 종량제. 계정에 gpt-image-1 / 1.5 / 2 가 다 있는데 **2가 가장 좋고
   가장 싸다** — 같은 프롬프트에서 화질이 확연히 낫고 출력토큰은 158로
   gpt-image-1(400)·1.5(631)보다 적다.

■ ⚠️ 정정: "AI는 한글이 깨진다"는 내 주장은 gpt-image-2에서 틀렸다 (260801)
   한글 카드를 직접 뽑아보니 글자가 하나도 안 깨지고 라임 형광펜까지 정확했다.
   그럼에도 인포그래픽 기본값을 HTML 렌더로 두는 이유는 **다른 데** 있다.
   · 공짜다 (카드 한 장에 1,372 출력토큰이 든다)
   · 같은 입력에 같은 결과가 나온다 (AI는 매번 달라진다)
   · BI 라임(#d0fe18)과 G마켓산스가 값 그대로 박힌다
   · 1초면 나온다 (생성은 31초)
   → 템플릿으로 표현 못 하는 그림형 카드는 gpt-image-2로 만들면 된다.

Usage:
    python3 helpers/gen_images.py <프로젝트명> [--quality low|medium] [--dry-run]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
GEN_DIR = ROOT / "generated"
CARD_TPL = ROOT / "infographic" / "tokens.css"

MODEL = "gpt-image-2"        # 계정 최신 (2026-04-21). 1/1.5보다 낫고 토큰도 적다
SIZE = "1536x1024"           # 16:9에 가장 가까운 지원 크기
API = "https://api.openai.com/v1/images/generations"

# 사진 프롬프트에 항상 붙이는 꼬리 — 카드 위에 얹혀도 튀지 않게
STYLE_TAIL = ("cinematic lighting, dark background, high detail, "
              "no text, no watermark, no letters")


def openai_key() -> str:
    """환경변수 우선, 없으면 저장소 루트의 .env 한 곳만 본다."""
    if os.environ.get("OPENAI_API_KEY"):
        return os.environ["OPENAI_API_KEY"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("OPENAI_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("OPENAI_API_KEY 가 없습니다 — 환경변수나 .env 에 넣어주세요")


def gen_photo(key: str, prompt: str, dest: Path, quality: str) -> bool:
    body = json.dumps({"model": MODEL, "prompt": f"{prompt}. {STYLE_TAIL}",
                       "size": SIZE, "quality": quality, "n": 1}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=240) as r:
            out = json.loads(r.read())
        dest.write_bytes(base64.b64decode(out["data"][0]["b64_json"]))
        return True
    except Exception as e:                                   # noqa: BLE001
        print(f"     ⚠️ 생성 실패: {type(e).__name__} {str(e)[:120]}")
        return False


CARD_HTML = """<!doctype html><html><head><meta charset="utf-8">
<style>
@font-face{{font-family:GS;src:local("GmarketSansBold")}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:1920px;height:1080px;background:#000;color:#fff;
  font-family:GS,"AppleSDGothicNeo-Bold",sans-serif;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:44px}}
.eyebrow{{font-size:34px;letter-spacing:.42em;color:#8a8a8a}}
.head{{font-size:104px;line-height:1.12;text-align:center}}
.head em{{font-style:normal;background:#d0fe18;color:#000;padding:0 18px;border-radius:8px}}
.sub{{font-size:38px;color:#c9c9c9}}
.row{{display:flex;gap:34px;margin-top:14px}}
.box{{border:2px solid #2b2b2b;border-radius:22px;padding:34px 52px;text-align:center;min-width:330px}}
.box.on{{border-color:#d0fe18;background:#1b2000}}
.box b{{display:block;font-size:46px;margin-bottom:12px}}
.box span{{font-size:30px;color:#a9a9a9}}
</style></head><body>
<div class="eyebrow">{eyebrow}</div>
<div class="head">{head}</div>
{sub}
<div class="row">{boxes}</div>
</body></html>"""


def render_card(card: dict, dest: Path) -> bool:
    """개념 카드를 HTML로 찍는다 — 글자가 정확해야 하므로 AI로 만들지 않는다."""
    head = re.sub(r"\*(.+?)\*", r"<em>\1</em>", card.get("head", ""))
    boxes = "".join(
        f'<div class="box{" on" if b.get("on") else ""}"><b>{b.get("title","")}</b>'
        f'<span>{b.get("desc","")}</span></div>' for b in card.get("boxes", [])[:3])
    html = CARD_HTML.format(
        eyebrow=card.get("eyebrow", ""), head=head,
        sub=f'<div class="sub">{card["sub"]}</div>' if card.get("sub") else "",
        boxes=boxes)
    tmp = dest.with_suffix(".html")
    tmp.write_text(html, encoding="utf-8")
    # Playwright는 이 저장소의 .venv, 없으면 지금 파이썬으로 시도한다
    venv = ROOT / ".venv/bin/python"
    py = venv if venv.exists() else Path(sys.executable)
    code = (f"from playwright.sync_api import sync_playwright\n"
            f"with sync_playwright() as p:\n"
            f"    b=p.chromium.launch(); pg=b.new_page(viewport={{'width':1920,'height':1080}})\n"
            f"    pg.goto('file://{tmp}'); pg.wait_for_timeout(400)\n"
            f"    pg.screenshot(path='{dest}'); b.close()")
    r = subprocess.run([str(py), "-c", code], capture_output=True, text=True)
    tmp.unlink(missing_ok=True)
    if r.returncode != 0:
        print(f"     ⚠️ 렌더 실패: {(r.stderr or '')[-120:]}")
    return r.returncode == 0


def slug(s: str) -> str:
    return re.sub(r"[^가-힣0-9A-Za-z]+", "-", s).strip("-")[:40] or "img"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--quality", default="low", choices=("low", "medium", "high"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    src = OUT / f"{args.project}_생성목록.json"
    if not src.exists():
        print("만들 이미지가 없습니다 (생성목록 파일 없음)")
        return
    items = json.loads(src.read_text(encoding="utf-8"))
    photos = [x for x in items if x.get("kind") in ("photo", "logo")]
    cards = [x for x in items if x.get("kind") == "infographic"]
    won = {"low": 10, "medium": 60, "high": 180}[args.quality]   # gpt-image-2 실측 기준
    print(f"만들 것 {len(items)}건 — 사진·로고 {len(photos)} (생성 약 {len(photos)*won:,}원) "
          f"· 인포그래픽 {len(cards)} (렌더, 무료)")
    if args.dry_run:
        for x in items[:10]:
            print(f"   {x['t']:7.1f}s [{x['kind']:11s}] {x.get('query','')} — {(x.get('prompt') or '')[:50]}")
        return

    GEN_DIR.mkdir(exist_ok=True)
    key = openai_key() if photos else ""
    made = []
    for x in photos:
        dest = GEN_DIR / f"{slug(x.get('query') or x.get('said',''))}.png"
        if dest.exists():
            made.append((x, dest))
            continue
        prompt = x.get("prompt") or f"A photo representing: {x.get('query')}"
        print(f"   생성 {x['t']:6.1f}s  {x.get('query','')[:24]}")
        if gen_photo(key, prompt, dest, args.quality):
            made.append((x, dest))
    for x in cards:
        card = x.get("card") or {"eyebrow": x.get("query", ""),
                                 "head": x.get("query", ""), "boxes": []}
        dest = GEN_DIR / f"card-{slug(x.get('query',''))}.png"
        print(f"   렌더 {x['t']:6.1f}s  {x.get('query','')[:24]}")
        if render_card(card, dest):
            made.append((x, dest))

    done = OUT / f"{args.project}_생성완료.json"
    done.write_text(json.dumps(
        [{"t": x["t"], "path": str(p), "query": x.get("query")} for x, p in made],
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n✅ {len(made)}장 만듦 → {GEN_DIR}\n   배치 목록: {done.name}")


if __name__ == "__main__":
    main()
