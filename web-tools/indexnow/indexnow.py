import json
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

# ==========================================
# 設定項目（ここを自分の環境に合わせて書き換える）
# ==========================================
HOST = "Webサイトのアドレス"
API_KEY = "indexnowのAPIキー"  # ダウンロードした .txt のファイル名（拡張子なし）と同じ文字列
KEY_LOCATION = f"https://{HOST}/{API_KEY}.txt"

# 送信元：リモートURLから読むか、ローカルの sitemap.xml を読むか指定
SITEMAP_SOURCE = f"https://{HOST}/sitemap.xml"  # 例: r"D:\path\to\sitemap.xml" でも可

# 一度に送信する最大件数（IndexNow仕様は最大10,000件）
BATCH_SIZE = 1000

# テスト時は True にして送信内容だけ確認可能（本番送信は False）
DRY_RUN = False

ENDPOINT = "https://api.indexnow.org/indexnow"
# ==========================================


def load_sitemap_xml(source: str) -> str:
    p = Path(source)
    if p.exists():
        return p.read_text(encoding="utf-8-sig")
    req = urllib.request.Request(
        source,
        headers={"User-Agent": "MustangTIS-IndexNow-Submitter/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8-sig")


def extract_urls(xml_text: str, target_host: str) -> list[str]:
    root = ET.fromstring(xml_text)
    urls: list[str] = []
    seen: set[str] = set()

    for elem in root.iter():
        if elem.tag.endswith("loc") and elem.text:
            url = elem.text.strip()
            if f"://{target_host}/" in url and url not in seen:
                seen.add(url)
                urls.append(url)
    return urls


def post_batch(url_list: list[str]) -> tuple[int, str]:
    payload = {
        "host": HOST,
        "key": API_KEY,
        "keyLocation": KEY_LOCATION,
        "urlList": url_list,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        ENDPOINT,
        data=data,
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "MustangTIS-IndexNow-Submitter/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, body


def main() -> None:
    if not API_KEY or API_KEY == "ここにAPIキー文字列を入れる":
        print("[ERROR] API_KEY を設定してください。")
        return

    print(f"[INFO] サイトマップ取得中: {SITEMAP_SOURCE}")
    xml_text = load_sitemap_xml(SITEMAP_SOURCE)
    urls = extract_urls(xml_text, HOST)
    print(f"[INFO] 抽出URL数: {len(urls)} 件")

    if not urls:
        print("[WARN] 送信対象URLが見つかりませんでした。")
        return

    for i in range(0, len(urls), BATCH_SIZE):
        chunk = urls[i : i + BATCH_SIZE]
        batch_no = (i // BATCH_SIZE) + 1
        print(f"[BATCH {batch_no}] 件数: {len(chunk)} 件")
        for u in chunk[:5]:
            print(f"   - {u}")
        if len(chunk) > 5:
            print(f"   ... ほか {len(chunk) - 5} 件")

        if DRY_RUN:
            print("   -> DRY_RUN=True のため送信スキップ")
            continue

        status, body = post_batch(chunk)
        print(f"   -> HTTP {status} {body.strip()}")


if __name__ == "__main__":
    main()