"""
Spotify for Podcasters 対応ポッドキャスト配信
Cloudflare R2 に MP3 をアップロードして RSS フィードを更新する

フロー:
  1. MP3 を R2 にアップロード (episodes/ep{num:04d}.mp3)
  2. podcast_episodes.json にエピソード情報を追記
  3. RSS feed.xml を生成して R2 にアップロード

Spotify への登録:
  1回だけ podcasters.spotify.com で以下のURLを登録:
  {R2_PUBLIC_URL}/feed.xml
"""
import json
import logging
import os
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

EPISODES_FILE = "podcast_episodes.json"
FEED_KEY = "feed.xml"


def _get_s3_client(endpoint: str, access_key: str, secret_key: str):
    try:
        import boto3
    except ImportError:
        raise ImportError("pip install boto3")
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="auto",
    )


def _get_audio_duration(audio_path: str) -> int:
    """MP3の長さを秒で返す。取得失敗時は0"""
    try:
        from mutagen.mp3 import MP3
        audio = MP3(audio_path)
        return int(audio.info.length)
    except Exception:
        return 0


def _load_episodes() -> list:
    if os.path.exists(EPISODES_FILE):
        with open(EPISODES_FILE, encoding="utf-8") as f:
            return json.load(f)
    return []


def _save_episodes(episodes: list):
    with open(EPISODES_FILE, "w", encoding="utf-8") as f:
        json.dump(episodes, f, ensure_ascii=False, indent=2)


def _build_rss(
    episodes: list,
    public_url: str,
    title: str,
    description: str,
    email: str = "",
    cover_url: str = "",
) -> str:
    public_url = public_url.rstrip("/")
    items_xml = ""
    for ep in reversed(episodes):  # 新しい順
        duration = ep.get("duration", 0)
        dur_str = f"{duration // 60}:{duration % 60:02d}" if duration else ""
        pub_date = ep.get("pub_date", "")
        items_xml += f"""
    <item>
      <title>{_esc(ep['title'])}</title>
      <description>{_esc(ep['description'])}</description>
      <pubDate>{pub_date}</pubDate>
      <enclosure url="{ep['audio_url']}" type="audio/mpeg" length="{ep.get('file_size', 0)}"/>
      <guid isPermaLink="false">{ep['guid']}</guid>
      <itunes:duration>{dur_str}</itunes:duration>
      <itunes:episode>{ep['episode_num']}</itunes:episode>
    </item>"""

    feed_url = f"{public_url}/{FEED_KEY}"
    cover_tag = f'<itunes:image href="{cover_url}"/>' if cover_url else ""
    owner_tag = f"""<itunes:owner>
    <itunes:name>{_esc(title)}</itunes:name>
    <itunes:email>{_esc(email)}</itunes:email>
  </itunes:owner>
  <managingEditor>{_esc(email)}</managingEditor>""" if email else ""

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"
  xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
  xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>{_esc(title)}</title>
    <link>{feed_url}</link>
    <description>{_esc(description)}</description>
    <language>ja</language>
    <itunes:author>{_esc(title)}</itunes:author>
    {cover_tag}
    {owner_tag}
    <itunes:category text="Technology"/>
    <itunes:explicit>false</itunes:explicit>
    <itunes:type>episodic</itunes:type>
    <atom:link href="{feed_url}" rel="self" type="application/rss+xml" xmlns:atom="http://www.w3.org/2005/Atom"/>
{items_xml}
  </channel>
</rss>"""


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def upload_episode(
    audio_path: str,
    title: str,
    description: str,
    episode_num: int,
    endpoint: str,
    access_key: str,
    secret_key: str,
    bucket: str,
    public_url: str,
    podcast_title: str = "テック速報",
    podcast_description: str = "",
    podcast_email: str = "",
    podcast_cover_url: str = "",
) -> dict:
    """
    MP3をR2にアップロードしてRSSフィードを更新する

    Returns:
        {"audio_url": "...", "feed_url": "...", "status": "success"}
    """
    public_url = public_url.rstrip("/")
    s3 = _get_s3_client(endpoint, access_key, secret_key)

    # MP3アップロード
    object_key = f"episodes/ep{episode_num:04d}.mp3"
    file_size = os.path.getsize(audio_path)
    logger.info(f"R2アップロード開始: {object_key} ({file_size / 1024 / 1024:.1f}MB)")
    with open(audio_path, "rb") as f:
        s3.upload_fileobj(f, bucket, object_key, ExtraArgs={"ContentType": "audio/mpeg"})
    audio_url = f"{public_url}/{object_key}"
    logger.info(f"R2アップロード完了: {audio_url}")

    # エピソード情報を記録
    duration = _get_audio_duration(audio_path)
    now = datetime.now(timezone.utc)
    episode = {
        "episode_num": episode_num,
        "title": title,
        "description": description[:500],
        "audio_url": audio_url,
        "file_size": file_size,
        "duration": duration,
        "pub_date": format_datetime(now),
        "guid": f"techsokuho-ep{episode_num:04d}",
    }

    episodes = _load_episodes()
    # 同じepisode_numがあれば上書き
    episodes = [e for e in episodes if e.get("episode_num") != episode_num]
    episodes.append(episode)
    episodes.sort(key=lambda e: e["episode_num"])
    _save_episodes(episodes)

    # RSS生成 & アップロード
    rss_xml = _build_rss(episodes, public_url, podcast_title, podcast_description, podcast_email, podcast_cover_url)
    rss_bytes = rss_xml.encode("utf-8")
    import io
    s3.upload_fileobj(
        io.BytesIO(rss_bytes),
        bucket,
        FEED_KEY,
        ExtraArgs={"ContentType": "application/rss+xml; charset=utf-8"},
    )
    feed_url = f"{public_url}/{FEED_KEY}"
    logger.info(f"RSSフィード更新: {feed_url}")

    return {
        "audio_url": audio_url,
        "feed_url": feed_url,
        "episode_num": episode_num,
        "status": "success",
    }
