"""
定時実行スケジューラー

スケジュール:
  05:00  フルパイプライン   → メイン動画 + Shorts を生成・投稿
  12:00  Shorts 単体        → Shorts のみ生成・投稿
  18:00  Shorts 単体        → Shorts のみ生成・投稿

使い方:
  python scheduler.py                    # 定時スケジュール開始
  python scheduler.py --now full         # フルパイプラインを今すぐ実行
  python scheduler.py --now shorts       # Shorts 単体を今すぐ実行
  python scheduler.py --simulate         # シミュレーションモード
"""
import schedule
import time
import logging
import argparse
from datetime import datetime
from main import run_pipeline, run_shorts_pipeline
from config import config

logger = logging.getLogger(__name__)


def full_job():
    """フルパイプライン: メイン動画 + Shorts"""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    logger.info(f"=== フルパイプライン開始 {now_str} ===")
    try:
        result = run_pipeline(simulate=False)
        if result["status"] == "success":
            logger.info("フルパイプライン 完了!")
            logger.info(f"  メイン  : {result.get('youtube', {}).get('url', 'なし')}")
            logger.info(f"  Shorts  : {result.get('shorts_youtube', {}).get('url', 'なし')}")
        else:
            logger.error(f"フルパイプライン 失敗: {result.get('error', '')}")
    except Exception as e:
        logger.exception(f"フルパイプライン 例外: {e}")


def shorts_job(slot: str):
    """Shorts 単体パイプライン"""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    logger.info(f"=== Shorts 単体開始 [{slot}] {now_str} ===")
    try:
        result = run_shorts_pipeline(simulate=False)
        if result["status"] == "success":
            logger.info(f"Shorts [{slot}] 完了!")
            logger.info(f"  YouTube: {result.get('shorts_youtube', {}).get('url', 'なし')}")
        else:
            logger.error(f"Shorts [{slot}] 失敗: {result.get('error', '')}")
    except Exception as e:
        logger.exception(f"Shorts [{slot}] 例外: {e}")


def main():
    parser = argparse.ArgumentParser(description="テック速報 自動投稿スケジューラー")
    parser.add_argument(
        "--now", choices=["full", "shorts"], default=None,
        help="今すぐ実行: full=フルパイプライン, shorts=Shorts 単体",
    )
    parser.add_argument("--simulate", action="store_true", help="YouTube アップロードをシミュレート")
    parser.add_argument("--main-time",    default=None, metavar="HH:MM", help="メイン動画の実行時刻を上書き")
    parser.add_argument("--shorts-times", nargs="+", default=None, metavar="HH:MM", help="Shorts 単体の実行時刻を上書き")
    args = parser.parse_args()

    # 今すぐ実行モード
    if args.now == "full":
        logger.info("手動実行: フルパイプライン")
        result = run_pipeline(simulate=args.simulate)
        print(f"\n結果: {result['status']}")
        print(f"  メイン  : {result.get('youtube', {}).get('url', 'なし')}")
        print(f"  Shorts  : {result.get('shorts_youtube', {}).get('url', 'なし')}")
        return

    if args.now == "shorts":
        logger.info("手動実行: Shorts 単体")
        result = run_shorts_pipeline(simulate=args.simulate)
        print(f"\n結果: {result['status']}")
        print(f"  YouTube: {result.get('shorts_youtube', {}).get('url', 'なし')}")
        return

    # 実行時刻の確定
    main_time    = args.main_time    or config.main_run_time
    shorts_times = args.shorts_times or config.shorts_only_times

    # スケジュール登録
    schedule.every().day.at(main_time).do(full_job)
    logger.info(f"  {main_time}  → フルパイプライン (メイン動画 + Shorts)")

    for t in shorts_times:
        schedule.every().day.at(t).do(shorts_job, slot=t)
        logger.info(f"  {t}  → Shorts 単体")

    logger.info(f"\nスケジューラー起動 — 1日 {1 + len(shorts_times)} 回投稿")
    logger.info("Ctrl+C で停止\n")

    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler("scheduler.log", encoding="utf-8"),
        ],
    )
    main()
