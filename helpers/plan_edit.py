"""편집 판단을 자동으로 — 검수표를 사람이 채우지 않게.

이전 설계의 잘못: 자막 보충·곁가지 판단을 "사람이 O/X 찍을 후보"로 넘겼다.
그런데 그 셋 중 둘은 **전사본만 읽으면 판단할 수 있는 일**이다. 사람에게
94줄짜리 표를 내미는 건 자동화가 아니다.

그래서 파이프라인 안에서 모델에게 전사본을 주고 판단을 받아온다.

    1. 자막 손질   — "얘"가 뭘 가리키는지 괄호로 밝히기, 약어 풀기, = 요약
    2. 곁가지 컷   — 본론과 무관해 들어내도 되는 구간
    3. 이미지 지시  — 어디에 무슨 그림이 필요한지 + 만들 때 쓸 설명

결과는 `output/<프로젝트>_편집안.json`. 적용은 `apply_plan.py`가 한다.
기준은 `config/edit_style.md`(저자 최종본 전수 분석)를 그대로 물린다.

⚠️ Anthropic API를 쓴다(ANTHROPIC_API_KEY). 자막 120개씩 나눠 부른다.

Usage:
    python3 helpers/plan_edit.py <프로젝트명> [--limit 120] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
MODEL = "claude-sonnet-5"
CHUNK = 120                 # 한 번에 보낼 자막 수
SUB_SIZE = 7.0

SYSTEM = """너는 유튜브 롱폼의 편집 조수다.
저자가 직접 마감한 영상을 전수 분석해 뽑은 기준을 그대로 따른다.

■ 자막 손질 (전체의 약 9%에만 손댄다 — 과하면 지저분해진다)
· 지시대명사가 무엇을 가리키는지 괄호로 밝힌다 → "얘(=AI 에이전트)한테 물어보면 돼"
· 약어는 첫 등장 때만 풀어준다 → "DB(Data Base)"
· 두 개념의 대응은 = 로 요약한다 → "서버 = 종업원"
· 웃음·박수·한숨 등 화면 밖 상황을 적는다 → "(회사 직원분들이 박수 쳐주심) 👏"
· 전사 오류는 바로잡는다 (예: '기덕'→'깃허브', '페블'→'fable')
· 원문의 말투·어미는 절대 바꾸지 않는다. 덧붙이기만 한다.
· 한 자막은 29자를 넘기지 않는다.

■ 곁가지 컷 (본론에서 벗어나 들어내도 흐름이 끊기지 않는 구간)
· 인사말 반복, 장비·촬영 이야기, 딴 길로 샌 잡담, 같은 말 되풀이
· 핵심 설명·수치·비유·질문답변은 절대 자르지 않는다
· 확신이 없으면 자르지 않는다

■ 이미지 지시 (말하는 것을 그대로 보여준다)
· 고유명사(제품·브랜드)가 나오면 그 로고
· 비유를 들면 비유 대상의 실물 사진 (창고·말 안장·인피니티 건틀릿)
· 수치 비교·단계 설명이면 인포그래픽 카드
· kind 는 logo | photo | infographic 중 하나
· query 는 이미지 라이브러리에서 찾을 한국어 키워드 (짧게)
· prompt 는 photo·logo 를 새로 만들 때 쓸 영어 한 문장
  (검정 배경, 텍스트 없이, 사진풍. 한글이나 글자를 넣으라고 하지 말 것)
· kind 가 infographic 이면 prompt 대신 **card** 를 채운다.
  카드는 AI 그림이 아니라 글자로 찍으므로 문구를 정확히 준다.
  head 안에서 강조할 말은 *별표*로 감싼다 (라임 형광펜이 칠해진다).
  boxes 는 2~3개, 마지막에 결론이 오면 on: true

