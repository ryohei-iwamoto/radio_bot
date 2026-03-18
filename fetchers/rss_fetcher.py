"""
RSS フィードからニュースを取得
完全無料 - 日本語メディア対応
"""
import feedparser
import logging
from typing import List, Dict
from datetime import datetime
import time

logger = logging.getLogger(__name__)


def fetch_rss_news(feeds: List[dict], max_per_feed: int = 5) -> List[Dict]:
    """
    複数RSSフィードから最新ニュースを取得
    feeds: [{"url": "...", "category": "tech/finance"}]
    """
    results = []

    for feed_config in feeds:
        url = feed_config["url"]
        category = feed_config.get("category", "tech")

        try:
            feed = feedparser.parse(url)
            source_name = feed.feed.get("title", url)

            for entry in feed.entries[:max_per_feed]:
                # 公開日時をパース
                published = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    published = datetime(*entry.published_parsed[:6]).isoformat()
                else:
                    published = datetime.now().isoformat()

                # 概要テキスト
                summary = ""
                if hasattr(entry, "summary"):
                    # HTMLタグを除去
                    import re
                    summary = re.sub(r"<[^>]+>", "", entry.summary)[:500]

                results.append({
                    "title": entry.get("title", ""),
                    "url": entry.get("link", ""),
                    "summary": summary,
                    "time": published,
                    "source": source_name,
                    "category": category,
                    "score": 0,  # RSSはスコアなし
                    "comments": 0,
                })

            logger.info(f"RSS '{source_name}': {min(max_per_feed, len(feed.entries))}件取得")

        except Exception as e:
            logger.warning(f"RSS {url} 取得失敗: {e}")
            continue

        time.sleep(0.5)  # レートリミット対策

    return results


def fetch_twitter_alternatives(limit: int = 20) -> List[Dict]:
    """
    Twitter APIの代替: Trendsmap等のRSSや公開データを活用
    """
    # Twitterトレンドの代替ソース
    trend_feeds = [
        # Google Trends RSS (インフォーマル)
        {"url": "https://trends.google.com/trends/trendingsearches/daily/rss?geo=JP", "category": "trending"},
    ]
    return fetch_rss_news(trend_feeds, max_per_feed=10)
