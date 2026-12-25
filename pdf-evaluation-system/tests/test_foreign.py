"""外国語版（厚生労働省の公式訳）の調査票：作成・読取・名簿の言語欄。"""
import random
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sample"))

from pdfeval import layout as L  # noqa: E402
from pdfeval.forms import Person, make_forms, parse_qr, qr_payload, read_roster  # noqa: E402
from pdfeval.i18n import languages, resolve  # noqa: E402
from pdfeval.omr import DPI, PX, read_page  # noqa: E402
from pdfeval.questionnaire import ALL_ITEMS  # noqa: E402
from simulate_scan import hand_circle  # noqa: E402

LANGS = ["en", "zh", "vi", "tl", "ne", "fa", "pt", "my", "es", "id"]


def check_mark(draw, cx, cy, rng):
    """チェック（✔）を書いた風（インドネシア語版の説明は「チェックを付ける」）。"""
    s = rng.uniform(2.2, 3.0) * PX
    cx += rng.uniform(-0.8, 0.8) * PX
    draw.line([(cx - s, cy), (cx - s * 0.3, cy + s * 0.7), (cx + s * 1.1, cy - s * 0.9)],
              fill=rng.randint(10, 60), width=rng.randint(3, 5))


def render(person: Person) -> list[Image.Image]:
    with tempfile.TemporaryDirectory() as tmp:
        pdf = make_forms([person], Path(tmp))[0]
        doc = pdfium.PdfDocument(str(pdf))
        pages = [doc[i].render(scale=DPI / 72, grayscale=True).to_pil().convert("L") for i in range(len(doc))]
        doc.close()
    return pages


class ForeignFormTest(unittest.TestCase):
    def test_all_languages_complete(self):
        self.assertEqual(sorted(languages()), sorted(LANGS))
        for code, d in languages().items():
            img = ROOT / "pdfeval" / "i18n" / "img" / code
            self.assertEqual(len(list(img.glob("*.png"))), 81, code)
            if d.get("render") == "text":
                self.assertEqual([len(d["items"][s]) for s in "ABCD"], [17, 29, 9, 2], code)
                self.assertTrue(all(len(o) == 4 for o in d["options"].values()), code)

    def test_qr_carries_language(self):
        self.assertEqual(parse_qr(qr_payload("E1", 2, "C", "vi")), ("E1", 2, "C", "vi"))
        # 日本語版の従来のQRはそのまま読める
        self.assertEqual(parse_qr("SC57;E1;1;M"), ("E1", 1, "M", "ja"))
        self.assertEqual(parse_qr("SC57;E1;1"), ("E1", 1, "C", "ja"))

    def test_roster_language_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "名簿.csv"
            p.write_text("ID,氏名,所属,言語\nE1,山田,営業,\nE2,Nguyen,製造,ベトナム語\nE3,Silva,製造,Portuguese\n"
                         "E4,Ali,製造,fa\n", encoding="utf-8-sig")
            self.assertEqual([x.lang for x in read_roster(p)], ["ja", "vi", "pt", "fa"])
            p.write_text("ID,氏名,所属,言語\nE1,山田,営業,クリンゴン語\n", encoding="utf-8-sig")
            with self.assertRaises(ValueError):
                read_roster(p)
            # 「名簿を開く」で「言語」の列が自動で足される（文字コードはそのまま）
            from pdfeval.forms import ensure_language_column
            p.write_bytes("ID,氏名,所属\r\nE1,山田,営業\r\n".encode("cp932"))
            self.assertTrue(ensure_language_column(p))
            self.assertEqual(p.read_bytes().decode("cp932"), "ID,氏名,所属,言語\r\nE1,山田,営業,\r\n")
            self.assertFalse(ensure_language_column(p))
        self.assertEqual(resolve("ネパール"), "ne")
        self.assertEqual(resolve("日本語"), "ja")

    def test_read_every_language(self):
        """全10言語：3ページとも手書きの○（インドネシア語はチェック）で記入し、57項目すべて正しく読めること。"""
        for i, code in enumerate(LANGS):
            with self.subTest(lang=code):
                rng = random.Random(i)
                pages = render(Person(f"F{i:02d}", "Test", "製造", code))
                self.assertEqual(len(pages), len(L.LAYOUT_FOREIGN))
                mark = check_mark if code == "id" else hand_circle
                truth, got = {}, {}
                for pno, (img, layout_page) in enumerate(zip(pages, L.LAYOUT_FOREIGN), start=1):
                    draw = ImageDraw.Draw(img)
                    for row in layout_page.rows:
                        k = rng.randint(1, 4)
                        truth[row.item] = k
                        mark(draw, L.FOREIGN.option_center_x(k) * PX, (row.y + row.h / 2) * PX, rng)
                    img = img.rotate(rng.uniform(-1.2, 1.2), resample=Image.BICUBIC, fillcolor=255)
                    if pno == 2:
                        img = img.rotate(180)          # 逆さに置いてスキャン
                    r = read_page(np.array(img), pno, {})
                    self.assertEqual(r.error, "")
                    self.assertEqual((r.person_id, r.form_page, r.lang), (f"F{i:02d}", pno, code))
                    got.update({x.item: x.answer for x in r.items})
                self.assertEqual(sorted(got), sorted(ALL_ITEMS))
                self.assertEqual(got, truth)

    def test_mixed_roster_end_to_end(self):
        """日本語版と外国語版が混ざった名簿：調査票作成 → 記入・スキャン → 読取 → 結果通知書。"""
        import json
        from pdfeval.main import build_outputs, cmd_forms, read_inbox, _roster
        cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "名簿.csv").write_text("ID,氏名,所属,言語\nE0001,山田 太郎,営業部,\nE0101,Nguyen Van A,製造部,ベトナム語\n",
                                         encoding="utf-8-sig")
            self.assertEqual(cmd_forms(base, cfg, False), 0)
            pdf = base / cfg["forms_dir"] / "調査票_全員分.pdf"
            doc = pdfium.PdfDocument(str(pdf))
            pages = [doc[i].render(scale=DPI / 72, grayscale=True).to_pil().convert("L") for i in range(len(doc))]
            doc.close()
            self.assertEqual(len(pages), 2 + 3)
            from simulate_scan import fill_bubble
            rng = random.Random(3)
            layouts = [(L.LAYOUT[0], L.JA, fill_bubble), (L.LAYOUT[1], L.JA, fill_bubble)] + \
                      [(p, L.FOREIGN, hand_circle) for p in L.LAYOUT_FOREIGN]
            scans = []
            for img, (lp, geo, mark) in zip(pages, layouts):
                d = ImageDraw.Draw(img)
                for row in lp.rows:
                    mark(d, geo.option_center_x(rng.randint(1, 4)) * PX, (row.y + row.h / 2) * PX, rng)
                scans.append(img)
            (base / cfg["input_dir"]).mkdir()
            scans[0].save(base / cfg["input_dir"] / "scan.pdf", save_all=True, append_images=scans[1:], resolution=DPI)
            roster = _roster(base, cfg)
            self.assertEqual(read_inbox(base, cfg, roster), 0)
            build_outputs(base, cfg, roster)
            out = base / cfg["output_dir"]
            for pid in ("E0001", "E0101"):
                folder = next(out.glob(f"{pid}_*"))
                self.assertTrue(list(folder.glob("結果通知書_*.pdf")), pid)
            self.assertEqual(len(list(next(out.glob("E0101_*")).glob("調査票スキャン_*枚目.pdf"))), 3)


if __name__ == "__main__":
    unittest.main()
