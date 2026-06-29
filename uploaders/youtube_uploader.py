"""
YouTube Data API v3 を使って動画を自動アップロード
OAuth2認証が必要 (初回のみ手動)
"""
import os
import logging
import json
from typing import List, Optional
from pathlib import Path
from datetime import datetime

logger = logging.getLogger(__name__)

# Google APIのスコープ
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",   # コメント投稿用
    "https://www.googleapis.com/auth/yt-analytics.readonly",  # Analytics取得用
]
API_SERVICE_NAME = "youtube"
API_VERSION = "v3"
TOKEN_FILE = "youtube_token.json"


def get_authenticated_service(client_secrets_file: str):
    """
    YouTube APIの認証済みサービスを取得
    初回のみブラウザで認証が必要
    """
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError(
            "Google APIライブラリが必要です:\n"
            "pip install google-auth google-auth-oauthlib google-api-python-client"
        )

    creds = None

    # 既存のトークンを読み込む
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    # トークンが無効or期限切れの場合は更新
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(client_secrets_file):
                raise FileNotFoundError(
                    f"クライアントシークレットファイルが見つかりません: {client_secrets_file}\n"
                    "Google Cloud Consoleからダウンロードしてください"
                )
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_file, SCOPES)
            creds = flow.run_local_server(port=0)

        # トークンを保存
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())
        logger.info(f"YouTubeトークン保存: {TOKEN_FILE}")

    return build(API_SERVICE_NAME, API_VERSION, credentials=creds)


def upload_video(
    video_path: str,
    title: str,
    description: str,
    tags: List[str],
    category_id: str = "28",
    privacy_status: str = "public",
    thumbnail_path: Optional[str] = None,
    client_secrets_file: str = "client_secrets.json",
    chapters: Optional[list] = None,
    podcast_url: str = "",
) -> dict:
    """
    YouTubeに動画をアップロード

    Args:
        video_path: 動画ファイルパス
        title: 動画タイトル
        description: 概要欄
        tags: タグリスト
        category_id: カテゴリID (28=科学技術, 25=ニュース・政治)
        privacy_status: public/private/unlisted
        thumbnail_path: サムネイル画像パス
        client_secrets_file: OAuth2クライアントシークレットファイル

    Returns:
        {"video_id": "...", "url": "...", "status": "success"}
    """
    try:
        from googleapiclient.http import MediaFileUpload
        from googleapiclient.errors import HttpError
    except ImportError:
        raise ImportError("pip install google-api-python-client")

    if not os.path.exists(video_path):
        raise FileNotFoundError(f"動画ファイルが見つかりません: {video_path}")

    youtube = get_authenticated_service(client_secrets_file)

    # リクエストボディ
    body = {
        "snippet": {
            "title": title[:100],  # YouTube最大100文字
            "description": _build_description(description, chapters=chapters, podcast_url=podcast_url),
            "tags": tags[:500],    # タグ最大500文字
            "categoryId": category_id,
            "defaultLanguage": "ja",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    # ファイルサイズを確認
    file_size = os.path.getsize(video_path)
    logger.info(f"アップロード開始: {title} ({file_size / 1024 / 1024:.1f}MB)")

    # アップロードリクエスト
    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        resumable=True,
        chunksize=1024 * 1024 * 5,  # 5MB チャンク
    )

    request = youtube.videos().insert(
        part=",".join(body.keys()),
        body=body,
        media_body=media,
    )

    # アップロード実行 (進捗表示)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            progress = int(status.progress() * 100)
            logger.info(f"アップロード進捗: {progress}%")

    video_id = response["id"]
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    logger.info(f"アップロード完了: {video_url}")

    # サムネイルを設定
    if thumbnail_path and os.path.exists(thumbnail_path):
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path),
            ).execute()
            logger.info(f"サムネイル設定完了")
        except Exception as e:
            logger.warning(f"サムネイル設定失敗: {e}")

    return {
        "video_id": video_id,
        "url": video_url,
        "title": title,
        "status": "success",
    }


def _build_description(base_description: str, chapters: Optional[list] = None, podcast_url: str = "") -> str:
    """YouTube概要欄を構築 (チャプター + SEO + 固定文言)"""
    chapters_text = ""
    if chapters:
        chapters_text = "\n⏱️ チャプター\n"
        for ch in chapters:
            chapters_text += f"{ch['time']} {ch['title']}\n"

    podcast_text = ""
    if podcast_url:
        podcast_text = f"\n🎙️ Podcast (Spotify): {podcast_url}\n"

    fixed_footer = f"""
{chapters_text}{podcast_text}
━━━━━━━━━━━━━━━━━━━━━━━
🔔 チャンネル登録 & 通知をONにして最新テック情報をキャッチ！

📌 このチャンネルについて
テック速報は、AI・IT・テクノロジーの最新ニュースを
ラジオ感覚で毎日お届けするチャンネルです。

⚡ 毎朝5時に更新！
━━━━━━━━━━━━━━━━━━━━━━━

#AI #テック速報 #ITニュース #テクノロジー #生成AI
"""
    return base_description + fixed_footer


def post_comment(client_secrets_file: str, video_id: str, comment_text: str) -> bool:
    """動画にコメントを投稿する (Shorts→メイン動画への誘導用)"""
    try:
        youtube = get_authenticated_service(client_secrets_file)
        youtube.commentThreads().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "topLevelComment": {
                        "snippet": {"textOriginal": comment_text}
                    },
                }
            },
        ).execute()
        logger.info(f"コメント投稿完了: {video_id}")
        return True
    except Exception as e:
        logger.warning(f"コメント投稿失敗 (影響なし): {e}")
        return False


def simulate_upload(
    video_path: str,
    title: str,
    description: str,
    tags: List[str],
    **kwargs,
) -> dict:
    """
    テスト用: 実際にはアップロードせずシミュレート
    YouTube APIキーがない場合に使用
    """
    logger.info(f"[シミュレーション] YouTube アップロード: {title}")
    logger.info(f"  動画: {video_path}")
    logger.info(f"  タグ: {', '.join(tags[:5])}")

    return {
        "video_id": "SIMULATED_ID_12345",
        "url": "https://www.youtube.com/watch?v=SIMULATED_ID_12345",
        "title": title,
        "status": "simulated",
    }
