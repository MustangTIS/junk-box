from pathlib import Path
from urllib.parse import urljoin
import html
import re
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from bs4 import BeautifulSoup

DEFAULT_EXCLUDE_DIRS = {".git", "__pycache__", "backup", "Backup_old"}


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


class OgpBatchGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("OGP 一括挿入ツール")
        self.geometry("820x600")
        self.minsize(680, 480)

        self.var_root_dir = tk.StringVar(value="")
        self.var_base_url = tk.StringVar(value="https://mustangtis.wjg.jp/")
        self.var_default_img = tk.StringVar(value="https://mustangtis.wjg.jp/favicon.png")
        self.var_dry_run = tk.BooleanVar(value=True)
        self.var_overwrite = tk.BooleanVar(value=False)
        self.var_include_tw = tk.BooleanVar(value=True)
        self.var_tw_card = tk.StringVar(value="summary_large_image")
        self.var_use_first_img = tk.BooleanVar(value=True)
        self.var_status = tk.StringVar(value="待機中")

        self._build_ui()

    def _build_ui(self) -> None:
        pad = {"padx": 8, "pady": 4}

        # パス・URL設定
        frm_paths = ttk.LabelFrame(self, text="対象フォルダ・URL設定")
        frm_paths.pack(fill="x", padx=10, pady=(8, 4))
        frm_paths.columnconfigure(1, weight=1)

        ttk.Label(frm_paths, text="対象HTMLフォルダ:").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_root_dir).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frm_paths, text="参照...", command=self._browse_dir).grid(row=0, column=2, **pad)

        ttk.Label(frm_paths, text="サイトベースURL:").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_base_url).grid(row=1, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Label(frm_paths, text="デフォルト画像URL:").grid(row=2, column=0, sticky="w", **pad)
        ttk.Entry(frm_paths, textvariable=self.var_default_img).grid(row=2, column=1, columnspan=2, sticky="ew", **pad)

        # オプション（オン/オフ・種別）
        frm_opts = ttk.LabelFrame(self, text="動作オプション")
        frm_opts.pack(fill="x", padx=10, pady=4)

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

        # 実行ボタン・進捗
        frm_run = ttk.Frame(self)
        frm_run.pack(fill="x", padx=10, pady=4)
        self.btn_run = ttk.Button(frm_run, text="実行", command=self._start_run)
        self.btn_run.pack(side="left")
        ttk.Button(frm_run, text="ログクリア", command=self._clear_log).pack(side="left", padx=(6, 0))
        ttk.Label(frm_run, textvariable=self.var_status).pack(side="right")

        # ログ出力
        frm_log = ttk.LabelFrame(self, text="実行ログ")
        frm_log.pack(fill="both", expand=True, padx=10, pady=(4, 10))
        self.txt_log = scrolledtext.ScrolledText(frm_log, wrap="none", font=("Consolas", 9))
        self.txt_log.pack(fill="both", expand=True, padx=6, pady=6)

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
        html_files = [
            p
            for p in sorted(root_dir.rglob("*"))
            if p.is_file()
            and p.suffix.lower() in {".html", ".htm"}
            and not any(part in DEFAULT_EXCLUDE_DIRS for part in p.parts)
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