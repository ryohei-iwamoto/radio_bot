"""
Shorts で使用済みニュースを追跡して被りを防ぐ。
当日 + 過去6日分 (計7日) の使用済みURLを記録。
"""
import json
import os
from datetime import datetime, timedelta
from typing import List, Set

TRACKER_FILE = "shorts_used_topics.json"
KEEP_DAYS = 7


def _load() -> dict:
    if os.path.exists(TRACKER_FILE):
        with open(TRACKER_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save(data: dict):
    with open(TRACKER_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def get_used_urls(days: int = KEEP_DAYS) -> Set[str]:
    """過去 days 日分の使用済みURLセットを返す"""
    data = _load()
    used = set()
    for i in range(days):
        key = (datetime.now() - timedelta(days=i)).strftime("%Y%m%d")
        used.update(data.get(key, []))
    return used


def mark_used(url: str, title: str = ""):
    """URLを使用済みとして記録"""
    data = _load()
    today = _today()
    if today not in data:
        data[today] = []
    identifier = url if url else title
    if identifier and identifier not in data[today]:
        data[today].append(identifier)

    # 古いデータを削除
    cutoff = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y%m%d")
    data = {k: v for k, v in data.items() if k >= cutoff}
    _save(data)


def filter_unused_news(news_items: list) -> list:
    """使用済みURLを除外したニュースリストを返す"""
    used = get_used_urls()
    filtered = [
        item for item in news_items
        if item.get("url", "") not in used
        and item.get("title", "") not in used
    ]
    # 全部使用済みなら全件返す（フォールバック）
    return filtered if filtered else news_items
