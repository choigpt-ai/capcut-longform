"""캡컷 텍스트 계측 — 좌표·글자폭을 한 곳에서만 계산한다.

260726 사고: 배치 스크립트와 검증 스크립트가 각자 글자폭을 추정하다가
실제의 56% 크기로 계산했고, 긴 챕터일수록 중심이 왼쪽으로 밀려 19개 중
16개가 화면 밖으로 잘렸다. 계측이 두 군데 있으면 반드시 어긋난다 —
그래서 여기 하나만 둔다.

캡컷 좌표계
    x: -1(왼쪽) … +1(오른쪽)   px = 960 + x*960
    y: +1(위)   … -1(아래)     px = 540 - y*540
    transform 은 글상자의 **중심**이다. 좌측 끝을 맞추려면 폭을 알아야 한다.

글자 크기
    font_size 1 → 11.3px (1920x1080 기준). 캡컷이 실제로 렌더한 화면에서
    역산했다 — 서로 다른 크기 두 개(챕터 5.0 / 자막 7.0)로 따로 풀어
    11.10과 11.50이 나왔고 그 평균이다.
    ⚠️ 이 값을 눈대중으로 고치지 말 것. 260726에 9.6으로 잘못 잡아
    챕터 19개 중 16개가 화면 밖으로 잘렸다. 바꿔야 한다면 캡컷이 렌더한
    실제 화면에서 다시 역산한다.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

CAPCUT_DATA = Path.home() / "Library/Containers/com.lemon.lvoverseas/Data"
FONT_SUB = CAPCUT_DATA / "Library/Fonts/GmarketSansBold.otf"

CANVAS_W, CANVAS_H = 1920, 1080
PX_PER_SIZE = 11.3          # font_size 1당 픽셀 — 캡컷 실제 렌더에서 역산


@lru_cache(maxsize=8)
def _font(px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_SUB), px)


def font_px(font_size: float) -> int:
    return int(round(font_size * PX_PER_SIZE))


def measure(text: str, font_size: float, letter_spacing: float = 0.0
            ) -> tuple[float, float, float]:
    """(폭px, 높이px, 줄높이px). letter_spacing은 em 비율이다(글자당 절대값 아님)."""
    f = _font(font_px(font_size))
    track = letter_spacing * font_px(font_size)
    lines = text.split("\n")
    w = max(f.getlength(l) + track * max(len(l) - 1, 0) for l in lines)
    asc, desc = f.getmetrics()
    return w, (asc + desc) * len(lines), float(asc + desc)


def x_to_px(x: float) -> float:
    return CANVAS_W / 2 + x * (CANVAS_W / 2)


def px_to_x(px: float) -> float:
    return (px - CANVAS_W / 2) / (CANVAS_W / 2)


def y_to_px(y: float) -> float:
    return CANVAS_H / 2 - y * (CANVAS_H / 2)


def px_to_y(px: float) -> float:
    return (CANVAS_H / 2 - px) / (CANVAS_H / 2)


def box_px(x: float, y: float, w: float, h: float) -> tuple[float, float]:
    """중심 좌표(캡컷 단위) → 글상자 좌상단 픽셀."""
    return x_to_px(x) - w / 2, y_to_px(y) - h / 2
