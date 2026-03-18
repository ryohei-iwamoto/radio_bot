"""
日次レポートを LINE に送信する

使い方:
  python daily_report.py          # 通常実行
  python daily_report.py --test   # LINE設定テスト (統計取得せずにテストメッセージ送信)
"""
import argparse
import logging
import os
import sys
from datetime import datetime

from config import config
from notifiers.line_notifier import send_message

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("report.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


def format_report(stats: dict) -> str:
    ch = stats["channel"]

    def fmt_delta(n: int) -> str:
        return f"+{n:,}" if n >= 0 else f"{n:,}"

    lines = [
        f"📊 テック速報 日次レポート {stats['date']}",
        "",
        "【チャンネル全体】",
        f"👀 視聴回数:  {ch['viewCount']:,}  ({fmt_delta(ch['viewDelta'])})",
        f"👥 登録者数:  {ch['subscriberCount']:,}  ({fmt_delta(ch['subscriberDelta'])})",
        f"🎬 動画本数:  {ch['videoCount']:,}",
    ]

    videos = stats.get("recent_videos", [])
    if videos:
        lines.append("")
        lines.append("【直近24時間の動画】")
        for v in videos:
            title = v["title"][:25] + ("..." if len(v["title"]) > 25 else "")
            lines.append(f"▶ {title}")
            lines.append(f"   👀 {v['viewCount']:,}  👍 {v['likeCount']:,}  💬 {v['commentCount']:,}")
    else:
        lines.append("")
        lines.append("（直近24時間の投稿なし）")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true", help="テストメッセージを送信")
    args = parser.parse_args()

    if args.test:
        msg = f"✅ テック速報 LINE通知テスト\n{datetime.now().strftime('%Y-%m-%d %H:%M')}"
        ok = send_message(config.line_channel_access_token, config.line_user_id, msg)
        print("送信成功" if ok else "送信失敗 — .env の LINE_CHANNEL_ACCESS_TOKEN / LINE_USER_ID を確認してください")
        return

    logger.info("YouTube統計取得中...")
    try:
        from fetchers.youtube_stats import fetch_daily_stats
        stats = fetch_daily_stats(config.youtube_client_secrets_file)
    except Exception as e:
        logger.error(f"YouTube統計取得失敗: {e}")
        # 統計取得失敗でもエラー通知だけ送る
        send_message(
            config.line_channel_access_token,
            config.line_user_id,
            f"⚠️ テック速報 統計取得失敗\n{datetime.now().strftime('%Y-%m-%d')}\n{e}",
        )
        sys.exit(1)

    report = format_report(stats)
    logger.info(f"レポート:\n{report}")

    ok = send_message(config.line_channel_access_token, config.line_user_id, report)
    if not ok:
        logger.error("LINE送信失敗")
        sys.exit(1)


if __name__ == "__main__":
    main()
