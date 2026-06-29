"""
YouTube Analytics API v2 でパフォーマンスデータを取得

必要スコープ: yt-analytics.readonly
youtube_uploader.py の SCOPES に追加済みの前提で、
同じ youtube_token.json から credentials を流用する。
"""
import logging
import os
from datetime import datetime, timedelta
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

TOKEN_FILE = "youtube_token.json"

# Analytics API が必要とするスコープ (upload側でも追加が必要)
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"


def _get_analytics_service(client_secrets_file: str):
    """youtubeAnalytics v2 の認証済みサービスを返す"""
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError:
        raise ImportError("pip install google-auth google-auth-oauthlib google-api-python-client")

    # youtube_uploader.py と同じスコープセットで認証
    from uploaders.youtube_uploader import SCOPES
    all_scopes = list(SCOPES) + [ANALYTICS_SCOPE]

    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, all_scopes)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(client_secrets_file, all_scopes)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
        logger.info(f"YouTubeトークン更新 (analytics scope追加): {TOKEN_FILE}")

    return build("youtubeAnalytics", "v2", credentials=creds)


def fetch_video_analytics(
    video_ids: List[str],
    client_secrets_file: str = "client_secrets.json",
    days_back: int = 30,
) -> Dict[str, Optional[dict]]:
    """
    複数動画のアナリティクスを取得。

    Args:
        video_ids : YouTube video ID リスト
        days_back : 集計期間 (デフォルト30日)

    Returns:
        {video_id: {views, avg_view_percentage, subscribers_gained, ...} or None}
    """
    if not video_ids:
        return {}

    try:
        service = _get_analytics_service(client_secrets_file)
    except Exception as e:
        logger.error(f"[analytics] Analytics API 初期化失敗: {e}")
        return {vid: None for vid in video_ids}

    end_date   = datetime.now().strftime("%Y-%m-%d")
    start_date = (datetime.now() - timedelta(days=days_back)).strftime("%Y-%m-%d")

    results: Dict[str, Optional[dict]] = {}
    for video_id in video_ids:
        try:
            resp = service.reports().query(
                ids="channel==MINE",
                startDate=start_date,
                endDate=end_date,
                metrics=(
                    "views,"
                    "estimatedMinutesWatched,"
                    "averageViewDuration,"
                    "averageViewPercentage,"
                    "subscribersGained"
                ),
                dimensions="video",
                filters=f"video=={video_id}",
            ).execute()

            rows = resp.get("rows", [])
            if rows:
                headers = [col["name"] for col in resp.get("columnHeaders", [])]
                data = dict(zip(headers, rows[0]))
                results[video_id] = {
                    "views":                    int(data.get("views", 0)),
                    "estimated_minutes_watched": float(data.get("estimatedMinutesWatched", 0)),
                    "avg_view_duration_sec":     float(data.get("averageViewDuration", 0)),
                    "avg_view_percentage":       float(data.get("averageViewPercentage", 0)),
                    "subscribers_gained":        int(data.get("subscribersGained", 0)),
                }
                logger.debug(
                    f"[analytics] {video_id}: "
                    f"{results[video_id]['views']}回視聴, "
                    f"{results[video_id]['avg_view_percentage']:.1f}%維持"
                )
            else:
                results[video_id] = None  # まだデータなし
        except Exception as e:
            logger.warning(f"[analytics] {video_id} 取得失敗: {e}")
            results[video_id] = None

    fetched = sum(1 for v in results.values() if v is not None)
    logger.info(f"[analytics] {fetched}/{len(video_ids)} 件取得")
    return results
