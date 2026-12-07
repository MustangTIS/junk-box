from pathlib import Path
from urllib.parse import urljoin
import html
import json
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog, ttk
from bs4 import BeautifulSoup

DEFAULT_EXCLUDE_DIRS = [".git", "__pycache__", "backup", "Backup_old"]
PRESETS_FILE = Path(__file__).resolve().with_suffix(".presets.json")


def read_html_with_fallback(path: Path) -> tuple[str, str]:
    """UTF-8優先で読み込み、失敗したらCP932で読み込む"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp932"):
        try:
            return raw.decode(enc), ("utf-8" if enc == "utf-8-sig" else enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def build_page_url(file_path: Path, root_dir: Path, base_url: str) -> str:
    """相対パスから公開URLを組み立てる（index.html はディレクトリURL化）"""
    rel = file_path.relative_to(root_dir).as_posix()
    root_norm = base_url.strip()
    if not root_norm:
        return ""
    if not root_norm.endswith("/"):
        root_norm += "/"

    if rel == "index.html":
        return root_norm
    if rel.endswith("/index.html"):
        folder_url = urljoin(root_norm, rel[: -len("index.html")])
        return folder_url if folder_url.endswith("/") else folder_url + "/"
    return urljoin(root_norm, rel)


def resolve_og_image(img_src: str | None, page_url: str, default_img: str) -> str:
    """最初の img src を絶対URL化。なければデフォルト画像を返す"""
    fallback = default_img.strip()
    if not img_src:
        return fallback
    src = img_src.strip()
    if not src or src.startswith("data:"):
        return fallback
    if src.startswith(("http://", "https://")):
        return src
    return urljoin(page_url, src) if page_url else fallback


def extract_description(soup: BeautifulSoup) -> str:
    """meta description を優先し、なければ本文先頭から100文字程度を抽出"""
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"^description$", re.I)})
    if meta_desc and meta_desc.get("content"):
        text = re.sub(r"\s+", " ", meta_desc["content"]).strip()
        if text:
            return text

    main_target = soup.body or soup
    for tag_name in ("p", "h1", "h2"):
        el = main_target.find(tag_name)
        if el:
            text = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if text:
                return text[:100] + ("…" if len(text) > 100 else "")
    return ""


def generate_ogp_tags(
    soup: BeautifulSoup,
    file_path: Path,
    root_dir: Path,
    base_url: str,
    default_img: str,
    include_twitter_card: bool,
    twitter_card_type: str,
) -> list[str]:
    """HTML要素からOGP（および任意でTwitter Card）metaタグ群を生成する"""
    title_text = ""
    if soup.title and soup.title.string:
        title_text = re.sub(r"\s+", " ", soup.title.string).strip()
    if not title_text:
        h1 = soup.find("h1")
        if h1:
            title_text = re.sub(r"\s+", " ", h1.get_text(" ", strip=True)).strip()
    if not title_text:
        title_text = file_path.stem

    description = extract_description(soup)
    page_url = build_page_url(file_path, root_dir, base_url)

    first_img = soup.find("img", src=True)
    og_image = resolve_og_image(first_img["src"] if first_img else None, page_url, default_img)

    rel = file_path.relative_to(root_dir).as_posix()
    og_type = "website" if rel == "index.html" else "article"

    tags = [
        f'<meta property="og:title" content="{html.escape(title_text, quote=True)}">',
        f'<meta property="og:description" content="{html.escape(description, quote=True)}">',
        f'<meta property="og:type" content="{og_type}">',
        f'<meta property="og:url" content="{html.escape(page_url, quote=True)}">',
        f'<meta property="og:image" content="{html.escape(og_image, quote=True)}">',
    ]
    if include_twitter_card:
        tags.append(f'<meta name="twitter:card" content="{twitter_card_type}">')
    return tags


def inject_ogp_into_html(html_text: str, ogp_tags: list[str], overwrite: bool = False) -> tuple[str, str]:
    """既存のOGP / twitter:card 状態を確認し、<head> 末尾に挿入する"""
    soup = BeautifulSoup(html_text, "html.parser")
    existing_og = soup.find_all("meta", attrs={"property": re.compile(r"^og:", re.I)})
    existing_tw = soup.find_all("meta", attrs={"name": re.compile(r"^twitter:card$", re.I)})

    if (existing_og or existing_tw) and not overwrite:
        return html_text, "skip"

    if (existing_og or existing_tw) and overwrite:
        html_text = re.sub(
            r'\s*<meta\s+[^>]*?(?:property=["\']og:[^"\']+["\']|name=["\']twitter:card["\'])[^>]*?>',
            "",
            html_text,
            flags=re.IGNORECASE,
        )

    marker_start = "<!-- OGP START -->"
    marker_end = "<!-- OGP END -->"
    block = f"\n{marker_start}\n" + "\n".join(ogp_tags) + f"\n{marker_end}\n"

    if marker_start in html_text and marker_end in html_text:
        pattern = re.compile(rf"\s*{re.escape(marker_start)}.*?{re.escape(marker_end)}\s*", re.DOTALL)
        updated = pattern.sub(lambda _: block, html_text, count=1)
        return updated, "updated"

    head_close_match = re.search(r"</head\s*>", html_text, flags=re.IGNORECASE)
    if not head_close_match:
        return html_text, "skip_no_head"

    insert_pos = head_close_match.start()
    updated = html_text[:insert_pos] + block + html_text[insert_pos:]
    return updated, "inserted"


def is_excluded_path(file_path: Path, root_dir: Path, exclude_entries: list[str]) -> bool:
    """対象ファイルが除外フォルダー配下にあるか判定する（フォルダー名または相対パス対応）"""
    rel_parts = file_path.relative_to(root_dir).parts[:-1]
    rel_dir_posix = Path(*rel_parts).as_posix() if rel_parts else ""

    for raw_entry in exclude_entries:
        entry = raw_entry.strip().strip("/\\")
        if not entry:
            continue
        norm_entry = Path(entry).as_posix()
        if "/" in norm_entry:
            if rel_dir_posix == norm_entry or rel_dir_posix.startswith(norm_entry + "/"):
                return True
        else:
            if norm_entry in rel_parts:
                return True
    return False


class OgpBatchGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("OGP 一括挿入ツール")
        self.geometry("880x780")
        self.minsize(720, 600)
        self.resizable(True, True)

        self.var_preset_name = tk.StringVar(value="")
        self.var_root_dir = tk.StringVar(value="")
        self.var_base_url = tk.StringVar(value="https://mustangtis.wjg.jp/")
        self.var_default_img = tk.StringVar(value="https://mustangtis.wjg.jp/favicon.png")
        self.var_exclude_input = tk.StringVar(value="")
        self.var_dry_run = tk.BooleanVar(value=True)
        self.var_overwrite = tk.BooleanVar(value=False)
        self.var_include_tw = tk.BooleanVar(value=True)
        self.var_tw_card = tk.StringVar(value="summary_large_image")
        self.var_use_first_img = tk.BooleanVar(value=True)
        self.var_status = tk.StringVar(value="待機中")

        self.presets: dict[str, dict] = self._load_presets_from_disk()
        self._build_ui()
        self._set_exclude_list(DEFAULT_EXCLUDE_DIRS)
        self._refresh_preset_combo()

    def _load_presets_from_disk(self) -> dict[str, dict]:
        if not PRESETS_FILE.exists():
            return {}
        try:
            data = json.loads(PRESETS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_presets_to_disk(self) -> bool:
        try:
            PRESETS_FILE.write_text(
                json.dumps(self.presets, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            return True
        except Exception as exc:
            messagebox.showerror("保存エラー", f"プリセットの保存に失敗しました:\n{exc}")
            return False

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}

        paned = ttk.PanedWindow(self, orient=tk.VERTICAL)
        paned.pack(fill="both", expand=True, padx=10, pady=(8, 10))

        frm_top = ttk.Frame(paned)
        frm_bottom = ttk.Frame(paned)
        paned.add(frm_top, weight=2)
        paned.add(frm_bottom, weight=3)

        # プリセット管理
        frm_preset = ttk.LabelFrame(frm_top, text="プリセット（JSON保存・呼び出し）")
        frm_preset.pack(fill="x", pady=(0, 4))
        frm_preset.columnconfigure(1, weight=1)

        ttk.Label(frm_preset, text="プリセット:").grid(row=0, column=0, sticky="w", **pad)
        self.cmb_preset = ttk.Combobox(frm_preset, textvariable=self.var_preset_name, state="readonly")
        self.cmb_preset.grid(row=0, column=1, sticky="ew", **pad)
        self.cmb_preset.bind("<<ComboboxSelected>>", self._on_preset_selected)

        ttk.Button(frm_preset, text="読込", command=self._load_selected_preset).grid(row=0, column=2, **pad)
        ttk.Button(frm_preset, text="名前を付けて保存", command=self._save_new_preset).grid(row=0, column=3, **pad)
        ttk.Button(frm_preset, text="上書き保存", command=self._overwrite_selected_preset).grid(row=0, column=4, **pad)
        ttk.Button(frm_preset, text="削除", command=self._delete_selected_preset).grid(row=0, column=5, **pad)

        # パス・URL設定
        frm_paths = ttk.LabelFrame(frm_top, text="対象フォルダ・URL設定")
        frm_paths.pack(fill="x", pady=4)
        frm_paths.columnconfigure(1, weight=1)

        ttk.Label(frm_paths, text="対象HTMLフォルダ:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_root_dir).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frm_paths, text="参照...", command=self._browse_dir).grid(row=0, column=2, **pad)

        ttk.Label(frm_paths, text="サイトベースURL:").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_base_url).grid(row=1, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Label(frm_paths, text="デフォルト画像URL:").grid(row=2, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_default_img).grid(row=2, column=1, columnspan=2, sticky="ew", **pad)

        # 書き換え除外フォルダー設定（可変高さ＋スクロール対応）
        frm_excl = ttk.LabelFrame(frm_top, text="書き換え除外フォルダー（フォルダー名 または 対象フォルダからの相対パス）")
        frm_excl.pack(fill="both", expand=True, pady=4)
        frm_excl.columnconfigure(0, weight=1)
        frm_excl.rowconfigure(1, weight=1)

        frm_excl_top = ttk.Frame(frm_excl)
        frm_excl_top.grid(row=0, column=0, columnspan=2, sticky="ew", padx=6, pady=(4, 2))
        frm_excl_top.columnconfigure(0, weight=1)

        ent_excl = ttk.Entry(frm_excl_top, textvariable=self.var_exclude_input)
        ent_excl.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ent_excl.bind("<Return>", lambda _e: self._add_exclude_from_input())
        ttk.Button(frm_excl_top, text="名前/パス追加", command=self._add_exclude_from_input).grid(row=0, column=1, padx=(0, 4))
        ttk.Button(frm_excl_top, text="フォルダ選択で追加...", command=self._browse_exclude_dir).grid(row=0, column=2)

        frm_excl_list = ttk.Frame(frm_excl)
        frm_excl_list.grid(row=1, column=0, sticky="nsew", padx=(8, 4), pady=(2, 6))
        frm_excl_list.columnconfigure(0, weight=1)
        frm_excl_list.rowconfigure(0, weight=1)

        self.lst_exclude = tk.Listbox(frm_excl_list, height=5, selectmode=tk.EXTENDED)
        self.lst_exclude.grid(row=0, column=0, sticky="nsew")
        sb_excl = ttk.Scrollbar(frm_excl_list, orient="vertical", command=self.lst_exclude.yview)
        sb_excl.grid(row=0, column=1, sticky="ns")
        self.lst_exclude.configure(yscrollcommand=sb_excl.set)

        frm_excl_btns = ttk.Frame(frm_excl)
        frm_excl_btns.grid(row=1, column=1, sticky="ns", padx=(0, 8), pady=(2, 6))
        ttk.Button(frm_excl_btns, text="選択削除", command=self._remove_selected_excludes).pack(fill="x", pady=(0, 4))
        ttk.Button(frm_excl_btns, text="初期値に戻す", command=self._reset_default_excludes).pack(fill="x")

        # オプション（オン/オフ・種別）
        frm_opts = ttk.LabelFrame(frm_top, text="動作オプション")
        frm_opts.pack(fill="x", pady=4)

        ttk.Checkbutton(frm_opts, text="DRY RUN（書き込みせずプレビューのみ）", variable=self.var_dry_run).grid(
            row=0, column=0, sticky="w", **pad
        )
        ttk.Checkbutton(frm_opts, text="既存の og:* / twitter:card を上書き更新する", variable=self.var_overwrite).grid(
            row=0, column=1, sticky="w", **pad
        )
        ttk.Checkbutton(frm_opts, text="ページ内の最初の <img> を優先利用する", variable=self.var_use_first_img).grid(
            row=1, column=0, sticky="w", **pad
        )

        frm_tw = ttk.Frame(frm_opts)
        frm_tw.grid(row=1, column=1, sticky="w", **pad)
        ttk.Checkbutton(
            frm_tw,
            text="twitter:card を出力する",
            variable=self.var_include_tw,
            command=self._toggle_tw_combo,
        ).pack(side="left")
        self.cmb_tw_card = ttk.Combobox(
            frm_tw,
            textvariable=self.var_tw_card,
            values=("summary_large_image", "summary"),
            state="readonly",
            width=20,
        )
        self.cmb_tw_card.pack(side="left", padx=(8, 0))

        # 実行ボタン・進捗（下部エリア）
        frm_run = ttk.Frame(frm_bottom)
        frm_run.pack(fill="x", pady=(4, 4))
        self.btn_run = ttk.Button(frm_run, text="実行", command=self._start_run)
        self.btn_run.pack(side="left")
        ttk.Button(frm_run, text="ログクリア", command=self._clear_log).pack(side="left", padx=(6, 0))
        ttk.Label(frm_run, textvariable=self.var_status).pack(side="right")

        # ログ出力
        frm_log = ttk.LabelFrame(frm_bottom, text="実行ログ")
        frm_log.pack(fill="both", expand=True)
        self.txt_log = scrolledtext.ScrolledText(frm_log, wrap="none", font=("Consolas", 9))
        self.txt_log.pack(fill="both", expand=True, padx=6, pady=6)

    def _get_exclude_list(self) -> list[str]:
        return list(self.lst_exclude.get(0, tk.END))

    def _set_exclude_list(self, items: list[str]) -> None:
        self.lst_exclude.delete(0, tk.END)
        seen: set[str] = set()
        for raw in items:
            val = raw.strip().strip("/\\")
            if val and val not in seen:
                seen.add(val)
                self.lst_exclude.insert(tk.END, val)

    def _add_exclude_value(self, raw_val: str) -> None:
        val = raw_val.strip().strip("/\\")
        if not val:
            return
        current = self._get_exclude_list()
        if val not in current:
            self.lst_exclude.insert(tk.END, val)

    def _add_exclude_from_input(self) -> None:
        val = self.var_exclude_input.get().strip()
        if not val:
            return
        self._add_exclude_value(val)
        self.var_exclude_input.set("")

    def _browse_exclude_dir(self) -> None:
        init_dir = self.var_root_dir.get().strip() or None
        selected = filedialog.askdirectory(initialdir=init_dir)
        if not selected:
            return
        sel_path = Path(selected)
        root_str = self.var_root_dir.get().strip()
        if root_str:
            try:
                rel = sel_path.resolve().relative_to(Path(root_str).resolve())
                if str(rel) != ".":
                    self._add_exclude_value(rel.as_posix())
                    return
            except ValueError:
                pass
        self._add_exclude_value(sel_path.name)

    def _remove_selected_excludes(self) -> None:
        for idx in reversed(self.lst_exclude.curselection()):
            self.lst_exclude.delete(idx)

    def _reset_default_excludes(self) -> None:
        self._set_exclude_list(DEFAULT_EXCLUDE_DIRS)

    def _collect_current_settings(self) -> dict:
        return {
            "root_dir": self.var_root_dir.get().strip(),
            "base_url": self.var_base_url.get().strip(),
            "default_img": self.var_default_img.get().strip(),
            "exclude_dirs": self._get_exclude_list(),
            "overwrite": bool(self.var_overwrite.get()),
            "use_first_img": bool(self.var_use_first_img.get()),
            "include_tw": bool(self.var_include_tw.get()),
            "tw_card": self.var_tw_card.get().strip() or "summary_large_image",
        }

    def _apply_settings(self, cfg: dict) -> None:
        self.var_root_dir.set(cfg.get("root_dir", ""))
        self.var_base_url.set(cfg.get("base_url", ""))
        self.var_default_img.set(cfg.get("default_img", ""))
        excl = cfg.get("exclude_dirs")
        self._set_exclude_list(excl if isinstance(excl, list) else DEFAULT_EXCLUDE_DIRS)
        self.var_overwrite.set(bool(cfg.get("overwrite", False)))
        self.var_use_first_img.set(bool(cfg.get("use_first_img", True)))
        self.var_include_tw.set(bool(cfg.get("include_tw", True)))
        tw_card = cfg.get("tw_card", "summary_large_image")
        self.var_tw_card.set(tw_card if tw_card in ("summary_large_image", "summary") else "summary_large_image")
        self._toggle_tw_combo()
        self.var_dry_run.set(True)

    def _refresh_preset_combo(self, selected: str | None = None) -> None:
        names = list(self.presets.keys())
        self.cmb_preset["values"] = names
        if selected and selected in names:
            self.var_preset_name.set(selected)
        elif names and self.var_preset_name.get() not in names:
            self.var_preset_name.set(names[0])
        elif not names:
            self.var_preset_name.set("")

    def _on_preset_selected(self, _event: object = None) -> None:
        self._load_selected_preset()

    def _load_selected_preset(self) -> None:
        name = self.var_preset_name.get().strip()
        if not name or name not in self.presets:
            return
        self._apply_settings(self.presets[name])
        self._append_log(f"[プリセット読込] '{name}' を反映しました（DRY RUN は ON にリセット）")

    def _save_new_preset(self) -> None:
        default_name = self.var_preset_name.get().strip()
        name = simpledialog.askstring("プリセット保存", "プリセット名を入力してください:", initialvalue=default_name, parent=self)
        if not name:
            return
        name = name.strip()
        if not name:
            return
        self.presets[name] = self._collect_current_settings()
        if self._save_presets_to_disk():
            self._refresh_preset_combo(selected=name)
            self._append_log(f"[プリセット保存] '{name}' を {PRESETS_FILE.name} に保存しました")

    def _overwrite_selected_preset(self) -> None:
        name = self.var_preset_name.get().strip()
        if not name:
            self._save_new_preset()
            return
        if name not in self.presets:
            messagebox.showinfo("確認", "選択中のプリセットがないため、新規保存を開きます。")
            self._save_new_preset()
            return
        self.presets[name] = self._collect_current_settings()
        if self._save_presets_to_disk():
            self._append_log(f"[プリセット上書き] '{name}' を更新しました")

    def _delete_selected_preset(self) -> None:
        name = self.var_preset_name.get().strip()
        if not name or name not in self.presets:
            return
        if not messagebox.askyesno("削除確認", f"プリセット '{name}' を削除しますか？"):
            return
        del self.presets[name]
        if self._save_presets_to_disk():
            self._refresh_preset_combo()
            self._append_log(f"[プリセット削除] '{name}' を削除しました")

    def _toggle_tw_combo(self) -> None:
        self.cmb_tw_card.configure(state="readonly" if self.var_include_tw.get() else "disabled")

    def _browse_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.var_root_dir.get() or None)
        if selected:
            self.var_root_dir.set(selected)

    def _clear_log(self) -> None:
        self.txt_log.delete("1.0", tk.END)

    def _append_log(self, msg: str) -> None:
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)

    def _start_run(self) -> None:
        root_str = self.var_root_dir.get().strip()
        if not root_str:
            messagebox.showwarning("入力不足", "対象HTMLフォルダを指定してください。")
            return
        root_dir = Path(root_str)
        if not root_dir.exists() or not root_dir.is_dir():
            messagebox.showerror("エラー", f"フォルダが見つかりません:\n{root_dir}")
            return

        cfg = {
            "root_dir": root_dir,
            "base_url": self.var_base_url.get().strip(),
            "default_img": self.var_default_img.get().strip(),
            "exclude_dirs": self._get_exclude_list(),
            "dry_run": self.var_dry_run.get(),
            "overwrite": self.var_overwrite.get(),
            "use_first_img": self.var_use_first_img.get(),
            "include_tw": self.var_include_tw.get(),
            "tw_card": self.var_tw_card.get().strip() or "summary_large_image",
        }

        self.btn_run.configure(state="disabled")
        self.var_status.set("処理中...")
        threading.Thread(target=self._worker, args=(cfg,), daemon=True).start()

    def _worker(self, cfg: dict) -> None:
        root_dir: Path = cfg["root_dir"]
        exclude_dirs: list[str] = cfg["exclude_dirs"]
        html_files = [
            p
            for p in sorted(root_dir.rglob("*"))
            if p.is_file()
            and p.suffix.lower() in {".html", ".htm"}
            and not is_excluded_path(p, root_dir, exclude_dirs)
        ]

        counts = {"inserted": 0, "updated": 0, "skip": 0, "skip_no_head": 0}
        self.after(
            0,
            self._append_log,
            f"=== 開始: 対象 {len(html_files)} 件 | DRY_RUN={cfg['dry_run']} | OVERWRITE={cfg['overwrite']} ===",
        )

        for html_path in html_files:
            original_text, encoding_used = read_html_with_fallback(html_path)
            soup = BeautifulSoup(original_text, "html.parser")

            if not cfg["use_first_img"]:
                for img in soup.find_all("img"):
                    img.decompose()

            ogp_tags = generate_ogp_tags(
                soup=soup,
                file_path=html_path,
                root_dir=root_dir,
                base_url=cfg["base_url"],
                default_img=cfg["default_img"],
                include_twitter_card=cfg["include_tw"],
                twitter_card_type=cfg["tw_card"],
            )
            updated_text, status = inject_ogp_into_html(
                original_text, ogp_tags, overwrite=cfg["overwrite"]
            )
            counts[status] = counts.get(status, 0) + 1

            rel_name = html_path.relative_to(root_dir).as_posix()
            line = f"[{status}] {rel_name} ({encoding_used})"
            if not cfg["dry_run"] and status in {"inserted", "updated"}:
                html_path.write_text(updated_text, encoding=encoding_used, newline="")

            self.after(0, self._append_log, line)
            if cfg["dry_run"] and status in {"inserted", "updated"}:
                for t in ogp_tags:
                    self.after(0, self._append_log, f"    {t}")

        summary = (
            f"=== 完了: 新規={counts['inserted']} / 更新={counts['updated']} / "
            f"スキップ={counts['skip'] + counts['skip_no_head']} ==="
        )
        self.after(0, self._append_log, summary)
        self.after(0, lambda: self.var_status.set("完了"))
        self.after(0, lambda: self.btn_run.configure(state="normal"))


if __name__ == "__main__":
    OgpBatchGui().mainloop()