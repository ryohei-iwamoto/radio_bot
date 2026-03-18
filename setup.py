"""
初回セットアップスクリプト
必要なディレクトリ作成と設定ファイルのコピーを行う
"""
import os
import shutil
from pathlib import Path


def setup():
    print("=== AIラジオニュース自動生成システム セットアップ ===\n")

    # ディレクトリ作成
    dirs = ["output", "assets", "logs"]
    for d in dirs:
        os.makedirs(d, exist_ok=True)
        print(f"✅ ディレクトリ作成: {d}/")

    # .env ファイルのコピー
    if not os.path.exists(".env"):
        shutil.copy(".env.example", ".env")
        print("✅ .env ファイルを作成しました")
        print("   ⚠️  .env を編集してAPIキーを設定してください！")
    else:
        print("ℹ️  .env は既に存在します")

    print("\n=== 次のステップ ===")
    print("1. pip install -r requirements.txt")
    print("2. .env を開いてAPIキーを設定")
    print("   - ANTHROPIC_API_KEY (必須): https://console.anthropic.com")
    print("   - TWITTER_BEARER_TOKEN (任意)")
    print("   - REDDIT_CLIENT_ID / SECRET (任意)")
    print("   - YouTube: client_secrets.json をダウンロード")
    print("")
    print("3. テスト実行 (動画生成のみ、YouTubeはシミュレート):")
    print("   python scheduler.py --now --simulate")
    print("")
    print("4. 本番実行 (毎日7時に自動投稿):")
    print("   python scheduler.py")
    print("")
    print("=== 収益化のポイント ===")
    print("📊 CPM比較 (日本のYouTube):")
    print("   金融+AI: ¥1,000-4,000 / 1,000再生  ← このチャンネル")
    print("   IT/Tech:  ¥300-800   / 1,000再生")
    print("   一般:     ¥50-300    / 1,000再生")
    print("")
    print("🎯 収益化条件:")
    print("   - 登録者1,000人 + 過去12ヶ月4,000時間視聴")
    print("   - 毎日投稿で2-3ヶ月で到達目標")
    print("")
    print("💡 最大化のTips:")
    print("   - 10分超えの動画 → ミッドロール広告が入る")
    print("   - 金融・投資キーワードでCPM向上")
    print("   - サムネイルのクリック率が命 (CTR 5%以上を目標)")


if __name__ == "__main__":
    setup()
