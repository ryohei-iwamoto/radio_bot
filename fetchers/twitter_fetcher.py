"""
Twitter/X からトレンドニュースを取得
twscrape (非公式API) を使用
  - X公式APIキー不要
  - Xアカウント(メアド+パスワード)で認証
  - Twitter内部WebAPIを利用
  - pip install twscrape

アカウントは .env に設定:
  X_USERNAME=your_username
  X_PASSWORD=your_password
  X_EMAIL=your_email@example.com
  X_EMAIL_PASSWORD=your_email_password  # 2FA用メールパスワード(省略可)
"""
import asyncio
import os
import logging
from typing import List, Dict
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

# IT系トレンドを取得するための検索クエリ
SEARCH_QUERIES = [
    # 日本語
    "AI 最新 -is:retweet lang:ja min_faves:50",
    "プログラミング テック -is:retweet lang:ja min_faves:30",
    "エンジニア 転職 キャリア -is:retweet lang:ja min_faves:30",
    # 英語 (グローバルIT)
    "AI programming -is:retweet lang:en min_faves:500",
    "tech news developer -is:retweet lang:en min_faves:300",
]


async def _fetch_with_twscrape(
    username: str,
    password: str,
    email: str,
    email_password: str = "",
    limit: int = 20,
) -> List[Dict]:
    """
    twscrape を使って X からツイートを取得
    """
    try:
        from twscrape import API, gather
        from twscrape.models import Tweet
    except ImportError:
        raise ImportError(
            "twscrapeが必要です: pip install twscrape\n"
            "※ 非公式APIです。Xの利用規約を確認の上ご使用ください。"
        )

    api = API()  # デフォルトDB: accounts.db

    # アカウントをプールに追加 (既存の場合はスキップ)
    try:
        await api.pool.add_account(
            username=username,
            password=password,
            email=email,
            email_password=email_password or password,
        )
        await api.pool.login_all()
        logger.info("X (Twitter) アカウントログイン成功")
    except Exception as e:
        logger.warning(f"Xログイン失敗 (既にログイン済みの可能性): {e}")

    results = []

    for query in SEARCH_QUERIES:
        try:
            tweets: List[Tweet] = await gather(
                api.search(query, limit=limit // len(SEARCH_QUERIES) + 2)
            )
            for tweet in tweets:
                # スコア: いいね数 + RT数×3 + 返信数
                score = (
                    tweet.likeCount
                    + tweet.retweetCount * 3
                    + tweet.replyCount
                )
                results.append({
                    "title": tweet.rawContent[:200],
                    "url": f"https://x.com/{tweet.user.username}/status/{tweet.id}",
                    "score": score,
                    "comments": tweet.replyCount,
                    "likes": tweet.likeCount,
                    "retweets": tweet.retweetCount,
                    "time": tweet.date.isoformat() if tweet.date else datetime.now(timezone.utc).isoformat(),
                    "source": "twitter_x",
                    "category": "tech",
                    "author": tweet.user.username,
                    "raw_text": tweet.rawContent,
                })
            logger.info(f"X検索 '{query[:30]}...': {len(tweets)}件")

        except Exception as e:
            logger.warning(f"X検索失敗 '{query[:40]}': {e}")
            continue

    # スコア順にソート・重複除去
    seen_ids = set()
    unique_results = []
    for r in sorted(results, key=lambda x: x["score"], reverse=True):
        url = r["url"]
        if url not in seen_ids:
            seen_ids.add(url)
            unique_results.append(r)

    logger.info(f"X (Twitter): 合計 {len(unique_results[:limit])} 件取得")
    return unique_results[:limit]


async def fetch_x_trending_async(
    username: str = "",
    password: str = "",
    email: str = "",
    email_password: str = "",
    limit: int = 20,
) -> List[Dict]:
    """非同期メイン関数"""
    # 環境変数からも読み込み
    username = username or os.getenv("X_USERNAME", "")
    password = password or os.getenv("X_PASSWORD", "")
    email = email or os.getenv("X_EMAIL", "")
    email_password = email_password or os.getenv("X_EMAIL_PASSWORD", "")

    if not (username and password and email):
        logger.info("X認証情報未設定 (.envにX_USERNAME/X_PASSWORD/X_EMAILを設定) - スキップ")
        return []

    return await _fetch_with_twscrape(username, password, email, email_password, limit)


def fetch_twitter_trends(
    bearer_token: str = "",  # 後方互換性のため残す (twscrapeでは不使用)
    limit: int = 20,
) -> List[Dict]:
    """同期ラッパー - メイン関数"""
    return asyncio.run(fetch_x_trending_async(limit=limit))


# ===== トレンドトピック取得 (アカウントなしで使える別手段) =====
async def fetch_x_trending_topics_async() -> List[str]:
    """
    Xのトレンドトピック一覧を取得
    (twscrape の trending_topics 機能を使用)
    """
    try:
        from twscrape import API
        api = API()

        # ログイン済みの場合のみ動作
        trending = await api.trending_topics()
        topics = [t.name for t in (trending or [])]
        logger.info(f"Xトレンドトピック: {topics[:5]}")
        return topics

    except Exception as e:
        logger.warning(f"Xトレンドトピック取得失敗: {e}")
        return []


def get_x_trending_topics() -> List[str]:
    """同期ラッパー"""
    return asyncio.run(fetch_x_trending_topics_async())
