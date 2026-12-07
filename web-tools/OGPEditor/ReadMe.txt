# OGP 一括挿入ツール（tkinter GUI）

静的HTMLファイル群の <head> 末尾（<!-- OGP START --> ～ <!-- OGP END -->）に、
OGP（og:title, og:description, og:type, og:url, og:image）および
Twitter Card（twitter:card）を自動生成・挿入・更新するツール。

## 主な機能
- 対象フォルダ配下の .html / .htm を一括処理（UTF-8 / CP932 自動判別）
- index.html はディレクトリURL（末尾 /）へ自動変換して og:url を生成
- ページ内の最初の <img> を絶対URL化して og:image に利用（オフ時はデフォルト画像を使用）
- twitter:card の出力有無および種別（summary_large_image / summary）を切り替え可能
- 書き換え除外フォルダーの追加・削除・初期値リセットに対応（フォルダー名・相対パス対応）
- プリセットの JSON 保存・読込・上書き・削除に対応（スクリプトと同じフォルダに .presets.json を生成）
- プリセット読込時は安全のため DRY RUN が自動で ON に戻る

## 使い方
1. OGP.py を起動する
2. 対象HTMLフォルダ・サイトベースURL・デフォルト画像URLを指定する（または保存済みプリセットを読み込む）
3. 必要に応じて除外フォルダーやオプション（上書き更新・twitter:card 種別など）を調整する
4. 最初は DRY RUN（ON）のまま「実行」を押し、ログで出力タグを確認する
5. 問題なければ DRY RUN のチェックを外して「実行」し、HTMLへ反映する

## 備考
- 説明文やタイトルにバックスラッシュ（\）が含まれても正規表現エラーにならないよう処理済み
- ウィンドウおよび上下の境界（PanedWindow）はリサイズ可能