반드시 JSON만 출력한다. 설명·인사 금지."""

SCHEMA = """{
  "subtitle_edits": [{"i": 자막번호, "text": "손질한 자막"}],
  "tangent_cuts":   [{"from_i": 시작자막번호, "to_i": 끝자막번호, "why": "이유 한 구절"}],
  "image_cues":     [{"i": 자막번호, "kind": "logo|photo|infographic",
                      "query": "라이브러리 검색어", "prompt": "사진 만들 때 영어 설명",
                      "card": {"eyebrow": "작은 머리말", "head": "큰 문구 *강조*",
                               "sub": "한 줄 설명",
                               "boxes": [{"title": "이름", "desc": "설명", "on": false}]},
                      "why": "무슨 말에 붙는지"}]
}"""


def api_key() -> str:
    """환경변수 우선, 없으면 저장소 루트의 .env 한 곳만 본다."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return os.environ["ANTHROPIC_API_KEY"]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().startswith("ANTHROPIC_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    sys.exit("ANTHROPIC_API_KEY 가 없습니다 — 환경변수나 .env 에 넣어주세요")


def ask(key: str, subs: list[tuple[int, float, str]]) -> dict:
    lines = "\n".join(f"{i}\t{t:.1f}s\t{x}" for i, t, x in subs)
    msg = (f"자막 목록 (번호, 시각, 내용):\n{lines}\n\n"
           f"위 자막을 보고 아래 형식의 JSON만 출력하라.\n{SCHEMA}")
    body = json.dumps({
        "model": MODEL, "max_tokens": 8000, "system": SYSTEM,
        "messages": [{"role": "user", "content": msg}],
    }).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body,
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        out = json.loads(r.read())
    text = "".join(b.get("text", "") for b in out.get("content", []))
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--limit", type=int, default=0, help="앞에서 N개 자막만 (시험용)")
    ap.add_argument("--dry-run", action="store_true", help="부르지 않고 대상만 센다")
    args = ap.parse_args()

    d = json.loads((DRAFT_ROOT / args.project / "draft_info.json").read_text(encoding="utf-8"))
    tm = {t["id"]: t for t in d["materials"]["texts"]}
    subs = sorted((s["target_timerange"]["start"] / 1e6,
                   json.loads(tm[s["material_id"]]["content"])["text"])
                  for tr in d["tracks"] for s in tr.get("segments", [])
                  if tm.get(s.get("material_id"), {}).get("font_size") == SUB_SIZE)
    items = [(i, t, x) for i, (t, x) in enumerate(subs)]
    if args.limit:
        items = items[:args.limit]
    print(f"자막 {len(items)}개 · {(len(items)+CHUNK-1)//CHUNK}번 나눠 부름 (모델 {MODEL})")
    if args.dry_run:
        return

    key = api_key()
    plan = {"subtitle_edits": [], "tangent_cuts": [], "image_cues": []}
    for k in range(0, len(items), CHUNK):
        part = items[k:k + CHUNK]
        got = ask(key, part)
        for f in plan:
            plan[f] += got.get(f, [])
        print(f"  {part[0][0]}~{part[-1][0]}번 → 자막손질 {len(got.get('subtitle_edits',[]))}"
              f" · 곁가지 {len(got.get('tangent_cuts',[]))}"
              f" · 이미지 {len(got.get('image_cues',[]))}")

    # 시각을 함께 적어둔다 (적용할 때 번호가 밀려도 찾을 수 있게)
    at = {i: t for i, t, _ in items}
    txt = {i: x for i, _, x in items}
    for e in plan["subtitle_edits"]:
        e["t"], e["was"] = at.get(e.get("i")), txt.get(e.get("i"))
    for c in plan["tangent_cuts"]:
        c["t0"], c["t1"] = at.get(c.get("from_i")), at.get(c.get("to_i"))
    for c in plan["image_cues"]:
        c["t"], c["said"] = at.get(c.get("i")), txt.get(c.get("i"))

    OUT.mkdir(exist_ok=True)
    dest = OUT / f"{args.project}_편집안.json"
    dest.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    n = {k: len(v) for k, v in plan.items()}
    print(f"\n자막손질 {n['subtitle_edits']} · 곁가지컷 {n['tangent_cuts']} · "
          f"이미지 {n['image_cues']}\n✅ {dest}")


if __name__ == "__main__":
    main()
