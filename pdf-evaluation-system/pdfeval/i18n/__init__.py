"""外国語版の調査票（厚生労働省「外国語版の職業性ストレス簡易調査票」）の言語と文言画像。

文言は pdfeval/i18n/<言語>.json、印刷用の画像は pdfeval/i18n/img/<言語>/ にある
（画像は tools/build_i18n_images.py で作成）。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent


@lru_cache(maxsize=None)
def languages() -> dict[str, dict]:
    """使える言語：{コード: データ}（画像がそろっているものだけ）。"""
    out = {}
    for path in sorted(HERE.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if (HERE / "img" / data["lang"] / "item_D2.png").exists():
            out[data["lang"]] = data
    return out


def resolve(value: str) -> str:
    """名簿の「言語」欄の値を言語コードにする（空欄・日本語は "ja"）。わからなければ ValueError。"""
    v = (value or "").strip()
    if v in ("", "ja", "日本語", "Japanese", "にほんご"):
        return "ja"
    low = v.lower()
    for code, d in languages().items():
        names = {code, d["name_ja"], d["name_ja"].removesuffix("語"), d["native"].lower()}
        if low in {n.lower() for n in names}:
            return code
    extra = {"english": "en", "chinese": "zh", "vietnamese": "vi", "tagalog": "tl", "filipino": "tl",
             "nepali": "ne", "persian": "fa", "farsi": "fa", "portuguese": "pt", "myanmar": "my",
             "burmese": "my", "spanish": "es", "indonesian": "id", "フィリピン語": "tl", "ビルマ語": "my"}
    if low in extra and extra[low] in languages():
        return extra[low]
    raise ValueError(f"言語「{v}」は使えません。使える言語：日本語（空欄）、"
                     + "、".join(d["name_ja"] for d in languages().values()))


def image(lang: str, key: str) -> Path:
    return HERE / "img" / lang / f"{key}.png"


def name_ja(lang: str) -> str:
    return "日本語" if lang == "ja" else languages()[lang]["name_ja"]
