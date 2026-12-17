import os
import shutil
import tkinter as tk
from tkinter import filedialog, messagebox


def select_root_a():
    dir_path = filedialog.askdirectory(title="ルートA（元・メイン）フォルダを選択")
    if dir_path:
        entry_a.delete(0, tk.END)
        entry_a.insert(0, dir_path)


def select_root_b():
    dir_path = filedialog.askdirectory(
        title="ルートB（重複・取り込み側）フォルダを選択"
    )
    if dir_path:
        entry_b.delete(0, tk.END)
        entry_b.insert(0, dir_path)


def remove_empty_dirs(target_root: str) -> int:
    """target_root 自体は残し、配下の空ディレクトリを削除して件数を返す"""
    removed_dirs = 0
    abs_root = os.path.abspath(target_root)
    for current_dir, dirs, files in os.walk(target_root, topdown=False):
        if os.path.abspath(current_dir) == abs_root:
            continue
        try:
            if not os.listdir(current_dir):
                os.rmdir(current_dir)
                removed_dirs += 1
        except OSError:
            pass
    return removed_dirs


def run_merge():
    root_a = entry_a.get().strip()
    root_b = entry_b.get().strip()
    del_after_copy = var_del_copied.get()
    del_smaller_or_equal = var_del_smaller.get()

    if not root_a or not root_b:
        messagebox.showerror(
            "エラー", "ルートAとルートBの両方のフォルダを指定してください。"
        )
        return

    if not os.path.exists(root_a) or not os.path.exists(root_b):
        messagebox.showerror(
            "エラー", "指定されたフォルダが存在しません。"
        )
        return

    if os.path.abspath(root_a) == os.path.abspath(root_b):
        messagebox.showerror(
            "エラー", "ルートAとルートBに同じフォルダは指定できません。"
        )
        return

    # 削除オプションが有効な場合は最終確認（完全削除のため注意喚起）
    if del_after_copy or del_smaller_or_equal:
        rules = []
        if del_after_copy:
            rules.append("・ルートAへコピー（新規/上書き）完了したルートBのファイル")
        if del_smaller_or_equal:
            rules.append("・ルートBの方が小さい（または同サイズでスキップした）ファイル")
        confirm_msg = (
            "以下の条件に当てはまるルートB側のファイルを完全に削除します（ゴミ箱ではなく直接削除）。\n\n"
            + "\n".join(rules)
            + "\n\n実行してもよろしいですか？"
        )
        if not messagebox.askyesno("削除の確認", confirm_msg, icon="warning"):
            return

    # 処理開始
    btn_run.config(state=tk.DISABLED)
    log_text.delete(1.0, tk.END)
    log_text.insert(
        tk.END, "=== 音楽ファイル比較・マージ処理を開始します ===\n"
    )
    root.update()

    overwrite_count = 0
    skip_count = 0
    new_count = 0
    deleted_count = 0
    error_count = 0

    try:
        # ルートBを基準に走査
        for root_dir, dirs, files in os.walk(root_b):
            for file in files:
                b_file_path = os.path.join(root_dir, file)
                # ルートBからの相対パス（例: ArtistA\album\song.flac）
                rel_path = os.path.relpath(b_file_path, root_b)
                a_file_path = os.path.join(root_a, rel_path)

                if os.path.exists(a_file_path):
                    try:
                        size_a = os.path.getsize(a_file_path)
                        size_b = os.path.getsize(b_file_path)

                        if size_b > size_a:
                            # ルートBの方が大きい場合は上書き
                            os.makedirs(
                                os.path.dirname(a_file_path), exist_ok=True
                            )
                            shutil.copy2(b_file_path, a_file_path)
                            log_text.insert(
                                tk.END,
                                f"[上書き] {rel_path}\n  (A: {size_a:,} bytes < B: {size_b:,} bytes)\n",
                            )
                            overwrite_count += 1

                            if del_after_copy:
                                os.remove(b_file_path)
                                log_text.insert(
                                    tk.END, f"  -> [削除(B)] コピー完了のため削除\n"
                                )
                                deleted_count += 1
                        else:
                            # ルートAの方が大きい、または同じ場合はスキップ
                            log_text.insert(
                                tk.END,
                                f"[スキップ] {rel_path}\n  (A: {size_a:,} bytes >= B: {size_b:,} bytes のため維持)\n",
                            )
                            skip_count += 1

                            if del_smaller_or_equal:
                                os.remove(b_file_path)
                                log_text.insert(
                                    tk.END,
                                    f"  -> [削除(B)] サイズが小さい/同サイズのため削除\n",
                                )
                                deleted_count += 1
                    except Exception as e:
                        log_text.insert(
                            tk.END, f"[エラー] {rel_path}: {e}\n"
                        )
                        error_count += 1
                else:
                    # ルートAに存在しないファイル（新規コピー）
                    try:
                        os.makedirs(
                            os.path.dirname(a_file_path), exist_ok=True
                        )
                        shutil.copy2(b_file_path, a_file_path)
                        log_text.insert(
                            tk.END, f"[新規コピー] {rel_path}\n"
                        )
                        new_count += 1

                        if del_after_copy:
                            os.remove(b_file_path)
                            log_text.insert(
                                tk.END, f"  -> [削除(B)] コピー完了のため削除\n"
                            )
                            deleted_count += 1
                    except Exception as e:
                        log_text.insert(
                            tk.END, f"[エラー(新規)] {rel_path}: {e}\n"
                        )
                        error_count += 1

                log_text.see(tk.END)
                root.update_idletasks()

        removed_dir_count = 0
        if del_after_copy or del_smaller_or_equal:
            removed_dir_count = remove_empty_dirs(root_b)

        log_text.insert(
            tk.END,
            "\n=== 処理完了 ===\n"
            f"上書き: {overwrite_count}件\n"
            f"スキップ: {skip_count}件\n"
            f"新規追加: {new_count}件\n"
            f"ルートB削除: {deleted_count}件\n"
            f"空フォルダ整理: {removed_dir_count}件\n"
            f"エラー: {error_count}件\n",
        )
        messagebox.showinfo("完了", "すべての処理が終了しました。")

    except Exception as e:
        messagebox.showerror("致命的エラー", f"予期せぬエラーが発生しました: {e}")
    finally:
        btn_run.config(state=tk.NORMAL)


