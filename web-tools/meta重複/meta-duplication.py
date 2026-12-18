import html
import re
import shutil
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

META_DESC_RE = re.compile(
    r'<meta\b[^>]*\bname\s*=\s*(["\'])description\1[^>]*>',
    re.IGNORECASE | re.DOTALL,
)
CONTENT_RE = re.compile(
    r'\bcontent\s*=\s*(["\'])(.*?)\1',
    re.IGNORECASE | re.DOTALL,
)


def read_text_with_encoding(path: Path) -> tuple[str | None, str]:
    for enc in ("utf-8-sig", "utf-8", "cp932", "euc-jp"):
        try:
            return path.read_text(encoding=enc), enc
        except UnicodeDecodeError:
            continue
    return None, ""


def find_meta_descriptions(text: str) -> list[dict]:
    items = []
    for idx, m in enumerate(META_DESC_RE.finditer(text), start=1):
        start, end = m.span()
        line_no = text.count("\n", 0, start) + 1
        tag = m.group(0)
        cm = CONTENT_RE.search(tag)
        content = html.unescape(cm.group(2)).strip() if cm else ""
        content = re.sub(r"\s+", " ", content)
        items.append({
            "index": idx,
            "line": line_no,
            "start": start,
            "end": end,
            "length": len(content),
            "content": content,
            "tag": tag,
        })
    return items


class MetaDescCleanerApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("重複 meta description 検出・削除ツール")
        self.geometry("1120x680")

        self.root_dir_var = tk.StringVar()
        self.backup_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="フォルダを選んで「スキャン」を押してください。")

        self.scan_results: dict[Path, tuple[str, str, list[dict]]] = {}
        self.current_path: Path | None = None
        self.keep_var = tk.IntVar(value=0)

        self._build_ui()

    def _build_ui(self) -> None:
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")

        ttk.Label(top, text="対象フォルダ:").pack(side="left")
        ttk.Entry(top, textvariable=self.root_dir_var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(top, text="参照...", command=self.browse_dir).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="スキャン", command=self.scan_files).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(top, text="削除前に .bak 作成", variable=self.backup_var).pack(side="left")

        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        left = ttk.Frame(paned, padding=4)
        paned.add(left, weight=1)

        ttk.Label(left, text="重複が見つかったHTML（2個以上）").pack(anchor="w")
        self.file_listbox = tk.Listbox(left, exportselection=False)
        self.file_listbox.pack(fill="both", expand=True, pady=4)
        self.file_listbox.bind("<<ListboxSelect>>", self.on_select_file)

        right = ttk.Frame(paned, padding=4)
        paned.add(right, weight=3)

        header = ttk.Frame(right)
        header.pack(fill="x")
        self.selected_label = ttk.Label(header, text="未選択", font=("", 10, "bold"))
        self.selected_label.pack(side="left")

        btn_bar = ttk.Frame(right)
        btn_bar.pack(fill="x", pady=6)
        ttk.Button(btn_bar, text="選択した1件を残して他を削除", command=self.delete_others).pack(side="left", padx=(0, 6))
        ttk.Button(btn_bar, text="先頭を残す", command=lambda: self.keep_var.set(0)).pack(side="left", padx=(0, 4))
        ttk.Button(btn_bar, text="末尾を残す", command=self.keep_last).pack(side="left")

        canvas_wrap = ttk.Frame(right)
        canvas_wrap.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(canvas_wrap, highlightthickness=0)
        scrollbar = ttk.Scrollbar(canvas_wrap, orient="vertical", command=self.canvas.yview)
        self.cards_frame = ttk.Frame(self.canvas)

        self.cards_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")),
        )
        self.canvas_window = self.canvas.create_window((0, 0), window=self.cards_frame, anchor="nw")
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.bind("<Configure>", self._on_canvas_resize)

        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        status_bar = ttk.Label(self, textvariable=self.status_var, relief="sunken", anchor="w", padding=(8, 4))
        status_bar.pack(fill="x")

    def _on_canvas_resize(self, event: tk.Event) -> None:
        self.canvas.itemconfig(self.canvas_window, width=event.width)

    def browse_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.root_dir_var.get() or ".")
        if selected:
            self.root_dir_var.set(selected)

    def keep_last(self) -> None:
        if self.current_path and self.current_path in self.scan_results:
            items = self.scan_results[self.current_path][2]
            if items:
                self.keep_var.set(len(items) - 1)

    def scan_files(self) -> None:
        root = Path(self.root_dir_var.get().strip())
        if not root.exists() or not root.is_dir():
            messagebox.showwarning("入力エラー", "有効なフォルダを指定してください。")
            return

        self.scan_results.clear()
        self.file_listbox.delete(0, tk.END)
        self._clear_cards()
        self.selected_label.config(text="未選択")
        self.current_path = None

        total_html = 0
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in {".html", ".htm"}:
                continue
            if any(part in {".git", "_notes", "node_modules"} for part in path.parts):
                continue
            total_html += 1
            text, enc = read_text_with_encoding(path)
            if text is None:
                continue
            descs = find_meta_descriptions(text)
            if len(descs) >= 2:
                self.scan_results[path] = (text, enc, descs)
                rel = path.relative_to(root)
                self.file_listbox.insert(tk.END, f"[{len(descs)}件] {rel}")

        self.status_var.set(f"走査完了: HTML {total_html} 件中、重複あり {len(self.scan_results)} 件")

    def _clear_cards(self) -> None:
        for child in self.cards_frame.winfo_children():
            child.destroy()

    def on_select_file(self, _event: tk.Event | None = None) -> None:
        sel = self.file_listbox.curselection()
        if not sel:
            return
        paths = list(self.scan_results.keys())
        path = paths[sel[0]]
        self.current_path = path
        text, enc, descs = self.scan_results[path]

        self.selected_label.config(text=f"{path}  ({enc}, {len(descs)}件)")
        self._clear_cards()
        self.keep_var.set(0)

        for i, item in enumerate(descs):
            card = ttk.LabelFrame(
                self.cards_frame,
                text=f"#{i + 1}  行:{item['line']}  文字数:{item['length']}",
                padding=8,
            )
            card.pack(fill="x", padx=4, pady=5)

            rb = ttk.Radiobutton(card, text="この description を残す", variable=self.keep_var, value=i)
            rb.pack(anchor="w")

            ttk.Label(card, text=f"内容: {item['content']}", wraplength=720, justify="left").pack(anchor="w", pady=(3, 4))

            txt = tk.Text(card, height=2, wrap="char")
            txt.insert("1.0", item["tag"])
            txt.configure(state="disabled")
            txt.pack(fill="x")

    def delete_others(self) -> None:
        if not self.current_path or self.current_path not in self.scan_results:
            messagebox.showinfo("案内", "左の一覧から対象ファイルを選択してください。")
            return

        path = self.current_path
        text, enc, descs = self.scan_results[path]
        keep_idx = self.keep_var.get()
        if not (0 <= keep_idx < len(descs)):
            messagebox.showwarning("選択エラー", "残す項目が不正です。")
            return

        targets = [d for i, d in enumerate(descs) if i != keep_idx]
        if not targets:
            return

        msg = (
            f"対象: {path.name}\n"
            f"残す: #{keep_idx + 1} (行 {descs[keep_idx]['line']})\n"
            f"削除する件数: {len(targets)} 件\n\n"
            "実行しますか？"
        )
        if not messagebox.askyesno("削除確認", msg):
            return

        try:
            if self.backup_var.get():
                bak_path = path.with_suffix(path.suffix + ".bak")
                shutil.copy2(path, bak_path)

            new_text = text
            for item in sorted(targets, key=lambda d: d["start"], reverse=True):
                start, end = item["start"], item["end"]
                line_start = new_text.rfind("\n", 0, start) + 1
                line_end = new_text.find("\n", end)
                if line_end == -1:
                    line_end = len(new_text)
                if new_text[line_start:start].strip() == "" and new_text[end:line_end].strip() == "":
                    if line_end < len(new_text) and new_text[line_end] == "\n":
                        line_end += 1
                    new_text = new_text[:line_start] + new_text[line_end:]
                else:
                    new_text = new_text[:start] + new_text[end:]

            path.write_text(new_text, encoding=enc)
        except PermissionError as e:
            messagebox.showerror(
                "権限エラー",
                f"書き込み権限がありません。\n共有のアクセス権や読み取り専用を確認してください。\n\n{e}",
            )
            return
        except OSError as e:
            messagebox.showerror("入出力エラー", f"ファイル更新に失敗しました。\n\n{e}")
            return

        updated_descs = find_meta_descriptions(new_text)
        sel = self.file_listbox.curselection()
        idx = sel[0] if sel else 0
        self.file_listbox.delete(idx)
        del self.scan_results[path]

        if len(updated_descs) >= 2:
            self.scan_results[path] = (new_text, enc, updated_descs)
            self.file_listbox.insert(idx, f"[{len(updated_descs)}件] {path}")
            self.file_listbox.select_set(idx)
            self.on_select_file()
        else:
            self._clear_cards()
            self.selected_label.config(text="完了（重複解消）")
            self.current_path = None

        self.status_var.set(f"更新完了: {path.name} （{len(targets)}件削除）")


if __name__ == "__main__":
    MetaDescCleanerApp().mainloop()