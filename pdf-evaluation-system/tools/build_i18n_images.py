"""外国語版の調査票に載せる文言を、印刷用の画像（PNG・400dpi）にする。

ネパール語（デーヴァナーガリー文字）やペルシャ語（右から左に書く）、ミャンマー語は、
PDF作成ライブラリでは正しく組めないため、あらかじめ画像にして同梱する（利用者のパソコンに文字の書体は不要）。

    python tools/build_i18n_images.py [ミャンマー語版の公式PDF]

  ・pdfeval/i18n/<言語>.json の文言を、Noto 書体で組んで pdfeval/i18n/img/<言語>/ に保存
  ・ミャンマー語は公式PDF（文字コードが Zawgyi のため文字として取り出せない）の表の枠ごとに切り抜く
文言の枠の大きさは pdfeval/layout.py の FOREIGN に合わせる。必要なもの：Pillow（raqm 対応）、Noto 書体、pdfplumber。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fontTools.ttLib import TTCollection, TTFont
from PIL import Image, ImageDraw, ImageFont, features

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pdfeval import layout as L  # noqa: E402

DPI = 400
PX = DPI / 25.4
I18N = ROOT / "pdfeval" / "i18n"
NOTO = Path("/usr/share/fonts/truetype/noto")
FONTS = {
    "latin": (NOTO / "NotoSans-Regular.ttf", 0),
    "zh": (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 2),   # 簡体字
    "ne": (NOTO / "NotoSansDevanagari-Regular.ttf", 0),
    "fa": (NOTO / "NotoNaskhArabic-Regular.ttf", 0),
}
# 主の書体にない文字（かっこ・✔・○・日本語の題名など）を描く予備の書体
FALLBACK = [(NOTO / "NotoSans-Regular.ttf", 0), (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), 0),
            (Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"), 0)]
SECTIONS = {"A": 17, "B": 29, "C": 9, "D": 2}
_CMAPS: dict = {}


def _cmap(path: Path, index: int) -> set[int]:
    if (path, index) not in _CMAPS:
        f = TTCollection(str(path)).fonts[index] if path.suffix == ".ttc" else TTFont(str(path))
        _CMAPS[(path, index)] = set(f.getBestCmap())
    return _CMAPS[(path, index)]


def normalize(text: str, lang: str) -> str:
    if lang != "zh":
        text = text.replace("（", "(").replace("）", ")")
    return text.replace("〇", "○")       # 「〇（丸）を付けて」の丸印。書体にある同じ意味の記号に


def boxes(geo: L.Geometry = L.FOREIGN) -> dict[str, tuple[float, float, float, float, int]]:
    """文言の種類ごとの枠：(幅mm, 高さmm, 最大pt, 最小pt, 最大行数)。forms.py も同じ枠に描く。"""
    return {
        "title": (140.0, 9.0, 14.0, 8.0, 2),
        "inst": (174.0, geo.sec_title_h - 1.5, 9.0, 6.0, 3),
        "opt": (geo.opt_w - 1.5, geo.col_head_h - 1.5, 8.0, 5.0, 4),
        "group": (174.0, geo.group_h - 1.2, 8.5, 6.0, 2),
        "item": (geo.text_w, geo.row_h - 1.0, 9.0, 6.0, 2),
    }


def keys() -> list[tuple[str, str]]:
    """(画像のキー, 枠の種類) の一覧。"""
    out = [("title", "title")]
    out += [(f"inst_{s}", "inst") for s in SECTIONS]
    out += [(f"opt_{s}_{k}", "opt") for s in SECTIONS for k in range(1, 5)]
    out += [(f"group_{i}", "group") for i in range(1, 4)]
    out += [(f"item_{s}{n}", "item") for s, c in SECTIONS.items() for n in range(1, c + 1)]
    return out


def text_of(data: dict, key: str) -> str:
    if key == "title":
        return data["title"]
    if key.startswith("inst_"):
        return data["instructions"][key[5:]]
    if key.startswith("opt_"):
        _, s, k = key.split("_")
        return data["options"][s][int(k) - 1]
    if key.startswith("group_"):
        return data["groups"][int(key[6:]) - 1]
    s, n = key[5], int(key[6:])
    return data["items"][s][n - 1]


def _tokens(text: str, lang: str) -> list[str]:
    if lang == "zh":       # 中国語は1字ずつ折り返せる（句読点は前の字にくっつける）
        out = []
        for ch in text:
            if out and ch in "，。、？！；：）」』”》":
                out[-1] += ch
            else:
                out.append(ch)
        return out
    return re.split(r"(?<=[\s\-])", text)       # 空白とハイフンの後で折り返せる


class Chain:
    """主の書体＋予備の書体。文字ごとに、その文字を持つ最初の書体で描く。"""

    def __init__(self, lang: str, size: int):
        path, index = FONTS.get(lang, FONTS["latin"])
        self.specs = [(path, index)] + [f for f in FALLBACK if f != (path, index)]
        self.fonts = [ImageFont.truetype(str(p), size, index=i, layout_engine=ImageFont.Layout.RAQM)
                      for p, i in self.specs]

    def runs(self, text: str) -> list[tuple[str, object]]:
        out: list[list] = []
        for ch in text:
            idx = 0
            if not ch.isspace() and ord(ch) not in _cmap(*self.specs[0]):
                idx = next((k for k, spec in enumerate(self.specs) if ord(ch) in _cmap(*spec)), 0)
            if out and (out[-1][1] == idx or ch.isspace()):
                out[-1][0] += ch
            else:
                out.append([ch, idx])
        return [(t, self.fonts[i]) for t, i in out]

    def length(self, text: str, direction) -> float:
        return sum(f.getlength(t, direction=direction) for t, f in self.runs(text))


def _wrap(text: str, chain: Chain, width_px: float, lang: str, direction: str | None) -> list[str]:
    lines, cur = [], ""
    for tok in _tokens(text, lang):
        trial = cur + tok
        if cur and chain.length(trial.strip(), direction) > width_px:
            lines.append(cur.strip())
            cur = tok
        else:
            cur = trial
    if cur.strip():
        lines.append(cur.strip())
    return lines


def render_text(text: str, lang: str, box, rtl: bool, center: bool = False) -> Image.Image:
    w_mm, h_mm, max_pt, min_pt, max_lines = box
    W, H = int(w_mm * PX), int(h_mm * PX)
    text = normalize(text, lang)
    direction = "rtl" if rtl else None
    pt = max_pt
    while True:
        size = int(pt * DPI / 72)
        chain = Chain(lang, size)
        lines = _wrap(text, chain, W, lang, direction)
        ascent, descent = chain.fonts[0].getmetrics()      # 書体の実寸で行の高さを決める（下が欠けないように）
        line_h = (ascent + descent) * 1.02
        widest = max((chain.length(l, direction) for l in lines), default=0)
        if (len(lines) <= max_lines and len(lines) * line_h <= H and widest <= W) or pt <= min_pt - 2:
            break
        pt -= 0.25
    img = Image.new("LA", (W, H), (0, 0))
    draw = ImageDraw.Draw(img)
    top = (H - len(lines) * line_h) / 2
    for i, line in enumerate(lines):
        y = top + i * line_h
        runs = chain.runs(line)
        lw = chain.length(line, direction)
        if rtl:                     # 右から左へ：最初の部分を右端に置き、順に左へ並べる
            x = (W + lw) / 2 if center else W
            for t, f in runs:
                x -= f.getlength(t, direction=direction)
                draw.text((x, y), t, font=f, fill=(0, 255), direction=direction)
        else:
            x = (W - lw) / 2 if center else 0
            for t, f in runs:
                draw.text((x, y), t, font=f, fill=(0, 255))
                x += f.getlength(t)
    return img


def fit_crop(crop: Image.Image, box, center: bool = False) -> Image.Image:
    """切り抜いた画像（白地に黒）を、余白を詰めて枠に収め、透過PNGにする。"""
    w_mm, h_mm = box[0], box[1]
    W, H = int(w_mm * PX), int(h_mm * PX)
    gray = crop.convert("L")
    ink = gray.point(lambda v: 255 if v < 170 else 0)
    bbox = ink.getbbox()
    out = Image.new("LA", (W, H), (0, 0))
    if not bbox:
        return out
    gray = gray.crop(bbox)
    scale = min(W / gray.width, H / gray.height, 1.0)
    gray = gray.resize((max(1, int(gray.width * scale)), max(1, int(gray.height * scale))), Image.LANCZOS)
    alpha = gray.point(lambda v: 255 - v)
    tile = Image.merge("LA", (Image.new("L", gray.size, 0), alpha))
    out.paste(tile, ((W - gray.width) // 2 if center else 0, (H - gray.height) // 2))
    return out


def build_text_language(path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    lang, rtl = data["lang"], data.get("rtl", False)
    out = I18N / "img" / lang
    out.mkdir(parents=True, exist_ok=True)
    bx = boxes()
    for key, kind in keys():
        render_text(text_of(data, key), lang, bx[kind], rtl, center=(kind == "opt")).save(out / f"{key}.png", optimize=True)
    return len(keys())


def build_myanmar(pdf_path: Path) -> int:
    """ミャンマー語版の公式PDFから、表の枠ごとに文言を切り抜く。"""
    import pdfplumber
    pdf = pdfplumber.open(pdf_path)
    pages = [p.to_image(resolution=DPI).original for p in pdf.pages]
    scale = DPI / 72
    bx = boxes()
    out = I18N / "img" / "my"
    out.mkdir(parents=True, exist_ok=True)

    def crop(pi: int, bbox, inset: float = 1.4) -> Image.Image:
        x0, y0, x1, y1 = bbox
        return pages[pi].crop((int((x0 + inset) * scale), int((y0 + inset) * scale),
                               int((x1 - inset) * scale), int((y1 - inset) * scale)))

    def save(key: str, kind: str, image: Image.Image) -> None:
        fit_crop(image, bx[kind], center=(kind == "opt")).save(out / f"{key}.png", optimize=True)

    def lines_above(pi: int, y_top: float, y_from: float = 0) -> list[tuple[float, float]]:
        """表より上にある文字の行（上端・下端）。"""
        rows = {}
        for ch in pdf.pages[pi].chars:
            if y_from <= ch["top"] < y_top - 1 and ch["text"].strip():
                key = round(ch["top"] / 3)
                lo, hi = rows.get(key, (ch["top"], ch["bottom"]))
                rows[key] = (min(lo, ch["top"]), max(hi, ch["bottom"]))
        merged = []
        for lo, hi in sorted(rows.values()):
            if merged and lo <= merged[-1][1] - 2:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
            else:
                merged.append((lo, hi))
        return merged

    t1, t2 = [p.find_tables() for p in pdf.pages[:2]]
    t3 = pdf.pages[2].find_tables()
    a_tab, b_tab, c_tab, d_tab = t1[0], t2[0], t3[0], t3[1]
    width = pdf.pages[0].width

    # 見出し：1ページ目は「日本語の題名 / ミャンマー語の題名 / Aの説明（2行）」の順
    head = lines_above(0, a_tab.bbox[1])
    save("title", "title", crop(0, (40, head[1][0] - 2, width - 40, head[1][1] + 2), 0))
    save("inst_A", "inst", crop(0, (40, head[2][0] - 2, width - 40, min(head[-1][1] + 2, a_tab.bbox[1] - 2)), 0))
    b_head = lines_above(1, b_tab.bbox[1])
    save("inst_B", "inst", crop(1, (40, b_head[0][0] - 2, width - 40, min(b_head[-1][1] + 2, b_tab.bbox[1] - 2)), 0))
    c_head = lines_above(2, c_tab.bbox[1])
    save("inst_C", "inst", crop(2, (40, c_head[0][0] - 2, width - 40, min(c_head[-1][1] + 2, c_tab.bbox[1] - 2)), 0))
    d_head = lines_above(2, d_tab.bbox[1], c_tab.bbox[3])
    save("inst_D", "inst", crop(2, (40, d_head[0][0] - 2, width - 40, min(d_head[-1][1] + 2, d_tab.bbox[1] - 2)), 0))

    # 選択肢（各表の1行目の右4列）と質問文（2列目）
    for sec, (pi, tab) in {"A": (0, a_tab), "B": (1, b_tab), "C": (2, c_tab), "D": (2, d_tab)}.items():
        header = tab.rows[0].cells
        for k in range(1, 5):
            save(f"opt_{sec}_{k}", "opt", crop(pi, header[1 + k]))
        body = [r for r in tab.rows[1:]]
        if sec == "C":
            # Cの小見出し：1つ目は表の1行目（左2列の結合）、2つ目・3つ目は表の途中の行
            save("group_1", "group", crop(pi, header[0], 2.4))
            groups = [r for r in body if r.cells[1] is None or (r.cells[0] and r.cells[0][2] > header[2][0] - 5)]
            items_rows = [r for r in body if r not in groups]
            for gi, r in enumerate(groups[:2], start=2):
                save(f"group_{gi}", "group", crop(pi, r.cells[0], 2.4))
        else:
            items_rows = body
        assert len(items_rows) == SECTIONS[sec], (sec, len(items_rows))
        for n, r in enumerate(items_rows, start=1):
            save(f"item_{sec}{n}", "item", crop(pi, r.cells[1]))
    return len(keys())


def main() -> None:
    if not features.check("raqm"):
        sys.exit("Pillow が raqm（複雑な文字の組版）に対応していません")
    for path in sorted(I18N.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("render") == "text":
            print(path.stem, build_text_language(path), "枚")
    if len(sys.argv) > 1:
        print("my", build_myanmar(Path(sys.argv[1])), "枚")


if __name__ == "__main__":
    main()
