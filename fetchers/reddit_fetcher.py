"""
Reddit からトレンドニュースを取得
無料API - 多ジャンルカバー
"""
import praw
import logging
from typing import List, Dict
from datetime import datetime

logger = logging.getLogger(__name__)


def fetch_reddit_trending(
    subreddits: List[str],
    client_id: str,
    client_secret: str,
    limit_per_sub: int = 10
) -> List[Dict]:
    """
    複数subredditからホットな投稿を取得
    APIキーなし(read-only)でも動作する
    """
    results = []

    try:
        reddit = praw.Reddit(
            client_id=client_id,
            client_secret=client_secret,
            user_agent="RadioNewsBot/1.0 (by /u/your_username)",
            check_for_async=False,
        )

        for subreddit_name in subreddits:
            try:
                subreddit = reddit.subreddit(subreddit_name)
                for post in subreddit.hot(limit=limit_per_sub):
                    if post.is_self:  # テキスト投稿はスキップ
                        continue
                    if post.score < 100:  # 低スコアはスキップ
                        continue

                    # カテゴリ分類
                    category = _classify_subreddit(subreddit_name)

                    results.append({
                        "title": post.title,
                        "url": post.url,
                        "score": post.score,
                        "comments": post.num_comments,
                        "time": datetime.fromtimestamp(post.created_utc).isoformat(),
                        "source": f"reddit/r/{subreddit_name}",
                        "category": category,
                        "subreddit": subreddit_name,
                    })
            except Exception as e:
                logger.warning(f"r/{subreddit_name} 取得失敗: {e}")
                continue

    except Exception as e:
        logger.error(f"Reddit API エラー: {e}")
        return []

    results.sort(key=lambda x: x["score"], reverse=True)
    logger.info(f"Reddit: {len(results)}件取得")
    return results


def _classify_subreddit(name: str) -> str:
    """subreddit名からカテゴリを判定"""
    finance_subs = {"stocks", "investing", "personalfinance", "wallstreetbets", "CryptoCurrency", "Bitcoin"}
    if name in finance_subs:
        return "finance"
    return "tech"
