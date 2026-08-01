"""효과음·BGM 배치 — ep1에서 뽑은 리듬 문법대로 찍는다.

감으로 찍지 않는다. `config/rhythm_channel.yaml`이 문법이고, 이 스크립트는
그 문법을 자막(발화 시각)에 적용할 뿐이다. 규칙을 바꾸려면 yaml을 고친다.

흐름
    자막 전체 → 트리거 후보 탐지 → 점수(가중치 + 앞 침묵) → 밀도·간격 제약
    안에서 상위만 채택 → 캡컷 오디오 트랙으로 기록

⚠️ 기존에 넣어둔 효과음·BGM 트랙은 지우고 새로 깐다 (제자리 수정, 자동 백업).

Usage:
    python3 helpers/place_audio.py <프로젝트명> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import yaml

DRAFT_ROOT = Path.home() / "Movies/CapCut/User Data/Projects/com.lveditor.draft"
REF = DRAFT_ROOT / "260627(토)ep1.바이브코딩으로 AI 자동화/draft_info.json"
RHYTHM = Path(__file__).resolve().parents[1] / "config/rhythm_channel.yaml"

SUB_SIZE, CHAP_SIZE = 7.0, 5.0
AUTO_SFX, AUTO_BGM = "auto-sfx", "auto-bgm"   # 내가 깐 트랙 이름표
LIBRARY = Path(__file__).resolve().parents[1] / "config/audio_library.json"


def nid() -> str:
    h = lambda n: "".join(random.choices("0123456789abcdef", k=n))
    return f"{h(8)}-{h(4)}-{h(4)}-{h(4)}-{h(12)}"


def read_texts(d: dict, size: float) -> list[tuple[float, float, str]]:
    tmap = {t["id"]: t for t in d["materials"]["texts"]}
    out = []
    for tr in d["tracks"]:
        for s in tr.get("segments", []):
            t = tmap.get(s.get("material_id"))
            if t and t.get("font_size") == size:
                r = s["target_timerange"]
                out.append((r["start"] / 1e6, (r["start"] + r["duration"]) / 1e6,
                            json.loads(t["content"])["text"]))
    out.sort()
    return out


def find_candidates(subs, chaps, overlays, g) -> list[dict]:
    """자막을 훑어 '여기서 소리가 나면 자연스럽다'는 자리를 모은다."""
    sil_bonus = g["density"]["silence_bonus"]
    cands = []

    for i, (st, en, text) in enumerate(subs):
        gap = (subs[i + 1][0] - en) if i + 1 < len(subs) else 2.0
        bonus = sil_bonus * min(gap, 2.0)
        for tg in g["triggers"]:
            if tg.get("on_overlay"):
                continue                       # 오버레이 트리거는 따로 처리
            hit = (any(p in text for p in tg.get("patterns", []))
                   or (tg.get("regex") and re.search(tg["regex"], text)))
            if hit:
                # ep1처럼 말이 끝나는 지점에 붙인다
                cands.append({"t": en, "trigger": tg["id"], "sound": tg["sound"],
                              "role": tg.get("role", ""),
                              "dur": tg["dur"], "volume": tg["volume"],
                              "score": tg["weight"] + bonus,
                              "cluster": tg.get("cluster", False), "structural": False,
                              "why": f"{tg['label']} ←…{text[-12:]}"})

    # 챕터 시작 = 가장 확실한 전환 자리
    tr = next(t for t in g["triggers"] if t["id"] == "transition")
    for st, _, text in chaps[1:]:
        cands.append({"t": st - 0.3, "trigger": "transition", "sound": tr["sound"],
                      "dur": tr["dur"], "volume": tr["volume"],
                      "score": tr["weight"] + 20, "cluster": False, "structural": True,
                      "why": f"챕터 시작 → {text.splitlines()[0][:22]}"})

    # 인포그래픽·포인트텍스트가 뜨는 순간 = 자료 등장음
    rv = next((t for t in g["triggers"] if t.get("on_overlay")), None)
    if rv:
        for t0 in overlays:
            cands.append({"t": t0, "trigger": "reveal", "sound": rv["sound"],
                          "dur": rv["dur"], "volume": rv["volume"],
                          "score": rv["weight"] + 20, "cluster": False,
                          "structural": True, "why": "자료 등장"})
    return cands


def select(cands: list[dict], minutes: float, g) -> list[dict]:
    """밀도·간격 제약 안에서 점수 높은 것만 남긴다.

    종류별 상한(max_share)을 함께 건다 — 없으면 이 영상처럼 특정 단어가 잦은
    소재에서 한 소리가 도배된다. 챕터 시작·자료 등장 같은 **구조적 자리**는
    빠지면 안 되므로 상한을 적용하지 않는다.
    """
    target = round(g["density"]["sfx_per_min"] * minutes)
    min_gap = g["density"]["min_gap_sec"]
    cl_gap = g["density"]["cluster_gap_sec"]
    cap = {t["id"]: round(t["max_share"] * target)
           for t in g["triggers"] if "max_share" in t}

    kept: list[dict] = []
    used: dict[str, int] = {}
    for c in sorted(cands, key=lambda c: -c["score"]):
        if len(kept) >= target:
            break
        if not c["structural"] and used.get(c["trigger"], 0) >= cap.get(
                c["trigger"], target):
            continue
        # 같은 열거 연타끼리는 바짝 붙어도 된다 (ep1 실측)
        need = lambda o: cl_gap if (c["cluster"] and o["cluster"]
                                    and c["trigger"] == o["trigger"]) else min_gap
        if all(abs(c["t"] - o["t"]) >= need(o) for o in kept):
            kept.append(c)
            if not c["structural"]:            # 구조적 자리는 쿼터 밖이다
                used[c["trigger"]] = used.get(c["trigger"], 0) + 1
    kept.sort(key=lambda c: c["t"])
    return kept


def load_library() -> dict[str, list[dict]]:
    """받아둔 음원을 역할별로. ep1 12종만 돌려쓰면 회차가 쌓일수록 뻔해진다."""
    if not LIBRARY.exists():
        return {}
    out: dict[str, list[dict]] = {}
    for x in json.loads(LIBRARY.read_text(encoding="utf-8")):
        if Path(x["path"]).exists():
            out.setdefault(x["role"], []).append(x)
    return out


def place_bgm(chaps, g, total: float) -> list[dict]:
    out = []
    for rule in g["bgm"]:
        at = rule["at"]
        if at == "highlight":
            out.append({"t": 0.0, "music": rule["music"], "dur": rule["dur"],
                        "volume": rule["volume"], "why": "오프닝"})
        elif at in ("every_n_chapters", "chapter_start"):
            for i, (st, _, text) in enumerate(chaps):
                if i and i % rule["n"] == 0:
                    out.append({"t": st, "music": rule["music"], "dur": rule["dur"],
                                "volume": rule["volume"],
                                "why": f"챕터 {text.splitlines()[0][:18]}"})
    out.sort(key=lambda b: b["t"])
    return [b for b in out if b["t"] + b["dur"] < total]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("--dry-run", action="store_true", help="쓰지 않고 배치안만 출력")
    ap.add_argument("--force", action="store_true",
                    help="손으로 깔아둔 소리가 이미 충분해도 덧깐다")
    args = ap.parse_args()

    if not args.dry_run and subprocess.run(
            ["pgrep", "-x", "CapCut"], capture_output=True).returncode == 0:
        sys.exit("⚠️ CapCut 실행 중 — 완전히 종료(⌘Q) 후 다시 실행하세요.")

    info = DRAFT_ROOT / args.project / "draft_info.json"
    d = json.loads(info.read_text(encoding="utf-8"))
    ref = json.loads(REF.read_text(encoding="utf-8"))
    g = yaml.safe_load(RHYTHM.read_text(encoding="utf-8"))

    total = d["duration"] / 1e6
    subs = read_texts(d, SUB_SIZE)
    chaps = read_texts(d, CHAP_SIZE)

    # 인포그래픽·포인트텍스트 등장 시각 (render_index로 구분해둔 오버레이)
    overlays = sorted({s["target_timerange"]["start"] / 1e6
                       for tr in d["tracks"] for s in tr.get("segments", [])
                       if s.get("render_index") in (14500, 16000)})

    # 이미 손으로 깔아둔 소리가 목표 밀도에 닿아 있으면 덧깔지 않는다.
    # (내가 만든 auto-* 트랙은 어차피 지우고 새로 까니 세지 않는다)
    manual = sum(len(tr.get("segments", [])) for tr in d["tracks"]
                 if tr.get("type") == "audio" and tr.get("name") not in (AUTO_SFX, AUTO_BGM))
    if manual and manual / (total / 60) >= g["density"]["sfx_per_min"] * 0.8 \
            and not args.force:
        print(f"손으로 깔아둔 효과음 {manual}개 "
              f"({manual/(total/60):.1f}개/분) — 이미 충분해서 건드리지 않습니다.")
        print("  덧깔려면 --force")
        return

    cands = find_candidates(subs, chaps, overlays, g)
    sfx = select(cands, total / 60, g)

    # ── 소제목 전환은 한 가지 소리로 못박는다 ──────────
    cs = g.get("chapter_sfx")
    if cs:
        r = cs["clear_radius"]
        starts = [st for st, _, _ in chaps[1:]]
        sfx = [c for c in sfx if all(abs(c["t"] - st) > r for st in starts)]
        for st, _, text in chaps[1:]:
            sfx.append({"t": max(st - cs["lead"], 0), "trigger": "chapter",
                        "sound": cs["sound"], "dur": cs["dur"],
                        "volume": cs["volume"], "structural": True,
                        "why": f"소제목 전환 → {text.splitlines()[0][:20]}"})
        sfx.sort(key=lambda c: c["t"])
    bgm = place_bgm(chaps, g, total)

    from collections import Counter
    print(f"영상 {total/60:.1f}분 · 자막 {len(subs)}개 · 챕터 {len(chaps)}개 "
          f"· 오버레이 {len(overlays)}개")
    print(f"후보 {len(cands)}개 → 채택 {len(sfx)}개 "
          f"({len(sfx)/(total/60):.1f}개/분, 목표 {g['density']['sfx_per_min']})")
    print(f"  종류별: {dict(Counter(c['trigger'] for c in sfx))}")
    print(f"BGM {len(bgm)}개 (짧은 스팅)\n")
    for c in sfx[:14]:
        print(f"  {int(c['t']//60):2d}:{int(c['t']%60):02d}  {c['trigger']:11s} {c['why']}")
    print(f"  … 외 {max(len(sfx)-14,0)}개")

    plan = RHYTHM.parent.parent / "output/audio_plan.json"
    plan.write_text(json.dumps({"sfx": sfx, "bgm": bgm}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    print(f"\n배치안 저장: output/audio_plan.json (몰아보기 클립 재료)")
    if args.dry_run:
        return

    # ── 내가 깐 트랙만 지운다 ─────────────────────────
    # ⚠️ 예전엔 "ep1 소재를 쓴 트랙"으로 판별했는데, 저자가 직접 넣은 소리
    #    (UI提示·Pop Whoosh 등)가 섞이면 그 트랙을 못 알아봐서 지우지 못하고
    #    새 효과음이 위에 겹쳐 쌓였다 (260801: 밀도가 10.3/분까지 튀었다).
    #    → 내가 만든 트랙에 이름표를 달고, 그 이름표만 보고 지운다.
    #      저자가 손으로 넣은 소리는 건드리지 않는다.
    keep_tracks, dropped = [], 0
    for tr in d["tracks"]:
        if tr.get("type") == "audio" and tr.get("name") in (AUTO_SFX, AUTO_BGM):
            dropped += len(tr.get("segments", []))
            continue
        keep_tracks.append(tr)
    d["tracks"] = keep_tracks
    print(f"\n기존 효과음·BGM {dropped}개 제거")

    ref_aud = {}
    for a in ref["materials"].get("audios", []):
        ref_aud.setdefault(a.get("name"), a)
    ref_seg = next(s for tr in ref["tracks"] if tr.get("type") == "audio"
                   for s in tr.get("segments", []))

    def make(t: float, dur: float, name: str, vol: float):
        src = ref_aud.get(name)
        if src is None:
            return None
        mat = json.loads(json.dumps(src))
        mat["id"] = nid()
        d["materials"]["audios"].append(mat)
        seg = json.loads(json.dumps(ref_seg))
        seg.update(id=nid(), material_id=mat["id"], volume=vol,
                   target_timerange={"start": int(t * 1e6), "duration": int(dur * 1e6)},
                   source_timerange={"start": 0, "duration": int(dur * 1e6)})
        seg["extra_material_refs"] = []
        return seg

    for items, key in ((sfx, "sound"), (bgm, "music")):
        segs = [s for s in (make(c["t"], c["dur"], c.get("sound") or c["music"],
                                 c["volume"], c.get("role", "")) for c in items) if s]
        if segs:
            d["tracks"].append({"attribute": 0, "flag": 0, "id": nid(),
                                "is_default_name": False,
                                "name": AUTO_SFX if key == "sound" else AUTO_BGM,
                                "segments": segs, "type": "audio"})
        print(f"{key}: {len(segs)}개 배치")

    stamp = datetime.now().strftime("%y%m%d_%H%M%S")
    shutil.copy2(info, info.with_suffix(f".json.bak_{stamp}"))
    info.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    print(f"\n✅ 저장: {args.project}  (백업 .bak_{stamp})")


if __name__ == "__main__":
    main()
