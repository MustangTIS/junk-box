import json
import os
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext

ICON_REGEX = re.compile(
    r'<link\b[^>]*\brel=["\'](?:shortcut\s+)?icon["\'][^>]*>',
    re.IGNORECASE,
)
HEAD_CLOSE_REGEX = re.compile(r"(</head>)", re.IGNORECASE)
EXTS = {".html", ".htm"}
DEFAULT_PROFILE_NAME = "favicon_profile.json"


def calc_relative_href(html_file: Path, target_file: Path) -> str:
    rel = os.path.relpath(target_file, start=html_file.parent)
    return rel.replace("\\", "/")


class FaviconBatchGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Favicon 一括設定ツール（JSONプロファイル対応）")
        self.geometry("780x660")
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # 0. JSONプロファイル操作
        f_prof = tk.LabelFrame(self, text="0. プロファイル（JSON保存・読込 ※Dry-Runは対象外）")
        f_prof.pack(fill="x", **pad)
        self.profile_var = tk.StringVar()
        tk.Entry(f_prof, textvariable=self.profile_var).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        tk.Button(f_prof, text="読込...", command=self.load_profile).pack(side="left", padx=4, pady=6)
        tk.Button(f_prof, text="保存...", command=self.save_profile).pack(side="left", padx=(0, 6), pady=6)

        # 1. 対象ルートフォルダ
        f_root = tk.LabelFrame(self, text="1. 対象サイト・HTMLフォルダ")
        f_root.pack(fill="x", **pad)
        self.root_var = tk.StringVar()
        tk.Entry(f_root, textvariable=self.root_var).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        tk.Button(f_root, text="参照...", command=self.pick_root).pack(side="right", padx=6, pady=6)

        # 2. ファビコン指定
        f_icon = tk.LabelFrame(self, text="2. 挿入するファビコン指定（未設定ページのみ補完）")
        f_icon.pack(fill="x", **pad)

        row1 = tk.Frame(f_icon)
        row1.pack(fill="x", padx=6, pady=3)
        tk.Label(row1, text="href指定:").pack(side="left")
        self.href_var = tk.StringVar(value="/favicon.png")
        tk.Entry(row1, textvariable=self.href_var).pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(row1, text="画像から相対パス計算...", command=self.pick_icon_for_rel).pack(side="right")

        row2 = tk.Frame(f_icon)
        row2.pack(fill="x", padx=6, pady=3)
        tk.Label(row2, text="type属性:").pack(side="left")
        self.type_var = tk.StringVar(value="image/png")
        tk.Entry(row2, textvariable=self.type_var, width=18).pack(side="left", padx=6)

        # Dry-Runはプロファイル保存・読込の対象外
        self.dry_var = tk.BooleanVar(value=True)
        tk.Checkbutton(row2, text="Dry-Run（書き換えずに確認のみ）", variable=self.dry_var).pack(side="left", padx=16)

        self.enc_var = tk.StringVar(value="utf-8")
        tk.Label(row2, text="文字コード:").pack(side="left")
        tk.Entry(row2, textvariable=self.enc_var, width=10).pack(side="left", padx=4)

        # 3. 除外フォルダ
        f_ex = tk.LabelFrame(self, text="3. 除外フォルダ（このフォルダ配下はスキップ）")
        f_ex.pack(fill="both", expand=False, **pad)
        top_ex = tk.Frame(f_ex)
        top_ex.pack(fill="x", padx=6, pady=3)
        tk.Button(top_ex, text="除外フォルダを追加", command=self.add_exclude).pack(side="left")
        tk.Button(top_ex, text="選択を削除", command=self.remove_exclude).pack(side="left", padx=6)

        self.ex_list = tk.Listbox(f_ex, height=4)
        self.ex_list.pack(fill="x", padx=6, pady=(0, 6))

        # 4. 実行ボタン
        btn_row = tk.Frame(self)
        btn_row.pack(fill="x", **pad)
        tk.Button(btn_row, text="スキャン / 実行", command=self.run_process, height=2).pack(fill="x")

        # 5. ログ出力
        f_log = tk.LabelFrame(self, text="処理ログ")
        f_log.pack(fill="both", expand=True, **pad)
        self.log_box = scrolledtext.ScrolledText(f_log, height=11)
        self.log_box.pack(fill="both", expand=True, padx=6, pady=6)

    def log(self, msg: str):
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")

    def _collect_profile_data(self) -> dict:
        # 意図的に dry_run は含めない
        return {
            "version": 1,
            "root_dir": self.root_var.get().strip(),
            "href": self.href_var.get().strip(),
            "type": self.type_var.get().strip(),
            "encoding": self.enc_var.get().strip() or "utf-8",
            "exclude_dirs": list(self.ex_list.get(0, "end")),
        }

    def _apply_profile_data(self, data: dict):
        # 意図的に self.dry_var は変更しない
        if "root_dir" in data and isinstance(data["root_dir"], str):
            self.root_var.set(data["root_dir"])
        if "href" in data and isinstance(data["href"], str):
            self.href_var.set(data["href"])
        if "type" in data and isinstance(data["type"], str):
            self.type_var.set(data["type"])
        if "encoding" in data and isinstance(data["encoding"], str) and data["encoding"].strip():
            self.enc_var.set(data["encoding"].strip())

        self.ex_list.delete(0, "end")
        if "exclude_dirs" in data and isinstance(data["exclude_dirs"], list):
            for d in data["exclude_dirs"]:
                if isinstance(d, str) and d.strip():
                    norm = os.path.normpath(d.strip())
                    if norm not in self.ex_list.get(0, "end"):
                        self.ex_list.insert("end", norm)

    def save_profile(self):
        current = self.profile_var.get().strip()
        initial_dir = str(Path(current).parent) if current else os.getcwd()
        initial_file = Path(current).name if current else DEFAULT_PROFILE_NAME

        file_path = filedialog.asksaveasfilename(
            title="プロファイルJSONを保存",
            initialdir=initial_dir,
            initialfile=initial_file,
            defaultextension=".json",
            filetypes=[("JSONファイル", "*.json"), ("すべて", "*.*")],
        )
        if not file_path:
            return

        payload = self._collect_profile_data()
        try:
            Path(file_path).write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self.profile_var.set(os.path.normpath(file_path))
            self.log(f"[PROFILE-SAVE] {file_path}（Dry-Run状態は未保存）")
        except Exception as e:
            messagebox.showerror("保存エラー", f"プロファイルの保存に失敗しました:\n{e}")

    def load_profile(self):
        current = self.profile_var.get().strip()
        initial_dir = str(Path(current).parent) if current else os.getcwd()

        file_path = filedialog.askopenfilename(
            title="プロファイルJSONを読み込み",
            initialdir=initial_dir,
            filetypes=[("JSONファイル", "*.json"), ("すべて", "*.*")],
        )
        if not file_path:
            return

        try:
            raw = Path(file_path).read_text(encoding="utf-8")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("JSONのルート要素がオブジェクトではありません。")
            self._apply_profile_data(data)
            self.profile_var.set(os.path.normpath(file_path))
            self.log(f"[PROFILE-LOAD] {file_path}（Dry-Run状態は維持）")
        except Exception as e:
            messagebox.showerror("読込エラー", f"プロファイルの読み込みに失敗しました:\n{e}")

    def pick_root(self):
        d = filedialog.askdirectory()
        if d:
            self.root_var.set(os.path.normpath(d))

    def pick_icon_for_rel(self):
        root_str = self.root_var.get().strip()
        if not root_str:
            messagebox.showwarning("注意", "先に「1. 対象サイト・HTMLフォルダ」を指定してください。")
            return
        img_path = filedialog.askopenfilename(
            title="ファビコン画像を選択",
            filetypes=[("画像ファイル", "*.png;*.ico;*.jpg;*.jpeg;*.webp"), ("すべて", "*.*")],
        )
        if not img_path:
            return
        p = Path(img_path)
        ext = p.suffix.lower()
        if ext in (".jpg", ".jpeg"):
            self.type_var.set("image/jpeg")
        elif ext == ".ico":
            self.type_var.set("image/x-icon")
        elif ext == ".webp":
            self.type_var.set("image/webp")
        else:
            self.type_var.set("image/png")

        try:
            rel_root = Path(os.path.relpath(p, start=Path(root_str))).as_posix()
            self.href_var.set("REL:" + rel_root)
            self.log(f"[INFO] 相対パス自動計算モードに設定しました（基準: {rel_root}）")
        except ValueError:
            self.href_var.set(p.as_posix())

    def add_exclude(self):
        d = filedialog.askdirectory()
        if d:
            norm = os.path.normpath(d)
            existing = self.ex_list.get(0, "end")
            if norm not in existing:
                self.ex_list.insert("end", norm)

    def remove_exclude(self):
        for idx in reversed(self.ex_list.curselection()):
            self.ex_list.delete(idx)

    def is_excluded(self, file_path: Path, excludes: list[Path]) -> bool:
        for ex in excludes:
            try:
                file_path.relative_to(ex)
                return True
            except ValueError:
                continue
        return False

    def run_process(self):
        self.log_box.delete("1.0", "end")
        root_str = self.root_var.get().strip()
        if not root_str or not Path(root_str).is_dir():
            messagebox.showerror("エラー", "有効な対象フォルダを指定してください。")
            return

        root_dir = Path(root_str)
        excludes = [Path(p) for p in self.ex_list.get(0, "end")]
        href_raw = self.href_var.get().strip()
        icon_type = self.type_var.get().strip()
        encoding = self.enc_var.get().strip() or "utf-8"
        dry_run = self.dry_var.get()

        if not href_raw:
            messagebox.showerror("エラー", "href を指定してください。")
            return

        use_rel = href_raw.startswith("REL:")
        rel_target = (root_dir / href_raw[4:]).resolve() if use_rel else None

        scanned = 0
        skipped_has_icon = 0
        skipped_no_head = 0
        matched = 0

        for path in root_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in EXTS:
                continue
            if self.is_excluded(path.resolve(), [e.resolve() for e in excludes]):
                continue

            scanned += 1
            try:
                content = path.read_text(encoding=encoding)
            except Exception as e:
                self.log(f"[ERR-READ] {path}: {e}")
                continue

            if ICON_REGEX.search(content):
                skipped_has_icon += 1
                continue

            if not HEAD_CLOSE_REGEX.search(content):
                skipped_no_head += 1
                continue

            href_val = calc_relative_href(path.resolve(), rel_target) if use_rel else href_raw
            type_attr = f' type="{icon_type}"' if icon_type else ""
            tag = f'<link rel="icon" href="{href_val}"{type_attr} />'

            new_content = HEAD_CLOSE_REGEX.sub(tag + "\n" + r"\1", content, count=1)
            matched += 1
            mode_label = "DRY-RUN" if dry_run else "INSERT"
            self.log(f"[{mode_label}] {path.relative_to(root_dir)} -> {tag}")

            if not dry_run:
                try:
                    path.write_text(new_content, encoding=encoding)
                except Exception as e:
                    self.log(f"[ERR-WRITE] {path}: {e}")

        self.log("-" * 50)
        self.log(
            f"走査HTML: {scanned} / 挿入対象: {matched} / "
            f"既存faviconあり(スキップ): {skipped_has_icon} / </head>なし: {skipped_no_head}"
        )


if __name__ == "__main__":
    FaviconBatchGUI().mainloop()