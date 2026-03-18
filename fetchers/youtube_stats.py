"""
YouTube Data API v3 でチャンネル統計を取得し、前日比を計算する
"""
import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.readonly"]
TOKEN_FILE = "youtube_stats_token.json"
CACHE_FILE = "output/youtube_stats_cache.json"


def get_authenticated_service(client_secrets_file: str):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_file, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())

    return build("youtube", "v3", credentials=creds)


def _get_channel_stats(service) -> Dict:
    """チャンネル全体の統計を取得"""
    res = service.channels().list(part="statistics", mine=True).execute()
    items = res.get("items", [])
    if not items:
        return {}
    stats = items[0]["statistics"]
    return {
        "viewCount":       int(stats.get("viewCount", 0)),
        "subscriberCount": int(stats.get("subscriberCount", 0)),
        "videoCount":      int(stats.get("videoCount", 0)),
    }


def _get_recent_video_stats(service, days: int = 1) -> list:
    """直近 days 日以内にアップした動画の統計を取得"""
    since = (datetime.utcnow() - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 自分のチャンネルの動画を検索
    search_res = service.search().list(
        part="id",
        forMine=True,
        type="video",
        publishedAfter=since,
        maxResults=10,
        order="date",
    ).execute()

    video_ids = [item["id"]["videoId"] for item in search_res.get("items", [])]
    if not video_ids:
        return []

    videos_res = service.videos().list(
        part="snippet,statistics",
        id=",".join(video_ids),
    ).execute()

    results = []
    for item in videos_res.get("items", []):
        stats = item.get("statistics", {})
        results.append({
            "title":        item["snippet"]["title"],
            "publishedAt":  item["snippet"]["publishedAt"],
            "viewCount":    int(stats.get("viewCount", 0)),
            "likeCount":    int(stats.get("likeCount", 0)),
            "commentCount": int(stats.get("commentCount", 0)),
        })
    return results


def _load_cache() -> Dict:
    os.makedirs("output", exist_ok=True)
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_cache(data: Dict):
    os.makedirs("output", exist_ok=True)
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_daily_stats(client_secrets_file: str) -> Dict:
    """
    YouTube統計を取得してキャッシュと比較、前日比を返す。

    Returns:
        {
            "date": "2026-03-19",
            "channel": { "viewCount": 1234, "viewDelta": +56, "subscriberCount": ..., "subscriberDelta": ... },
            "recent_videos": [ {"title": ..., "viewCount": ..., "likeCount": ..., "commentCount": ...} ]
        }
    """
    service = get_authenticated_service(client_secrets_file)

    today_str = datetime.now().strftime("%Y-%m-%d")
    channel_stats = _get_channel_stats(service)
    recent_videos = _get_recent_video_stats(service, days=1)

    cache = _load_cache()
    prev = cache.get("channel", {})

    result = {
        "date": today_str,
        "channel": {
            "viewCount":       channel_stats.get("viewCount", 0),
            "viewDelta":       channel_stats.get("viewCount", 0) - prev.get("viewCount", channel_stats.get("viewCount", 0)),
            "subscriberCount": channel_stats.get("subscriberCount", 0),
            "subscriberDelta": channel_stats.get("subscriberCount", 0) - prev.get("subscriberCount", channel_stats.get("subscriberCount", 0)),
            "videoCount":      channel_stats.get("videoCount", 0),
        },
        "recent_videos": recent_videos,
    }

    # キャッシュ更新
    _save_cache({"channel": channel_stats, "updated": today_str})
    return result
