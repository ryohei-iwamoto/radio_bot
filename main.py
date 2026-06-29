"""
メインオーケストレーター
毎日の実行フロー:
  1. ニュース収集 (Twitter/HN/Reddit/RSS)
  2. AI スクリプト生成 (Claude API)
  3. 音声合成 (edge-tts)
  4. 動画生成 (MoviePy)
  5. YouTube アップロード
"""
import os
import sys
import json
import logging
import argparse
from pathlib import Path
from datetime import datetime

from config import config
from fetchers.hackernews import fetch_hackernews
from fetchers.reddit_fetcher import fetch_reddit_trending
from fetchers.rss_fetcher import fetch_rss_news, fetch_twitter_alternatives
from fetchers.twitter_fetcher import fetch_twitter_trends
from processors.summarizer import enrich_news
from processors.news_dedup import filter_news as _dedup_filter, mark_used as _dedup_mark
from processors.persona_filter import filter_by_persona as _persona_filter
from processors.feedback_loop import log_upload as _log_upload, run_feedback as _run_feedback
from processors.script_writer import generate_radio_script, get_full_script_text
from generators.tts_generator import generate_audio
from generators.video_generator import generate_video, create_thumbnail
from uploaders.youtube_uploader import upload_video, simulate_upload, post_comment
from uploaders.podcast_uploader import upload_episode as upload_podcast_episode
from processors.shorts_script_writer import generate_shorts_script, generate_shorts_from_news
from generators.shorts_video_generator import generate_shorts_video