# --- GUI構築 ---
root = tk.Tk()
root.title("音楽ファイル サイズ比較マージツール")
root.geometry("680x560")

# ルートA 選択フレーム
frame_a = tk.Frame(root, padx=10, pady=5)
frame_a.pack(fill=tk.X)
lbl_a = tk.Label(
    frame_a, text="ルートA（元・メイン）:", width=20, anchor="w"
)
lbl_a.pack(side=tk.LEFT)
entry_a = tk.Entry(frame_a, width=52)
entry_a.pack(side=tk.LEFT, padx=5)
btn_a = tk.Button(frame_a, text="参照...", command=select_root_a)
btn_a.pack(side=tk.LEFT)

# ルートB 選択フレーム
frame_b = tk.Frame(root, padx=10, pady=5)
frame_b.pack(fill=tk.X)
lbl_b = tk.Label(
    frame_b, text="ルートB（重複側）:", width=20, anchor="w"
)
lbl_b.pack(side=tk.LEFT)
entry_b = tk.Entry(frame_b, width=52)
entry_b.pack(side=tk.LEFT, padx=5)
btn_b = tk.Button(frame_b, text="参照...", command=select_root_b)
btn_b.pack(side=tk.LEFT)

# ルートB 削除オプションフレーム
frame_opt = tk.LabelFrame(
    root, text="処理後のルートB側ファイル削除オプション", padx=10, pady=6
)
frame_opt.pack(fill=tk.X, padx=10, pady=5)

var_del_copied = tk.BooleanVar(value=False)
chk_copied = tk.Checkbutton(
    frame_opt,
    text="ルートAへのコピー（新規・上書き）が完了したルートBのファイルを削除する",
    variable=var_del_copied,
    anchor="w",
)
chk_copied.pack(fill=tk.X)

var_del_smaller = tk.BooleanVar(value=False)
chk_smaller = tk.Checkbutton(
    frame_opt,
    text="ルートAより小さい（または同サイズでスキップした）ルートBのファイルを削除する",
    variable=var_del_smaller,
    anchor="w",
)
chk_smaller.pack(fill=tk.X)

# 実行ボタンフレーム
frame_btn = tk.Frame(root, padx=10, pady=8)
frame_btn.pack(fill=tk.X)
btn_run = tk.Button(
    frame_btn,
    text="比較して上書き統合を実行",
    bg="#d0e0ff",
    font=("Meiryo", 10, "bold"),
    command=run_merge,
)
btn_run.pack(fill=tk.X, ipady=5)

# ログ表示フレーム
frame_log = tk.Frame(root, padx=10, pady=5)
frame_log.pack(fill=tk.BOTH, expand=True)
lbl_log = tk.Label(frame_log, text="処理ログ:", anchor="w")
lbl_log.pack(fill=tk.X)

log_text = tk.Text(frame_log, wrap=tk.WORD, bg="#f5f5f5", font=("Consolas", 9))
log_text.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)

scrollbar = tk.Scrollbar(frame_log, command=log_text.yview)
scrollbar.pack(fill=tk.Y, side=tk.RIGHT)
log_text.config(yscrollcommand=scrollbar.set)

root.mainloop()