"""Windows（および Mac/Linux）向けの操作画面。

    pythonw -m pdfeval.gui        （Windows では「ストレスチェック起動.bat」から起動）

名簿・設定・inbox・output は、このプログラムのフォルダ（pdfeval の1つ上）に置く。
"""
from __future__ import annotations

import logging
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from . import __version__
from . import main as core

BASE = Path(__file__).resolve().parent.parent
CONFIG = BASE / "config.json"
TITLE = "ストレスチェック集計システム"


def open_path(path: Path) -> None:
    """ファイルやフォルダを、そのパソコンの標準のアプリで開く。"""
    path = Path(path)
    if not path.exists():
        messagebox.showwarning(TITLE, f"見つかりません：\n{path}")
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as e:
        messagebox.showerror(TITLE, f"開けませんでした：\n{path}\n\n{e}")


class _QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q

    def emit(self, record: logging.LogRecord) -> None:
        self.q.put(self.format(record))


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title(f"{TITLE}  v{__version__}")
        root.geometry("820x720")
        root.minsize(760, 640)
        self._setup_fonts()
        self._ensure_files()

        self.logq: queue.Queue = queue.Queue()
        self.doneq: queue.Queue = queue.Queue()     # 裏の処理の結果（画面の操作は必ず画面側のスレッドで行う）
        handler = _QueueHandler(self.logq)
        handler.setFormatter(logging.Formatter("%(message)s"))
        (BASE / "logs").mkdir(exist_ok=True)
        file_handler = logging.FileHandler(BASE / "logs" / "pdfeval.log", encoding="utf-8")
        file_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logging.basicConfig(level=logging.INFO, handlers=[handler, file_handler], force=True)

        pad = {"padx": 10, "pady": 4}
        top = ttk.Frame(root)
        top.pack(fill="x", **pad)
        ttk.Label(top, text=TITLE, style="Title.TLabel").pack(anchor="w")
        ttk.Label(top, text=f"フォルダ：{BASE}", style="Small.TLabel", wraplength=780).pack(anchor="w")

        body = ttk.Frame(root)
        body.pack(fill="x", **pad)
        groups = [
            ("毎回の作業", [
                ("① スキャンを選んで取り込み、読み取る", self.import_and_run),
                ("② inbox のスキャンを読み取って集計する", self.run),
                ("③ 要確認の人を確認する", self.todo),
                ("④ 集団分析（A4・1枚）を作る", self.group),
            ]),
            ("準備・設定", [
                ("名簿を開く（Excel など）", self.open_roster),
                ("名簿から調査票（印刷用PDF）を作る", self.forms),
                ("設定を変更する（相談先・会社名・所属など）", self.settings),
                ("動作確認（サンプルで試す）", self.demo),
            ]),
            ("フォルダ", [
                ("inbox（スキャンの置き場所）を開く", lambda: self._open_dir("inbox")),
                ("output（結果）を開く", lambda: self._open_dir("output")),
            ]),
        ]
        self.buttons: list[ttk.Button] = []
        for label, items in groups:          # 枠ごとに縦に並べ、ボタンは2列（文字が切れないように）
            frame = ttk.LabelFrame(body, text=label, padding=8)
            frame.pack(fill="x", pady=4)
            frame.columnconfigure(0, weight=1, uniform="b")
            frame.columnconfigure(1, weight=1, uniform="b")
            for i, (text, cmd) in enumerate(items):
                b = ttk.Button(frame, text=text, command=cmd)
                b.grid(row=i // 2, column=i % 2, sticky="ew", padx=4, pady=3, ipady=3)
                self.buttons.append(b)

        ttk.Label(root, text="処理の記録", style="Small.TLabel").pack(anchor="w", padx=14)
        self.log = tk.Text(root, height=10, wrap="word", state="disabled", relief="solid", borderwidth=1)
        self.log.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self.status = ttk.Label(root, text="準備ができています。", style="Small.TLabel")
        self.status.pack(anchor="w", padx=14, pady=(0, 8))
        root.after(150, self._drain_log)

    # ---------- 共通 ----------
    def _setup_fonts(self) -> None:
        families = set(tkfont.families())
        family = next((f for f in ("Meiryo UI", "Yu Gothic UI", "Hiragino Sans", "Noto Sans CJK JP")
                       if f in families), None)
        if family:
            for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
                tkfont.nametofont(name).configure(family=family, size=10)
        style = ttk.Style()
        style.configure("Title.TLabel", font=(family or "TkDefaultFont", 15, "bold"))
        style.configure("Small.TLabel", foreground="#555555")

    def _ensure_files(self) -> None:
        """名簿・inbox がなければ用意する（設定は同梱の config.json を使う）。"""
        if not (BASE / "名簿.csv").exists():
            shutil.copy(BASE / "sample" / "名簿.csv", BASE / "名簿.csv")
        (BASE / "inbox").mkdir(exist_ok=True)

    def _cfg(self) -> dict:
        return core.load_config(CONFIG)

    def _write(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _drain_log(self) -> None:
        while not self.logq.empty():
            self._write(self.logq.get())
        while not self.doneq.empty():
            self._finish(*self.doneq.get())
        self.root.after(150, self._drain_log)

    def _busy(self, busy: bool, text: str = "") -> None:
        for b in self.buttons:
            b.state(["disabled"] if busy else ["!disabled"])
        self.status.configure(text=text or ("処理中です…" if busy else "準備ができています。"))
        self.root.configure(cursor="watch" if busy else "")

    def _task(self, title: str, work, done=None) -> None:
        """時間のかかる処理を裏で実行し、終わったら done(結果) を画面側で呼ぶ。"""
        self._busy(True, f"{title}を実行しています…")
        self._write(f"―― {title} ――")

        def target():
            try:
                result, error = work(), None
            except SystemExit as e:          # 名簿の誤りなどは SystemExit で知らせてくる
                result, error = None, str(e)
            except Exception as e:           # 想定外の失敗も画面に出す
                logging.getLogger("pdfeval").exception("エラー")
                result, error = None, f"{type(e).__name__}: {e}"
            self.doneq.put((title, result, error, done))

        threading.Thread(target=target, daemon=True).start()

    def _finish(self, title, result, error, done) -> None:
        self._busy(False)
        if error:
            self._write(f"【エラー】{error}")
            messagebox.showerror(TITLE, f"{title}でエラーが出ました。\n\n{error}")
        elif done:
            done(result)

    def _open_dir(self, name: str) -> None:
        (BASE / name).mkdir(exist_ok=True)
        open_path(BASE / name)

    # ---------- 毎回の作業 ----------
    def import_and_run(self) -> None:
        files = filedialog.askopenfilenames(
            title="取り込むスキャン（PDF）を選んでください（複数選べます）",
            filetypes=[("PDF", "*.pdf"), ("すべてのファイル", "*.*")])
        if not files:
            return
        (BASE / "inbox").mkdir(exist_ok=True)
        for f in files:
            shutil.copy(f, BASE / "inbox" / Path(f).name)
        self._write(f"{len(files)}件のファイルを inbox に取り込みました。")
        self.run()

    def run(self) -> None:
        inbox = BASE / "inbox"
        has_pdf = inbox.exists() and any(p.suffix.lower() == ".pdf" for p in inbox.iterdir())
        if not has_pdf:
            if (BASE / "output").exists():
                if not messagebox.askyesno(TITLE, "inbox に新しいスキャンはありません。\n"
                                                  "これまでの回答で、集計だけやり直しますか？"):
                    return
            else:
                if messagebox.askyesno(TITLE, "inbox にスキャンがありません。\nファイルを選んで取り込みますか？"):
                    self.import_and_run()
                return

        def work():
            return core.cmd_run(BASE, self._cfg())

        def done(status):
            open_path(BASE / "output")
            todo = self._todo_list()
            msg = "読み取り・集計が終わりました。" if status == 0 else \
                "一部のファイルを読み取れませんでした（output\\_読取不可 を確認してください）。"
            if todo:
                msg += f"\n\n要確認の人が {len(todo)} 名います。「③ 要確認の人を確認する」で直してください。"
            messagebox.showinfo(TITLE, msg)

        self._task("読み取り・集計", work, done)

    def _todo_list(self) -> list[tuple[str, Path, list[str]]]:
        """回答確認.xlsx に未確定の項目が残っている人：(表示名, フォルダ, 未確定の項目)。"""
        from .organizer import load_answer_sheet
        output = BASE / "output"
        out = []
        if not output.exists():
            return out
        for folder in sorted(p for p in output.iterdir() if p.is_dir() and not p.name.startswith("_")):
            pid, _, name = folder.name.partition("_")
            sheet = load_answer_sheet(folder, core.Person(pid, name))
            if sheet and sheet.unresolved:
                out.append((f"{pid} {name}", folder, sheet.unresolved))
        return out

    def todo(self) -> None:
        people = self._todo_list()
        unreadable = sorted((BASE / "output" / "_読取不可").glob("*.pdf"))
        if not people and not unreadable:
            messagebox.showinfo(TITLE, "要確認の人はいません。")
            return
        win = tk.Toplevel(self.root)
        win.title("要確認の人")
        win.geometry("640x420")
        ttk.Label(win, text="読み取りに自信がない回答が残っている人です。選んで「開く」を押すと、"
                            "回答確認.xlsx と調査票のスキャンが開きます。", wraplength=600).pack(anchor="w", padx=10, pady=8)
        lb = tk.Listbox(win, height=12)
        lb.pack(fill="both", expand=True, padx=10)
        entries: list[tuple[str, Path]] = []
        for label, folder, items in people:
            lb.insert("end", f"{label}（{len(items)}件：{', '.join(items[:6])}{' …' if len(items) > 6 else ''}）")
            entries.append(("person", folder))
        for f in unreadable:
            lb.insert("end", f"読取不可のページ：{f.name}")
            entries.append(("page", f))
        ttk.Label(win, text="直し方：黄色の行の「回答」を 1〜4 に直し、「状態」を「確認済」にして上書き保存 → "
                            "「② inbox のスキャンを読み取って集計する」で集計し直します。",
                  wraplength=600, style="Small.TLabel").pack(anchor="w", padx=10, pady=6)

        def open_selected():
            sel = lb.curselection()
            if not sel:
                return
            kind, path = entries[sel[0]]
            if kind == "page":
                open_path(path)
                return
            open_path(path / "回答確認.xlsx")
            for scan in sorted(path.glob("調査票スキャン_*.pdf")):
                open_path(scan)

        bar = ttk.Frame(win)
        bar.pack(fill="x", padx=10, pady=8)
        ttk.Button(bar, text="開く", command=open_selected).pack(side="left")
        ttk.Button(bar, text="閉じる", command=win.destroy).pack(side="right")
        lb.bind("<Double-Button-1>", lambda e: open_selected())

    def group(self) -> None:
        if not (BASE / "output").exists():
            messagebox.showinfo(TITLE, "まだ集計した結果がありません。先にスキャンを読み取ってください。")
            return

        def work():
            cfg = self._cfg()
            core.build_outputs(BASE, cfg, core._roster(BASE, cfg))
            return BASE / "output" / "集団分析結果_A4.pdf"

        def done(path):
            open_path(path)
            messagebox.showinfo(TITLE, "集団分析（A4・1枚）を作成しました。\n"
                                       "output フォルダの「集団分析結果_A4.pdf」です。\n\n"
                                       "・結果が確定した人だけで集計しています\n"
                                       "・人数が少ない所属は、個人が特定されないよう数値を表示していません")

        self._task("集団分析", work, done)

    # ---------- 準備・設定 ----------
    def open_roster(self) -> None:
        try:
            from .forms import ensure_language_column
            ensure_language_column(BASE / "名簿.csv")
        except Exception:
            pass
        messagebox.showinfo(TITLE, "名簿.csv を開きます。\n・1行目は「ID,氏名,所属」のままにしてください\n"
                                   "・外国人の方は、右端の「言語」の欄に ベトナム語・英語 などと入れると\n"
                                   "　外国語版（厚生労働省の公式訳）の調査票になります（日本人の方は空欄）\n"
                                   "・Excel で保存するときは「CSV」形式のまま上書き保存してください")
        open_path(BASE / "名簿.csv")

    def forms(self) -> None:
        def work():
            return core.cmd_forms(BASE, self._cfg(), False)

        def done(_):
            open_path(BASE / "調査票")
            messagebox.showinfo(TITLE, "調査票を作成しました。\n等倍・片面で印刷してください（「用紙に合わせる」はオフ）。")

        self._task("調査票の作成", work, done)

    def demo(self) -> None:
        d = BASE / "動作確認_結果"

        def work():
            shutil.rmtree(d, ignore_errors=True)
            (d / "sample").mkdir(parents=True)
            for dest in (d / "名簿.csv", d / "sample" / "名簿.csv"):
                shutil.copy(BASE / "sample" / "名簿.csv", dest)
            cfg = self._cfg()
            core.cmd_forms(d, cfg, False)
            sys.path.insert(0, str(BASE / "sample"))
            import simulate_scan
            simulate_scan.ROOT = d
            simulate_scan.main()
            core.cmd_run(d, cfg)
            return d / "output"

        def done(out):
            open_path(out)
            messagebox.showinfo(TITLE, "動作確認が完了しました（架空の4名分）。\n\n"
                                       "・結果通知書_印刷用_全員分.pdf … 本人に渡すA4の結果\n"
                                       "・ストレスチェック集計.xlsx … 集計と円グラフ\n"
                                       "・集団分析結果_A4.pdf … 集団分析（4名のため注意書きが出ます）\n"
                                       "・鈴木一郎さんは、わざと「2つ塗った」「記入もれ」を入れてあるため要確認になります"
                                       "（正常な動作です）\n\n結果は「動作確認_結果」フォルダにあり、本番のデータには影響しません。")

        self._task("動作確認", work, done)

    def settings(self) -> None:
        self.settings_window = SettingsWindow(self)


class SettingsWindow:
    """相談先・会社名などの設定と、集団分析での所属のまとめ方を変更する画面。"""

    def __init__(self, app: App):
        from .settings import list_settings
        self.app = app
        cfg = app._cfg()
        win = self.win = tk.Toplevel(app.root)
        win.title("設定を変更する")
        win.geometry("820x640")

        bar = ttk.Frame(win, padding=8)          # ボタンは下に固定（入力欄と重ならない）
        bar.pack(side="bottom", fill="x")
        ttk.Button(bar, text="閉じる", command=win.destroy).pack(side="right", padx=4)
        ttk.Button(bar, text="保存する", command=self.save).pack(side="right", padx=4)
        ttk.Button(bar, text="結果通知書の見本を見る", command=self.preview).pack(side="right", padx=4)
        ttk.Separator(win).pack(side="bottom", fill="x")

        canvas = tk.Canvas(win, highlightthickness=0)
        scroll = ttk.Scrollbar(win, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, padding=12)
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

        ttk.Label(inner, text="結果通知書・集団分析に載る内容", style="Title.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.vars: dict[str, tuple[tk.StringVar, str]] = {}
        row = 1
        for key, label, current, hint in list_settings(cfg):
            if key.startswith("judgment_chart/") and "判定図" not in getattr(self, "_judge_header", ""):
                self._judge_header = "判定図"
                ttk.Separator(inner).grid(row=row, column=0, columnspan=2, sticky="ew", pady=8)
                row += 1
                ttk.Label(inner, text="仕事のストレス判定図の全国平均値・係数（厚生労働省のマニュアルの値。"
                                      "入れると判定図に全国平均と健康リスクが出ます）",
                          wraplength=760, style="Small.TLabel").grid(row=row, column=0, columnspan=2, sticky="w")
                row += 1
            ttk.Label(inner, text=label).grid(row=row, column=0, sticky="nw", padx=(0, 8), pady=(4, 0))
            var = tk.StringVar(value=current)
            ttk.Entry(inner, textvariable=var, width=60).grid(row=row, column=1, sticky="w", pady=(4, 0))
            self.vars[key] = (var, current)
            row += 1
            ttk.Label(inner, text=hint, style="Small.TLabel", wraplength=520).grid(row=row, column=1, sticky="w")
            row += 1

        ttk.Separator(inner).grid(row=row, column=0, columnspan=2, sticky="ew", pady=10)
        row += 1
        ttk.Label(inner, text="集団分析での所属のまとめ方", style="Title.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="w")
        row += 1
        ttk.Label(inner, text="名簿の所属を、集団分析でどの名前で集計するかを決めます。空欄ならそのまま。"
                              "ほかの所属と同じ名前にすると合わせて集計します（例：「訪問看護」「リハビリ」→「医療部」）。"
                              "人数が少ない所属は数値が出ないので、まとめると分析結果を出せます。",
                  wraplength=760, style="Small.TLabel").grid(row=row, column=0, columnspan=2, sticky="w")
        row += 1
        self.group_vars: dict[str, tuple[tk.StringVar, str]] = {}
        try:
            depts = self._depts(cfg)
        except SystemExit as e:
            depts = []
            ttk.Label(inner, text=f"名簿を読めません：{e}", foreground="#C00000").grid(
                row=row, column=0, columnspan=2, sticky="w")
            row += 1
        for dept, count, mapped in depts:
            ttk.Label(inner, text=f"{dept}（{count}名）→").grid(row=row, column=0, sticky="w", pady=2)
            cur = "" if mapped == dept else mapped
            var = tk.StringVar(value=cur)
            ttk.Entry(inner, textvariable=var, width=40).grid(row=row, column=1, sticky="w", pady=2)
            self.group_vars[dept] = (var, cur)
            row += 1


    @staticmethod
    def _depts(cfg: dict) -> list[tuple[str, int, str]]:
        from collections import Counter

        from .settings import group_of
        counts = Counter((p.dept or "").strip() for p in core._roster(BASE, cfg).values())
        return [(d, n, group_of(d, cfg)) for d, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if d]

    def save(self, quiet: bool = False) -> bool:
        from .settings import set_group, set_setting
        changed, errors = 0, []
        for key, (var, old) in self.vars.items():
            if var.get().strip() != old.strip():
                try:
                    set_setting(CONFIG, key, var.get())
                    self.vars[key] = (var, var.get())
                    changed += 1
                except ValueError as e:
                    errors.append(str(e))
        for dept, (var, old) in self.group_vars.items():
            if var.get().strip() != old.strip():
                set_group(CONFIG, dept, var.get())
                self.group_vars[dept] = (var, var.get())
                changed += 1
        if errors:
            messagebox.showerror(TITLE, "保存できなかった項目があります。\n\n" + "\n".join(errors), parent=self.win)
            return False
        if not quiet:
            messagebox.showinfo(TITLE, f"{changed}項目を保存しました。\n"
                                       "これから作る書類に反映されます。作成済みの書類は、集計し直すと作り直されます。"
                                if changed else "変更はありません。", parent=self.win)
        return True

    def preview(self) -> None:
        if not self.save(quiet=True):
            return
        core.cmd_preview(BASE, self.app._cfg())
        open_path(BASE / "見本_結果通知書.pdf")


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
