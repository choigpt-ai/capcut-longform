"""롱폼 마감 한 번에 — 순서대로 돌리고 마지막에 검증한다.

도구가 아홉 개로 늘었고 **순서가 중요하다.** 자막을 다시 끊기 전에 효과음을
깔면 어긋나고, 점프컷을 낸 뒤 소제목을 다시 이어붙이지 않으면 구멍이 난다.
그 순서를 사람이 기억하지 않도록 여기 박아둔다.

    1. 자막 문장 단위로 다시 끊기      resplit_subs
    2. 자막 겹침 정리                 tidy_subs
    3. 무음 점프컷                    auto_jumpcut     ← 타임라인이 바뀐다
    4. 맞장구·군말 컷                 filler_cut       ← 타임라인이 바뀐다
    5. 자막 겹침 재정리                tidy_subs
    6. 소제목 연속 표시 + 좌측 정렬     (내장) + align_chapters
    7. 효과음·BGM                    place_audio
    8. 줌                            place_zoom
    9. 인포그래픽                     apply_infographics (기준 클립 있을 때만)
   10. 자막 최종 정리                 tidy_subs
   11. 편집안 세우기                  plan_edit   ← 모델이 전사본 읽고 판단
   12. 편집안 적용                    apply_plan  ← 자막손질·곁가지컷·이미지
   13. 없는 이미지 만들기              gen_images  ← 사진=gpt-image-1 / 카드=HTML렌더
   14. 만든 이미지 배치                apply_plan --no-cut

기준은 `config/edit_style.md`와 `config/rhythm_channel.yaml`이다.

Usage:
    python3 helpers/finish_longform.py <프로젝트명>
    python3 helpers/finish_longform.py <프로젝트명> --from 7:47 --skip zoom,infographic
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
ROOT_OUT = HERE.parent / "output"


def run(script: str, *args: str) -> bool:
    r = subprocess.run([sys.executable, str(HERE / script), *args],
                       capture_output=True, text=True)
    out = (r.stdout or "").strip().splitlines()
    for line in out[-6:]:
        print(f"     {line}")
    if r.returncode != 0:
        print(f"     ⚠️ {script} 실패: {(r.stderr or '').strip().splitlines()[-1:]}")
    return r.returncode == 0


def chapters_continuous(project: str) -> None:
    """소제목이 다음 소제목까지 이어지게 하고 색보정을 전 구간으로."""
    info = DRAFT_ROOT / project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    end = d["duration"] / 1e6
    ch = sorted(((s["target_timerange"]["start"] / 1e6, s)
                 for tr in d["tracks"] for s in tr.get("segments", [])
                 if tmap.get(s.get("material_id"), {}).get("font_size") == 5.0),
                key=lambda r: r[0])
    for i, (st, s) in enumerate(ch):
        nxt = ch[i + 1][0] if i + 1 < len(ch) else end
        s["target_timerange"]["duration"] = int(max(nxt - st, 1) * 1e6)
    for tr in d["tracks"]:
        if tr.get("type") == "adjust":
            for s in tr["segments"]:
                s["target_timerange"] = {"start": 0, "duration": int(end * 1e6)}
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"     소제목 {len(ch)}개 연속 표시 · 색보정 0~{end/60:.1f}분")


def verify(project: str) -> None:
    import re
    import statistics as st
    d = json.loads((DRAFT_ROOT / project / "draft_info.json").read_text(encoding="utf-8"))
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    vm = {v["id"]: v for v in d["materials"]["videos"]}
    am = {a["id"]: a for a in d["materials"].get("audios", [])}
    total = d["duration"] / 1e6

    def texts(size):
        return sorted((s["target_timerange"]["start"] / 1e6,
                       (s["target_timerange"]["start"] + s["target_timerange"]["duration"]) / 1e6,
                       json.loads(tmap[s["material_id"]]["content"])["text"])
                      for tr in d["tracks"] for s in tr.get("segments", [])
                      if tmap.get(s.get("material_id"), {}).get("font_size") == size)

    subs, chaps = texts(7.0), texts(5.0)
    END = re.compile(r"(습니다|입니다|거든요|잖아요|네요|죠|어요|아요|에요|예요|요|한다|된다|다)$")
    ok = sum(1 for _, _, t in subs
             if re.search(r"[.?!~]$", t) or END.search(t.rstrip(".?!~").split()[-1]))
    ov = sum(1 for a, b in zip(subs, subs[1:]) if b[0] < a[1] - 0.02)
    snd = [s for tr in d["tracks"] for s in tr.get("segments", []) if s.get("material_id") in am]
    ph = [s for tr in d["tracks"] for s in tr.get("segments", [])
          if s.get("material_id") in vm and vm[s["material_id"]].get("type") == "photo"]
    zoom = sum(1 for tr in d["tracks"] for s in tr.get("segments", [])
               for c in (s.get("common_keyframes") or [])
               if "SCALE" in str(c.get("property_type", "")).upper())
    chap_sfx = sum(1 for st, _, _ in chaps[1:]
                   if any(abs(s["target_timerange"]["start"] / 1e6 - st) < 1.6 for s in snd))

    # 기준: config/edit_style.md
    def line(name, val, target, unit=""):
        good = target[0] <= val <= target[1]
        print(f"  {'✅' if good else '⚠️ '} {name:16s} {val:6.1f}{unit}  "
              f"(기준 {target[0]}~{target[1]}{unit})")

    print(f"\n{'='*54}\n검증 — {project} · {total/60:.1f}분\n{'='*54}")
    line("자막 밀도", len(subs) / (total / 60), (28, 42), "/분")
    line("자막 평균 길이", st.mean([len(t) for _, _, t in subs]), (13, 18), "자")
    line("문장끝 비율", ok / len(subs) * 100, (40, 100), "%")
    line("효과음 밀도", len(snd) / (total / 60), (3.5, 5.5), "/분")
    line("소제목 간격", total / max(len(chaps), 1), (30, 60), "초")
    line("이미지 밀도", len(ph) / (total / 60), (1.5, 4.0), "/분")
    print(f"  {'✅' if ov == 0 else '⚠️ '} {'자막 겹침':16s} {ov:6d}건  (기준 0건)")
    print(f"  {'✅' if chap_sfx == len(chaps)-1 else '⚠️ '} {'소제목 효과음':16s} "
          f"{chap_sfx:6d}/{len(chaps)-1}곳")
    print(f"     줌 {zoom}개 · 자막 {len(subs)} · 소제목 {len(chaps)} · 이미지 {len(ph)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--from", dest="t_from", default="0",
                    help="자막 재분할·점프컷을 이 시각부터 (손편집 구간 보호)")
    ap.add_argument("--skip", default="", help="건너뛸 단계 쉼표로 (jumpcut,filler,zoom,infographic)")
    args = ap.parse_args()

    if subprocess.run(["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")
    if not (DRAFT_ROOT / args.project / "draft_info.json").exists():
        sys.exit(f"프로젝트 없음: {args.project}")
    skip = {x.strip() for x in args.skip.split(",") if x.strip()}
    P = args.project

    steps = [
        ("1. 자막 문장 단위", lambda: run("resplit_subs.py", P, "--from", args.t_from), "subs"),
        ("2. 자막 겹침 정리", lambda: run("tidy_subs.py", P), "subs"),
        ("3. 무음 점프컷", lambda: run("auto_jumpcut.py", P, "--from", args.t_from), "jumpcut"),
        ("4. 맞장구·군말 컷", lambda: run("filler_cut.py", P), "filler"),
        ("5. 자막 겹침 재정리", lambda: run("tidy_subs.py", P), "subs"),
        ("6. 소제목 연속·정렬", lambda: (chapters_continuous(P),
                                    run("align_chapters.py", P))[1], "chapters"),
        ("7. 효과음·BGM", lambda: run("place_audio.py", P), "audio"),
        ("8. 줌", lambda: run("place_zoom.py", P), "zoom"),
        ("9. 인포그래픽", lambda: run("apply_infographics.py", P), "infographic"),
        # 효과음·줌이 세그먼트를 건드린 뒤 겹침이 생길 수 있다 — 마지막에 한 번 더
        ("10. 자막 최종 정리", lambda: run("tidy_subs.py", P), "subs"),
        # 사람 판단이던 것 — 모델이 전사본을 읽고 정한다
        ("11. 편집안 세우기", lambda: run("plan_edit.py", P), "plan"),
        ("12. 편집안 적용", lambda: run("apply_plan.py", P), "plan"),
        # 라이브러리에 없던 이미지를 만들고(사진=생성/카드=렌더) 다시 배치한다
        ("13. 없는 이미지 만들기", lambda: run("gen_images.py", P), "image"),
        ("14. 만든 이미지 배치", lambda: run("apply_plan.py", P, "--no-cut"), "image"),
        ("15. 자막 재정리", lambda: run("tidy_subs.py", P), "subs"),
    ]
    for label, fn, tag in steps:
        if tag in skip:
            print(f"\n▸ {label} — 건너뜀")
            continue
        print(f"\n▸ {label}")
        fn()

    verify(P)
    gen = ROOT_OUT / f"{P}_생성목록.json"
    if gen.exists():
        import json as _j
        n = len(_j.loads(gen.read_text(encoding="utf-8")))
        print(f"\n만들어야 할 이미지 {n}건 → output/{gen.name}")
        print("  (세션에서 이미지 생성 도구로 채우면 자동 배치됩니다)")


if __name__ == "__main__":
    main()
