"""
毎日定時実行スケジューラー
デフォルト: 毎朝7:00に実行

使い方:
  python scheduler.py          # 毎朝7時に実行
  python scheduler.py --now    # 今すぐ1回実行してテスト
"""
import schedule
import time
import logging
import argparse
from datetime import datetime
from main import run_pipeline
from config import config

logger = logging.getLogger(__name__)


def daily_job():
    """毎日実行されるジョブ"""
    logger.info(f"=== 定期実行開始 {datetime.now().strftime('%Y-%m-%d %H:%M')} ===")
    try:
        result = run_pipeline(simulate=False)
        if result["status"] == "success":
            logger.info("定期実行 完了!")
        else:
            logger.error(f"定期実行 失敗: {result.get('error', '')}")
    except Exception as e:
        logger.exception(f"定期実行 例外発生: {e}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--now", action="store_true", help="今すぐ実行してテスト")
    parser.add_argument("--simulate", action="store_true", help="YouTubeアップロードをシミュレート")
    parser.add_argument("--time", type=str, default=config.daily_run_time, help="実行時刻 (HH:MM)")
    args = parser.parse_args()

    if args.now:
        logger.info("手動実行モード")
        result = run_pipeline(simulate=args.simulate)
        print(f"結果: {result['status']}")
        return

    # 毎日定時スケジュール
    run_time = args.time
    schedule.every().day.at(run_time).do(daily_job)
    logger.info(f"スケジューラー起動: 毎日 {run_time} に実行")
    logger.info("Ctrl+C で停止")

    while True:
        schedule.run_pending()
        time.sleep(60)  # 1分ごとにチェック


if __name__ == "__main__":
    main()