# ロギング設定
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler("radio.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


def _calc_chapters(script_data: dict, total_duration: float) -> list:
    """音声長とセグメントからYouTubeチャプターリストを生成"""
    segments = script_data.get("segments", [])
    intro_duration = 30.0
    outro_duration = 30.0
    segment_duration = (total_duration - intro_duration - outro_duration) / max(len(segments), 1)

    def fmt(t: float) -> str:
        m, s = int(t // 60), int(t % 60)
        return f"{m}:{s:02d}"

    chapters = [{"time": "0:00", "title": "🎙️ イントロ"}]
    t = intro_duration
    for i, seg in enumerate(segments, 1):
        headline = seg.get("headline", f"トピック{i}")[:25]
        chapters.append({"time": fmt(t), "title": f"📰 {headline}"})
        t += segment_duration
    chapters.append({"time": fmt(total_duration - outro_duration), "title": "🔚 まとめ・エンディング"})
    return chapters


def collect_all_news() -> list:
    """全ソースからニュースを収集してマージ"""
    all_news = []

    # 1. Hacker News (完全無料・高品質)
    logger.info("=== Hacker News ニュース取得 ===")
    try:
        hn_news = fetch_hackernews(limit=20)
        all_news.extend(hn_news)
        logger.info(f"HN: {len(hn_news)}件")
    except Exception as e:
        logger.error(f"HN取得失敗: {e}")

    # 2. RSS フィード (日本語メディア)
    logger.info("=== RSS ニュース取得 ===")
    try:
        rss_news = fetch_rss_news(config.rss_feeds, max_per_feed=5)
        all_news.extend(rss_news)
        logger.info(f"RSS: {len(rss_news)}件")
    except Exception as e:
        logger.error(f"RSS取得失敗: {e}")

    # 3. Google Trends (Twitter代替)
    logger.info("=== Google Trends 取得 ===")
    try:
        trend_news = fetch_twitter_alternatives(limit=10)
        all_news.extend(trend_news)
        logger.info(f"Trends: {len(trend_news)}件")
    except Exception as e:
        logger.error(f"Trends取得失敗: {e}")

    # 4. Reddit (APIキーがあれば)
    if config.reddit_client_id and config.reddit_client_secret:
        logger.info("=== Reddit ニュース取得 ===")
        try:
            reddit_news = fetch_reddit_trending(
                subreddits=config.reddit_subreddits,
                client_id=config.reddit_client_id,
                client_secret=config.reddit_client_secret,
            )
            all_news.extend(reddit_news)
            logger.info(f"Reddit: {len(reddit_news)}件")
        except Exception as e:
            logger.error(f"Reddit取得失敗: {e}")

    # 5. Twitter (X_USERNAMEがあれば twscrape で取得)
    if os.getenv("X_USERNAME"):
        logger.info("=== Twitter (X) ニュース取得 ===")
        try:
            twitter_news = fetch_twitter_trends(limit=15)
            all_news.extend(twitter_news)
            logger.info(f"Twitter: {len(twitter_news)}件")
        except Exception as e:
            logger.error(f"Twitter取得失敗: {e}")

    logger.info(f"総取得件数: {len(all_news)}件")
    return all_news


def run_pipeline(
    simulate: bool = False,
    output_dir: str = None,
    episode_num: int = None,
    skip_upload: bool = False,
) -> dict:
    """
    メインパイプラインを実行

    Args:
        simulate: Trueの場合YouTubeアップロードをシミュレート
        output_dir: 出力ディレクトリ (デフォルト: output/YYYYMMDD/)
        episode_num: エピソード番号 (デフォルト: 自動カウント)
        skip_upload: Trueの場合アップロードをスキップ

    Returns:
        実行結果dict
    """
    now = datetime.now()
    date_str = now.strftime("%Y年%m月%d日")
    date_key = now.strftime("%Y%m%d")

    if output_dir is None:
        output_dir = os.path.join(config.output_dir, date_key)
    os.makedirs(output_dir, exist_ok=True)

    # エピソード番号を自動カウント
    if episode_num is None:
        counter_file = "episode_counter.json"
        if os.path.exists(counter_file):
            with open(counter_file) as f:
                data = json.load(f)
            episode_num = data.get("count", 0) + 1
        else:
            episode_num = 1

    logger.info(f"{'='*50}")
    logger.info(f"  エピソード #{episode_num:04d}  {date_str}")
    logger.info(f"{'='*50}")

    result = {"episode_num": episode_num, "date": date_str, "status": "running"}

    # ===== STEP 1: ニュース収集 =====
    logger.info("\n[STEP 1] ニュース収集")
    news_items = collect_all_news()

    if not news_items:
        logger.error("ニュースが取得できませんでした")
        result["status"] = "failed"
        result["error"] = "ニュース取得失敗"
        return result

    # ===== STEP 2: ペルソナフィルタリング =====
    # タイトルだけで先にAIスコアリング → 高スコア順に並び替え
    # 必要なら補完フィードも自動取得
    logger.info("\n[STEP 2] ペルソナフィルタリング")
    news_items = _persona_filter(
        news_items,
        api_key=config.anthropic_api_key,
        provider=config.ai_provider,
        model="",  # haiku固定 (persona_filter内で指定)
        openai_api_key=config.openai_api_key,
    )

    # ===== STEP 3: 記事本文を取得してエンリッチ =====
    # ペルソナスコア上位から本文を取得するため、順序をSTEP2の後に移動
    logger.info("\n[STEP 3] 記事本文取得")
    news_items = enrich_news(news_items, max_items=10)

    # 重複防止: 過去7日のURL / 過去14日の類似トピックを除外
    news_items = _dedup_filter(news_items, pipeline="long")

    # ===== STEP 4: AI スクリプト生成 =====
    logger.info("\n[STEP 4] AIスクリプト生成")
    if not config.anthropic_api_key:
        logger.error("ANTHROPIC_API_KEY が設定されていません")
        result["status"] = "failed"
        result["error"] = "API key missing"
        return result

    script_data = generate_radio_script(
        news_items=news_items,
        api_key=config.anthropic_api_key,
        date_str=date_str,
        provider=config.ai_provider,
        model=config.ai_model,
        openai_api_key=config.openai_api_key,
    )

    # スクリプトを保存
    script_path = os.path.join(output_dir, "script.json")
    with open(script_path, "w", encoding="utf-8") as f:
        json.dump(script_data, f, ensure_ascii=False, indent=2)
    logger.info(f"スクリプト保存: {script_path}")

    result["title"] = script_data.get("title", "")
    result["script_path"] = script_path

    # ===== STEP 5: 音声合成 =====
    logger.info("\n[STEP 5] 音声合成 (edge-tts)")
    full_text = get_full_script_text(script_data)
    audio_path = os.path.join(output_dir, "narration.mp3")

    generate_audio(
        full_text=full_text,
        output_path=audio_path,
        voice=config.tts_voice,
        rate=config.tts_rate,
    )
    result["audio_path"] = audio_path

    # 音声長を取得してチャプターを計算
    import subprocess as _sp
    _dur = _sp.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", audio_path],
        capture_output=True, text=True,
    )
    try:
        _audio_duration = float(_dur.stdout.strip())
        chapters = _calc_chapters(script_data, _audio_duration)
        logger.info(f"チャプター生成: {len(chapters)}件")
    except Exception:
        chapters = None

    # ===== STEP 6: サムネイル生成 =====
    logger.info("\n[STEP 6] サムネイル生成")
    thumbnail_path = os.path.join(output_dir, "thumbnail.jpg")
    create_thumbnail(
        script_data=script_data,
        output_path=thumbnail_path,
        date_str=date_str,
        pexels_api_key=os.environ.get("PEXELS_API_KEY"),
    )
    result["thumbnail_path"] = thumbnail_path

    # ===== STEP 7: 動画生成 =====
    logger.info("\n[STEP 7] 動画生成")
    video_path = os.path.join(output_dir, f"radio_{date_key}.mp4")

    # BGM (assets/bgm.mp3 があれば使用)
    bgm_path = os.path.join(config.assets_dir, "bgm.mp3")
    if not os.path.exists(bgm_path):
        bgm_path = None
        logger.info("BGM未設定 (assets/bgm.mp3 を配置すると使用されます)")

    generate_video(
        script_data=script_data,
        audio_path=audio_path,
        output_path=video_path,
        date_str=date_str,
        episode_num=episode_num,
        bgm_path=bgm_path,
        pexels_api_key=os.environ.get("PEXELS_API_KEY"),
    )
    result["video_path"] = video_path

    # ===== STEP 8: YouTube アップロード =====
    if not skip_upload:
        logger.info("\n[STEP 8] YouTubeアップロード")

        upload_func = simulate_upload if simulate else upload_video

        upload_result = upload_func(
            video_path=video_path,
            title=script_data.get("title", f"{date_str} テック速報"),
            description=script_data.get("description", ""),
            tags=script_data.get("tags", config.youtube_tags),
            category_id=config.youtube_category_id,
            privacy_status=config.youtube_privacy,
            thumbnail_path=thumbnail_path,
            client_secrets_file=config.youtube_client_secrets_file,
            chapters=chapters,
            podcast_url=config.r2_public_url.rstrip("/") + "/feed.xml" if config.r2_public_url else "",
        )

        result["youtube"] = upload_result
        main_video_url = upload_result.get("url", "")
        logger.info(f"YouTube URL: {main_video_url}")

        # フィードバックループ用: アップロード情報を記録
        if upload_result.get("video_id") and upload_result.get("video_id") != "SIMULATED_ID_12345":
            _top_persona_score = sum(
                item.get("persona_score", 5) for item in news_items[:3]
            ) / min(3, len(news_items))
            _used_headlines = [seg.get("headline", "") for seg in script_data.get("segments", [])]
            _log_upload(
                video_id=upload_result["video_id"],
                title=script_data.get("title", ""),
                persona_score=_top_persona_score,
                pipeline="long",
                segments=_used_headlines,
            )
    else:
        main_video_url = ""
        logger.info("\n[STEP 8] YouTubeアップロード スキップ")

    # ===== STEP 9: Podcast (Spotify) アップロード =====
    if config.podcast_enabled and config.r2_access_key_id:
        logger.info("\n[STEP 9] Podcast アップロード (Spotify for Podcasters)")
        try:
            podcast_result = upload_podcast_episode(
                audio_path=audio_path,
                title=script_data.get("title", f"テック速報 {date_str}"),
                description=script_data.get("description", ""),
                episode_num=episode_num,
                endpoint=config.r2_endpoint,
                access_key=config.r2_access_key_id,
                secret_key=config.r2_secret_access_key,
                bucket=config.r2_bucket,
                public_url=config.r2_public_url,
                podcast_title=config.podcast_title,
                podcast_description=config.podcast_description,
                podcast_email=config.podcast_email,
                podcast_cover_url=config.podcast_cover_url,
            )
            result["podcast"] = podcast_result
            logger.info(f"Podcast RSS: {podcast_result['feed_url']}")
        except Exception as e:
            logger.error(f"Podcast アップロード失敗 (メイン動画には影響なし): {e}")

    # ===== STEP 10: Shorts 生成 & アップロード =====
    if config.generate_shorts:
        logger.info("\n[STEP 10] Shorts 生成")
        try:
            # スクリプト生成
            shorts_data = generate_shorts_script(
                script_data=script_data,
                api_key=config.anthropic_api_key,
                provider=config.ai_provider,
                model=config.ai_model,
                openai_api_key=config.openai_api_key,
            )

            # 音声生成 (ナナミ一人語り)
            shorts_audio_path = os.path.join(output_dir, "shorts_narration.mp3")
            generate_audio(
                full_text=f"[NANAMI:intro] {shorts_data['shorts_script']}",
                output_path=shorts_audio_path,
                rate_offset=30,
            )

            # 動画生成
            shorts_video_path = os.path.join(output_dir, f"shorts_{date_key}.mp4")
            _shorts_bgm = bgm_path if bgm_path else None
            generate_shorts_video(
                shorts_data=shorts_data,
                audio_path=shorts_audio_path,
                output_path=shorts_video_path,
                fal_api_key=config.fal_api_key or None,
                pexels_api_key=os.environ.get("PEXELS_API_KEY"),
                bgm_path=_shorts_bgm,
            )
            result["shorts_video_path"] = shorts_video_path
            logger.info(f"Shorts 動画: {shorts_video_path}")

            # YouTube アップロード
            if not skip_upload:
                shorts_title = shorts_data["shorts_title"][:45] + " #Shorts"
                hook  = shorts_data.get("shorts_hook", "")
                script = shorts_data.get("shorts_script", "")
                main_link = f"\n\n▶ フル動画はこちら → {main_video_url}" if main_video_url else ""
                shorts_desc = (
                    f"{hook}\n\n{script}{main_link}\n\n"
                    "#Shorts #テック速報 #AI #ITニュース #テクノロジー #生成AI"
                )
                shorts_upload = upload_func(
                    video_path=shorts_video_path,
                    title=shorts_title[:100],
                    description=shorts_desc,
                    tags=["AI", "テック速報", "ITニュース", "Shorts", "生成AI", "テクノロジー"],
                    category_id=config.youtube_category_id,
                    privacy_status=config.youtube_privacy,
                    client_secrets_file=config.youtube_client_secrets_file,
                )
                result["shorts_youtube"] = shorts_upload
                logger.info(f"Shorts YouTube URL: {shorts_upload.get('url', '')}")

                # フィードバックループ用: Shorts アップロード情報を記録
                if shorts_upload.get("video_id") and shorts_upload.get("video_id") != "SIMULATED_ID_12345":
                    _shorts_persona = news_items[0].get("persona_score", 5) if news_items else 5
                    _log_upload(
                        video_id=shorts_upload["video_id"],
                        title=shorts_data.get("shorts_title", ""),
                        persona_score=_shorts_persona,
                        pipeline="shorts",
                        segments=[shorts_data.get("shorts_hook", "")],
                    )

                # Shorts にメイン動画への誘導コメントを投稿
                if main_video_url and not simulate:
                    shorts_video_id = shorts_upload.get("video_id", "")
                    if shorts_video_id:
                        comment_text = (
                            f"▶ この話の詳細解説はこちら！\n{main_video_url}\n\n"
                            "チャンネル登録 & 通知ONで毎朝5時の最新テックニュースをゲット🔔"
                        )
                        post_comment(config.youtube_client_secrets_file, shorts_video_id, comment_text)
                        logger.info("Shorts誘導コメント投稿完了")

        except Exception as e:
            logger.error(f"Shorts 生成失敗 (メイン動画には影響なし): {e}")

    # ===== 使用済みニュース・トピックを記録 =====
    _top_news = sorted(news_items, key=lambda x: x.get("score", 0), reverse=True)[:3]
    _used_headlines = [seg.get("headline", "") for seg in script_data.get("segments", [])]
    _dedup_mark(_top_news, _used_headlines, pipeline="long")

    # ===== エピソードカウンターを更新 =====
    with open("episode_counter.json", "w") as f:
        json.dump({"count": episode_num, "last_run": now.isoformat()}, f)

    result["status"] = "success"
    logger.info(f"\n{'='*50}")
    logger.info(f"  完了！エピソード #{episode_num:04d}")
    logger.info(f"  動画: {video_path}")
    if "youtube" in result:
        logger.info(f"  YouTube: {result['youtube'].get('url', '')}")
    if "shorts_youtube" in result:
        logger.info(f"  Shorts:  {result['shorts_youtube'].get('url', '')}")
    logger.info(f"{'='*50}\n")

    return result


def run_shorts_pipeline(simulate: bool = False, skip_upload: bool = False) -> dict:
    """
    Shorts 単体パイプライン (12:00 / 18:00 用)
    メイン動画は生成せず、Shorts のみ生成・アップロード。

    フロー:
      1. ニュース収集
      2. 記事エンリッチ
      3. Shorts スクリプト生成 (ニュース直接入力)
      4. 音声合成
      5. Shorts 動画生成
      6. YouTube アップロード
    """
    now      = datetime.now()
    date_str = now.strftime("%Y年%m月%d日")
    date_key = now.strftime("%Y%m%d%H%M")   # 時分まで含めて同日複数回の衝突を防ぐ

    output_dir = os.path.join(config.output_dir, f"shorts_{date_key}")
    os.makedirs(output_dir, exist_ok=True)

    result = {"date": date_str, "status": "running", "mode": "shorts_only"}
    logger.info(f"{'='*50}")
    logger.info(f"  Shorts 単体パイプライン  {date_str}")
    logger.info(f"{'='*50}")

    # ── 1. ニュース収集 ──
    logger.info("\n[STEP 1] ニュース収集")
    news_items = collect_all_news()
    if not news_items:
        result["status"] = "failed"
        result["error"] = "ニュース取得失敗"
        return result

    # ── 2. ペルソナフィルタリング ──
    logger.info("\n[STEP 2] ペルソナフィルタリング")
    news_items = _persona_filter(
        news_items,
        api_key=config.anthropic_api_key,
        provider=config.ai_provider,
        model="",
        openai_api_key=config.openai_api_key,
    )

    # ── 3. エンリッチ ──
    logger.info("\n[STEP 3] 記事本文取得")
    news_items = enrich_news(news_items, max_items=5)

    # ── 4. Shorts スクリプト生成 ──
    logger.info("\n[STEP 4] Shorts スクリプト生成")
    shorts_data = generate_shorts_from_news(
        news_items=news_items,
        api_key=config.anthropic_api_key,
        provider=config.ai_provider,
        model=config.ai_model,
        openai_api_key=config.openai_api_key,
    )

    # ── 5. 音声合成 ──
    logger.info("\n[STEP 5] 音声合成")
    audio_path = os.path.join(output_dir, "shorts_narration.mp3")
    generate_audio(
        full_text=f"[NANAMI:intro] {shorts_data['shorts_script']}",
        output_path=audio_path,
        rate_offset=30,
    )

    # ── 6. Shorts 動画生成 ──
    logger.info("\n[STEP 6] Shorts 動画生成")
    video_path = os.path.join(output_dir, f"shorts_{date_key}.mp4")
    _bgm_path = os.path.join(config.assets_dir, "bgm.mp3")
    generate_shorts_video(
        shorts_data=shorts_data,
        audio_path=audio_path,
        output_path=video_path,
        fal_api_key=config.fal_api_key or None,
        pexels_api_key=os.environ.get("PEXELS_API_KEY"),
        bgm_path=_bgm_path if os.path.exists(_bgm_path) else None,
    )
    result["shorts_video_path"] = video_path

    # ── 7. YouTube アップロード ──
    if not skip_upload:
        logger.info("\n[STEP 7] YouTube アップロード")
        upload_func = simulate_upload if simulate else upload_video
        title  = shorts_data["shorts_title"][:45] + " #Shorts"
        hook   = shorts_data.get("shorts_hook", "")
        script = shorts_data.get("shorts_script", "")
        desc   = (
            f"{hook}\n\n{script}\n\n"
            "#Shorts #テック速報 #AI #ITニュース #テクノロジー #生成AI"
        )
        upload_result = upload_func(
            video_path=video_path,
            title=title[:100],
            description=desc,
            tags=["AI", "テック速報", "ITニュース", "Shorts", "生成AI", "テクノロジー"],
            category_id=config.youtube_category_id,
            privacy_status=config.youtube_privacy,
            client_secrets_file=config.youtube_client_secrets_file,
        )
        result["shorts_youtube"] = upload_result
        logger.info(f"Shorts URL: {upload_result.get('url', '')}")

        # フィードバックループ用: Shorts アップロード情報を記録
        if upload_result.get("video_id") and upload_result.get("video_id") != "SIMULATED_ID_12345":
            _shorts_persona = news_items[0].get("persona_score", 5) if news_items else 5
            _log_upload(
                video_id=upload_result["video_id"],
                title=shorts_data.get("shorts_title", ""),
                persona_score=_shorts_persona,
                pipeline="shorts",
                segments=[shorts_data.get("shorts_hook", "")],
            )

    result["status"] = "success"
    logger.info(f"\n{'='*50}")
    logger.info(f"  Shorts 完了！")
    logger.info(f"  動画: {video_path}")
    if "shorts_youtube" in result:
        logger.info(f"  YouTube: {result['shorts_youtube'].get('url', '')}")
    logger.info(f"{'='*50}\n")
    return result


def run_feedback_pipeline():
    """
    フィードバックループを実行。
    - 48時間以上経過した動画の YouTube Analytics を取得
    - AI がペルソナ定義を分析・改善
    - 次回以降のスコアリングに自動反映
    """
    logger.info("=" * 50)
    logger.info("  フィードバックループ実行")
    logger.info("=" * 50)
    _run_feedback(
        api_key=config.anthropic_api_key,
        provider=config.ai_provider,
        client_secrets_file=config.youtube_client_secrets_file,
        openai_api_key=config.openai_api_key,
    )
    logger.info("フィードバックループ完了")


def main():
    parser = argparse.ArgumentParser(description="AIラジオニュース自動生成・YouTube投稿")
    parser.add_argument("--simulate",   action="store_true", help="YouTubeアップロードをシミュレート")
    parser.add_argument("--skip-upload",action="store_true", help="アップロードをスキップ")
    parser.add_argument("--output-dir", type=str,            help="出力ディレクトリ")
    parser.add_argument("--episode",    type=int,            help="エピソード番号")
    parser.add_argument("--shorts",     action="store_true", help="Shorts動画のみ生成・投稿 (メイン動画はスキップ)")
    parser.add_argument("--feedback",   action="store_true", help="フィードバックループを実行してペルソナ定義を改善")
    args = parser.parse_args()

    if args.feedback:
        run_feedback_pipeline()
        sys.exit(0)

    if args.shorts:
        result = run_shorts_pipeline(
            simulate=args.simulate,
            skip_upload=args.skip_upload,
        )
    else:
        result = run_pipeline(
            simulate=args.simulate,
            output_dir=args.output_dir,
            episode_num=args.episode,
            skip_upload=args.skip_upload,
        )

    if result["status"] == "success":
        if args.shorts:
            print(f"\n✅ Shorts完了! 動画: {result.get('shorts_video_path', '')}")
            if "shorts_youtube" in result:
                print(f"📱 Shorts URL: {result['shorts_youtube'].get('url', '')}")
        else:
            print(f"\n✅ 成功! 動画: {result.get('video_path', '')}")
            if "youtube" in result:
                print(f"📺 YouTube: {result['youtube'].get('url', '')}")
        sys.exit(0)
    else:
        print(f"\n❌ 失敗: {result.get('error', '不明なエラー')}")
        sys.exit(1)


if __name__ == "__main__":
    main()
