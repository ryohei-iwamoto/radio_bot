"""
Hacker News からトレンドニュースを取得
完全無料API - IT/テック分野で最も信頼性が高い
"""
import asyncio
import aiohttp
import logging
from typing import List, Dict
from datetime import datetime

logger = logging.getLogger(__name__)

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"


async def fetch_item(session: aiohttp.ClientSession, item_id: int) -> Dict:
    """個別アイテムを取得"""
    url = f"{HN_API_BASE}/item/{item_id}.json"
    try:
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            return await resp.json()
    except Exception as e:
        logger.warning(f"HN item {item_id} 取得失敗: {e}")
        return {}


async def get_trending_stories(limit: int = 30) -> List[Dict]:
    """
    HNのトップストーリーを取得してスコアでフィルタリング
    Returns: ニュースのリスト [{title, url, score, comments, source}]
    """
    async with aiohttp.ClientSession() as session:
        # トップストーリーのID一覧を取得
        async with session.get(f"{HN_API_BASE}/topstories.json") as resp:
            story_ids = await resp.json()

        # 上位50件を並列取得
        tasks = [fetch_item(session, sid) for sid in story_ids[:50]]
        stories = await asyncio.gather(*tasks)

    # フィルタリング・整形
    results = []
    for story in stories:
        if not story or story.get("type") != "story":
            continue
        if not story.get("url"):  # URLなし(Ask HN等)はスキップ
            continue

        results.append({
            "title": story.get("title", ""),
            "url": story.get("url", ""),
            "score": story.get("score", 0),
            "comments": story.get("descendants", 0),
            "time": datetime.fromtimestamp(story.get("time", 0)).isoformat(),
            "source": "hackernews",
            "category": "tech",
        })

    # スコア順にソートして上位を返す
    results.sort(key=lambda x: x["score"] + x["comments"] * 0.5, reverse=True)
    logger.info(f"HN: {len(results[:limit])}件取得")
    return results[:limit]


def fetch_hackernews(limit: int = 20) -> List[Dict]:
    """同期ラッパー"""
    return asyncio.run(get_trending_stories(limit))
