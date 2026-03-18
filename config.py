"""
設定ファイル - APIキーや各種設定を管理
"""
import os
from dataclasses import dataclass, field
from typing import List
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # ===== AIプロバイダー設定 =====
    # "anthropic" (Claude) または "openai" (GPT)
    ai_provider: str = field(default_factory=lambda: os.getenv("AI_PROVIDER", "anthropic"))
    ai_model: str = field(default_factory=lambda: os.getenv("AI_MODEL", ""))  # 空=プロバイダーのデフォルト

    # ===== APIキー =====
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    twitter_bearer_token: str = field(default_factory=lambda: os.getenv("TWITTER_BEARER_TOKEN", ""))
    reddit_client_id: str = field(default_factory=lambda: os.getenv("REDDIT_CLIENT_ID", ""))
    reddit_client_secret: str = field(default_factory=lambda: os.getenv("REDDIT_CLIENT_SECRET", ""))
    youtube_client_secrets_file: str = field(default_factory=lambda: os.getenv("YOUTUBE_CLIENT_SECRETS_FILE", "client_secrets.json"))

    # ===== チャンネル設定 =====
    # 分野: tech/IT/AIに特化
    channel_theme: str = "tech"  # tech / tech_finance / finance / crypto
    channel_name: str = "テック速報"
    language: str = "ja"  # ja=日本語

    # ===== コンテンツ設定 =====
    num_topics: int = 5          # 1本の動画で扱うトピック数
    video_duration_target: int = 12  # 目標動画長さ(分) - 10分超えで広告収益最大化

    # ===== ニュースソース設定 =====
    news_sources: List[str] = field(default_factory=lambda: [
        "hackernews",   # 完全無料、IT系
        "reddit",       # 無料、多ジャンル
        "rss",          # RSS feeds
        "twitter",      # Twitter API (有料枠あれば)
    ])

    # RSS feeds - テック/IT/AI系
    rss_feeds: List[dict] = field(default_factory=lambda: [
        {"url": "https://feeds.japan.cnet.com/rss/cnet/all.rdf", "category": "tech"},
        {"url": "https://rss.itmedia.co.jp/rss/2.0/itmedia_all.xml", "category": "tech"},
        {"url": "https://www.gizmodo.jp/index.xml", "category": "tech"},
        {"url": "https://gigazine.net/news/rss_2.0/", "category": "tech"},
    ])

    # Reddit subreddits - テック/IT/AI系
    reddit_subreddits: List[str] = field(default_factory=lambda: [
        "technology", "artificial", "MachineLearning",
        "programming", "OpenAI", "ChatGPT", "LocalLLaMA"
    ])

    # ===== 音声設定 =====
    # edge-tts 日本語ボイス一覧:
    # ja-JP-NanamiNeural (女性・自然) ← おすすめ
    # ja-JP-KeitaNeural  (男性・落ち着き)
    tts_voice: str = "ja-JP-NanamiNeural"
    tts_rate: str = "+10%"   # 読み上げ速度 (+10%=少し速め)
    tts_volume: str = "+0%"

    # ===== 動画設定 =====
    video_width: int = 1920
    video_height: int = 1080
    video_fps: int = 30
    output_dir: str = "output"
    assets_dir: str = "assets"

    # 背景テーマカラー (tech_finance向け)
    bg_color_top: tuple = (10, 10, 30)       # 濃紺
    bg_color_bottom: tuple = (20, 40, 80)    # ネイビー
    accent_color: tuple = (0, 200, 255)      # シアン(テック感)
    text_color: tuple = (255, 255, 255)
    highlight_color: tuple = (255, 220, 0)   # ゴールド(金融感)

    # ===== YouTube設定 =====
    youtube_category_id: str = "28"  # 28=Science & Technology
    youtube_privacy: str = "public"  # public / private / unlisted
    youtube_tags: List[str] = field(default_factory=lambda: [
        "AI", "テック速報", "ITニュース", "生成AI", "テクノロジー", "ChatGPT"
    ])

    # ===== Shorts 設定 =====
    generate_shorts: bool = True   # True = メイン動画と同時に Shorts も生成・投稿
    fal_api_key: str = field(default_factory=lambda: os.getenv("FAL_API_KEY", ""))
    # fal_api_key が空の場合: Pexels 縦クロップ → グラデーションにフォールバック

    # ===== スケジューラー設定 =====
    # メイン動画 + Shorts: 1日1回
    main_run_time: str = "05:00"
    # Shorts のみ: 1日2回 (メイン動画は生成しない)
    shorts_only_times: List[str] = field(default_factory=lambda: ["12:00", "18:00"])

    # ===== Podcast (Spotify for Podcasters) 設定 =====
    podcast_enabled: bool = field(default_factory=lambda: os.getenv("PODCAST_ENABLED", "true").lower() == "true")
    r2_access_key_id: str = field(default_factory=lambda: os.getenv("R2_ACCESS_KEY_ID", ""))
    r2_secret_access_key: str = field(default_factory=lambda: os.getenv("R2_SECRET_ACCESS_KEY", ""))
    r2_endpoint: str = field(default_factory=lambda: os.getenv("R2_ENDPOINT", ""))
    r2_bucket: str = field(default_factory=lambda: os.getenv("R2_BUCKET", "radio"))
    r2_public_url: str = field(default_factory=lambda: os.getenv("R2_PUBLIC_URL", ""))
    podcast_title: str = "テック速報ラジオ"
    podcast_description: str = "AI・IT・テクノロジーの最新ニュースをラジオ感覚で毎日お届け。毎朝5時更新。"
    podcast_email: str = field(default_factory=lambda: os.getenv("PODCAST_EMAIL", ""))
    podcast_cover_url: str = field(default_factory=lambda: os.getenv("PODCAST_COVER_URL", ""))

    # ===== LINE通知設定 =====
    line_channel_access_token: str = field(default_factory=lambda: os.getenv("LINE_CHANNEL_ACCESS_TOKEN", ""))
    line_user_id: str = field(default_factory=lambda: os.getenv("LINE_USER_ID", ""))
    report_time: str = "09:00"  # 日次レポート送信時刻


# シングルトン
config = Config()
