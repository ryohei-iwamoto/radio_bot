"""
ニュース記事の内容をスクレイピングして要約する
"""
import asyncio
import aiohttp
import logging
from typing import List, Dict, Optional
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# ニュース記事を取得するタイムアウト
FETCH_TIMEOUT = 15


async def fetch_article_content(session: aiohttp.ClientSession, url: str) -> str:
    """記事の本文テキストを取得"""
    if not url or url.startswith("https://twitter.com"):
        return ""

    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        async with session.get(
            url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=FETCH_TIMEOUT),
            allow_redirects=True,
        ) as resp:
            if resp.status != 200:
                return ""
            html = await resp.text(errors="ignore")

        soup = BeautifulSoup(html, "html.parser")

        # 不要な要素を削除
        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "iframe"]):
            tag.decompose()

        # 本文テキストを抽出
        # article タグを優先
        article = soup.find("article")
        if article:
            text = article.get_text(separator="\n", strip=True)
        else:
            # main タグを試す
            main = soup.find("main")
            if main:
                text = main.get_text(separator="\n", strip=True)
            else:
                text = soup.get_text(separator="\n", strip=True)

        # 空行を整理して最大1500文字
        lines = [l.strip() for l in text.split("\n") if len(l.strip()) > 20]
        return "\n".join(lines)[:1500]

    except Exception as e:
        logger.debug(f"記事取得失敗 {url}: {e}")
        return ""


async def enrich_news_items(news_items: List[Dict], max_items: int = 10) -> List[Dict]:
    """
    ニュースリストの各アイテムに記事本文を追加
    """
    # スコア順に上位だけ本文取得(APIコスト節約)
    items_to_enrich = sorted(news_items, key=lambda x: x.get("score", 0), reverse=True)[:max_items]

    async with aiohttp.ClientSession() as session:
        tasks = [fetch_article_content(session, item.get("url", "")) for item in items_to_enrich]
        contents = await asyncio.gather(*tasks)

    for item, content in zip(items_to_enrich, contents):
        item["article_content"] = content

    # 残りのアイテムにも空のcontentを設定
    for item in news_items:
        if "article_content" not in item:
            item["article_content"] = item.get("summary", "")

    return news_items


def enrich_news(news_items: List[Dict], max_items: int = 10) -> List[Dict]:
    """同期ラッパー"""
    return asyncio.run(enrich_news_items(news_items, max_items))
