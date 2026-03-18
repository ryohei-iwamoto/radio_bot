"""
動画生成モジュール
MoviePy + PIL を使用してYouTube用動画を生成
Pexels APIからストック動画を背景として使用
"""
import os
import re
import json
import logging
import requests
import numpy as np

# Pillow 10+ で PIL.Image.ANTIALIAS が削除されたため moviepy 1.0.3 の resize が失敗する対策
import PIL.Image
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
import moviepy.editor as mp
from moviepy.audio.AudioClip import AudioArrayClip
from moviepy.video.VideoClip import ImageClip, ColorClip
from moviepy.video.compositing.CompositeVideoClip import CompositeVideoClip
from moviepy.video.fx.all import fadein, fadeout

logger = logging.getLogger(__name__)


# ===== カラー定義 =====
COLORS = {
    "bg_dark": (8, 10, 25),
    "bg_panel": (15, 20, 50),
    "accent_cyan": (0, 212, 255),
    "accent_gold": (255, 215, 0),
    "text_white": (255, 255, 255),
    "text_gray": (180, 190, 210),
    "text_dim": (100, 120, 160),
    "ticker_bg": (0, 30, 80),
    "red": (255, 60, 60),
    "green": (60, 220, 100),
    "overlay_dark": (0, 0, 0),  # テキスト背景用の半透明オーバーレイ
}

WIDTH = 1920
HEIGHT = 1080

# Pexels 動画キャッシュディレクトリ
PEXELS_CACHE_DIR = Path(__file__).parent.parent / "assets" / "pexels_cache"


# ===== Pexels API =====

def fetch_pexels_video(query: str, api_key: str, min_duration: int = 30) -> Optional[str]:
    """
    Pexels APIから動画を検索してダウンロード、キャッシュパスを返す
    """
    PEXELS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # クエリからキャッシュファイル名を作成
    safe_query = re.sub(r"[^\w]", "_", query)[:40]
    cache_path = PEXELS_CACHE_DIR / f"{safe_query}.mp4"

    if cache_path.exists():
        logger.info(f"Pexelsキャッシュ使用: {cache_path}")
        return str(cache_path)

    try:
        headers = {"Authorization": api_key}
        params = {
            "query": query,
            "per_page": 10,
            "orientation": "landscape",
            "size": "large",
        }
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            headers=headers,
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        videos = data.get("videos", [])
        if not videos:
            logger.warning(f"Pexels: '{query}' で動画が見つかりません")
            return None

        # min_duration 以上の動画を優先
        long_videos = [v for v in videos if v.get("duration", 0) >= min_duration]
        target = long_videos[0] if long_videos else videos[0]

        # HD (1920x1080) または最大サイズのファイルを取得
        video_files = target.get("video_files", [])
        hd_files = [f for f in video_files if f.get("width", 0) >= 1920]
        if not hd_files:
            hd_files = sorted(video_files, key=lambda f: f.get("width", 0), reverse=True)
        if not hd_files:
            return None

        video_url = hd_files[0]["link"]
        logger.info(f"Pexels動画ダウンロード: {query} -> {video_url[:60]}...")

        video_resp = requests.get(video_url, timeout=60, stream=True)
        video_resp.raise_for_status()
        with open(cache_path, "wb") as f:
            for chunk in video_resp.iter_content(chunk_size=1024 * 1024):
                f.write(chunk)

        logger.info(f"Pexels動画保存完了: {cache_path}")
        return str(cache_path)

    except Exception as e:
        logger.warning(f"Pexels動画取得失敗 ({query}): {e}")
        return None


def get_background_video(keywords: List[str], api_key: str, duration: float) -> Optional[mp.VideoFileClip]:
    """
    キーワードリストから背景動画を取得してループ/トリムして返す
    """
    # 試すクエリ順: トピック固有 → 汎用フォールバック
    queries = keywords + ["technology news", "finance market", "city night", "abstract tech"]

    for query in queries:
        path = fetch_pexels_video(query, api_key)
        if path:
            try:
                clip = mp.VideoFileClip(path).without_audio()
                # 必要な長さにループ
                if clip.duration < duration:
                    n_loops = int(duration / clip.duration) + 1
                    clip = mp.concatenate_videoclips([clip] * n_loops)
                clip = clip.subclip(0, duration)
                # 1920x1080 にリサイズ (PIL.LANCZOS を直接使用して moviepy の ANTIALIAS 依存を回避)
                clip = clip.fl_image(
                    lambda f: np.array(Image.fromarray(f).resize((WIDTH, HEIGHT), Image.LANCZOS))
                )
                return clip
            except Exception as e:
                logger.warning(f"動画クリップ読み込み失敗 ({path}): {e}")
                continue

    return None


# ===== フォント =====

def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    font_candidates = [
        "C:/Windows/Fonts/YuGothM.ttc",
        "C:/Windows/Fonts/YuGothB.ttc",
        "C:/Windows/Fonts/meiryo.ttc",
        "C:/Windows/Fonts/msgothic.ttc",
        "C:/Windows/Fonts/arial.ttf",
    ]
    if bold:
        font_candidates = [
            "C:/Windows/Fonts/YuGothB.ttc",
            "C:/Windows/Fonts/meiryob.ttc",
            "C:/Windows/Fonts/YuGothM.ttc",
        ] + font_candidates

    for path in font_candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


# ===== テキスト折り返し =====

def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> List[str]:
    lines = []
    current_line = ""
    for char in text:
        test_line = current_line + char
        bbox = font.getbbox(test_line)
        if bbox[2] - bbox[0] > max_width:
            if current_line:
                lines.append(current_line)
            current_line = char
        else:
            current_line = test_line
    if current_line:
        lines.append(current_line)
    return lines


# ===== オーバーレイ画像描画 =====

def create_overlay_image(
    frame_type: str,
    frame_data: dict,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> np.ndarray:
    """
    背景動画の上に重ねるテキストオーバーレイ画像を生成 (RGBA)
    背景動画がある場合は透明背景、ない場合は塗りつぶし背景
    """
    use_transparent = frame_data.get("has_bg_video", False)

    if use_transparent:
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    else:
        img = Image.new("RGBA", (width, height), (*COLORS["bg_dark"], 255))

    draw = ImageDraw.Draw(img)

    date_str = frame_data.get("date_str", "")
    episode_num = frame_data.get("episode_num", 1)
    alpha_panel = 200  # パネル透明度

    if frame_type == "intro":
        _draw_intro_overlay(draw, frame_data, alpha_panel)

    elif frame_type == "segment":
        _draw_segment_overlay(draw, frame_data, alpha_panel)

    elif frame_type == "outro":
        _draw_outro_overlay(draw, frame_data, alpha_panel)

    return np.array(img)


def _draw_rounded_rect(draw: ImageDraw.Draw, xy: tuple, fill: tuple, radius: int = 12):
    """角丸矩形を描画 (RGBA対応)"""
    x0, y0, x1, y1 = xy
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill)


def _draw_intro_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    alpha_panel = alpha

    # 上部: ロゴバー
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha_panel), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(42, bold=True)
    draw.text((50, 20), "⚡ AIテックマネー速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

    # 中央: メインタイトルパネル
    panel_top = 130
    panel_bot = 460
    _draw_rounded_rect(
        draw, (80, panel_top, WIDTH - 80, panel_bot),
        (0, 0, 0, int(alpha_panel * 0.85)),
        radius=16,
    )
    # 左アクセントライン
    draw.rectangle([(80, panel_top), (88, panel_bot)], fill=(*COLORS["accent_cyan"], 255))

    title_font = load_font(76, bold=True)
    draw.text((120, panel_top + 30), "AIテックマネー速報", fill=(*COLORS["accent_cyan"], 255), font=title_font)

    date_font = load_font(46)
    draw.text((120, panel_top + 125), data.get("date_str", ""), fill=(*COLORS["accent_gold"], 255), font=date_font)

    # ハイライト
    hl_font = load_font(34)
    y = panel_top + 210
    for i, hl in enumerate(data.get("highlights", [])[:5], 1):
        draw.text((120, y), f"▶  {hl[:55]}", fill=(*COLORS["text_white"], 230), font=hl_font)
        y += 48

    # 下部ティッカー
    _draw_ticker(draw, data.get("ticker_text", ""), alpha)


def _draw_segment_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    # ヘッダーバー
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(38, bold=True)
    draw.text((50, 22), "⚡ AIテックマネー速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

    font_date = load_font(26)
    date_text = f"#{data.get('episode_num', 1):04d}  {data.get('date_str', '')}"
    bbox = draw.textbbox((0, 0), date_text, font=font_date)
    text_w = bbox[2] - bbox[0]
    draw.text((WIDTH - text_w - 50, 30), date_text, fill=(*COLORS["text_gray"], 255), font=font_date)

    # トピックバッジ
    badge_font = load_font(28, bold=True)
    badge_text = f"TOPIC {data.get('topic_num', 1)}/{data.get('total_topics', 3)}"
    _draw_rounded_rect(draw, (50, 105, 290, 150), (*COLORS["accent_gold"], 230), radius=8)
    draw.text((65, 113), badge_text, fill=(*COLORS["bg_dark"], 255), font=badge_font)

    # 見出しパネル
    headline = data.get("headline", "")
    headline_font = load_font(58, bold=True)
    headline_lines = wrap_text(headline, headline_font, WIDTH - 140)

    panel_height = 90 + len(headline_lines[:2]) * 72
    _draw_rounded_rect(
        draw, (50, 160, WIDTH - 50, 160 + panel_height),
        (0, 0, 0, 190), radius=12,
    )
    y = 172
    for line in headline_lines[:2]:
        draw.text((70, y), line, fill=(*COLORS["text_white"], 255), font=headline_font)
        y += 72

    draw.rectangle([(70, y + 8), (420, y + 12)], fill=(*COLORS["accent_cyan"], 255))
    y += 28

    # スクリプトプレビューパネル
    preview_text = data.get("script_preview", "")
    if preview_text:
        preview_font = load_font(33)
        preview_lines = wrap_text(preview_text[:220], preview_font, WIDTH - 140)
        preview_panel_top = y + 10
        preview_panel_bot = preview_panel_top + len(preview_lines[:5]) * 46 + 24
        _draw_rounded_rect(
            draw, (50, preview_panel_top, WIDTH - 50, preview_panel_bot),
            (0, 10, 40, 180), radius=10,
        )
        yp = preview_panel_top + 12
        for line in preview_lines[:5]:
            draw.text((70, yp), line, fill=(*COLORS["text_gray"], 240), font=preview_font)
            yp += 46

    # キーポイント
    key_point = data.get("key_point", "")
    if key_point:
        kp_font = load_font(30, bold=True)
        _draw_rounded_rect(draw, (50, HEIGHT - 220, WIDTH - 50, HEIGHT - 150), (0, 50, 100, 200), radius=10)
        draw.rectangle([(50, HEIGHT - 220), (60, HEIGHT - 150)], fill=(*COLORS["accent_cyan"], 255))
        draw.text((80, HEIGHT - 206), f"POINT: {key_point[:80]}", fill=(*COLORS["accent_cyan"], 255), font=kp_font)

    # お金角度
    money_angle = data.get("money_angle", "")
    if money_angle:
        money_font = load_font(28)
        _draw_rounded_rect(draw, (50, HEIGHT - 140, WIDTH - 50, HEIGHT - 75), (0, 40, 20, 200), radius=10)
        draw.rectangle([(50, HEIGHT - 140), (60, HEIGHT - 75)], fill=(*COLORS["green"], 255))
        draw.text((75, HEIGHT - 128), f"💰 {money_angle[:90]}", fill=(*COLORS["green"], 255), font=money_font)

    # ティッカー
    _draw_ticker(draw, data.get("ticker_text", ""), alpha)


def _draw_outro_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(38, bold=True)
    draw.text((50, 22), "⚡ AIテックマネー速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

    # センターパネル
    _draw_rounded_rect(draw, (150, 220, WIDTH - 150, 620), (0, 0, 0, 200), radius=20)

    outro_font = load_font(56, bold=True)
    text = "ご視聴ありがとうございました！"
    bbox = draw.textbbox((0, 0), text, font=outro_font)
    x = (WIDTH - (bbox[2] - bbox[0])) // 2
    draw.text((x, 280), text, fill=(*COLORS["text_white"], 255), font=outro_font)

    sub_font = load_font(42)
    for i, line in enumerate([
        "チャンネル登録 & いいね お願いします 🙏",
        "通知をONにして最新情報をゲット！",
    ]):
        bbox = draw.textbbox((0, 0), line, font=sub_font)
        x = (WIDTH - (bbox[2] - bbox[0])) // 2
        color = COLORS["accent_gold"] if i == 0 else COLORS["text_gray"]
        draw.text((x, 390 + i * 70), line, fill=(*color, 255), font=sub_font)

    _draw_ticker(draw, data.get("ticker_text", ""), alpha)


def _draw_ticker(draw: ImageDraw.Draw, ticker_text: str, alpha: int):
    ticker_y = HEIGHT - 60
    draw.rectangle([(0, ticker_y), (WIDTH, HEIGHT)], fill=(*COLORS["ticker_bg"], alpha))
    draw.rectangle([(0, ticker_y), (WIDTH, ticker_y + 3)], fill=(*COLORS["accent_cyan"], 255))

    badge_font = load_font(22, bold=True)
    _draw_rounded_rect(draw, (10, ticker_y + 8, 110, HEIGHT - 8), (*COLORS["accent_cyan"], 230), radius=6)
    draw.text((20, ticker_y + 15), "LIVE", fill=(*COLORS["bg_dark"], 255), font=badge_font)

    ticker_font = load_font(24)
    draw.text((130, ticker_y + 15), ticker_text[:120], fill=(*COLORS["text_white"], 230), font=ticker_font)


# ===== 字幕サポート =====

def load_subtitles(audio_path: str) -> List[dict]:
    """音声ファイルと同ディレクトリの subtitles.json を読み込む"""
    import json
    subtitles_path = os.path.join(os.path.dirname(audio_path), "subtitles.json")
    if not os.path.exists(subtitles_path):
        return []
    try:
        with open(subtitles_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"字幕ファイル読み込み失敗: {e}")
        return []


def find_active_subtitle(subtitles: List[dict], t: float) -> Optional[dict]:
    """時刻 t に対応する字幕エントリを返す"""
    for sub in subtitles:
        if sub["start"] <= t < sub["end"]:
            return sub
    return None


def render_subtitle_on_frame(frame: np.ndarray, subtitle: dict) -> np.ndarray:
    """フレームに字幕を合成して返す (numpy array → numpy array)"""
    img = Image.fromarray(frame, "RGB").convert("RGBA")
    draw = ImageDraw.Draw(img)

    speaker = subtitle.get("speaker", "NANAMI")
    speaker_name = subtitle.get("speaker_name", "ナナミ")
    text = subtitle.get("text", "")

    # スピーカーカラー
    speaker_color = COLORS["accent_cyan"] if speaker == "NANAMI" else COLORS["accent_gold"]

    font_sub = load_font(38)
    font_name = load_font(28, bold=True)

    # テキスト折り返し (最大3行)
    sub_lines = wrap_text(text, font_sub, WIDTH - 300)[:3]

    line_h = 47
    bar_h = max(72, len(sub_lines) * line_h + 26)
    # ティッカーバー (下60px) のすぐ上に配置
    bar_bot = HEIGHT - 65
    bar_top = bar_bot - bar_h

    # 背景パネル
    _draw_rounded_rect(draw, (20, bar_top, WIDTH - 20, bar_bot), (0, 0, 0, 200), radius=10)
    # 左アクセントライン
    draw.rectangle([(20, bar_top), (28, bar_bot)], fill=(*speaker_color, 255))

    # スピーカー名バッジ
    name_bbox = draw.textbbox((0, 0), speaker_name, font=font_name)
    name_w = name_bbox[2] - name_bbox[0]
    badge_x1 = 36
    badge_x2 = badge_x1 + name_w + 20
    _draw_rounded_rect(draw, (badge_x1, bar_top + 12, badge_x2, bar_top + 12 + 34), (*speaker_color, 220), radius=6)
    draw.text((badge_x1 + 8, bar_top + 15), speaker_name, fill=(*COLORS["bg_dark"], 255), font=font_name)

    # 字幕テキスト本文
    text_x = badge_x2 + 18
    text_y = bar_top + 13
    for line in sub_lines:
        draw.text((text_x, text_y), line, fill=(255, 255, 255, 255), font=font_sub)
        text_y += line_h

    return np.array(img.convert("RGB"))


# ===== フォールバック用背景 (Pexels失敗時) =====

def create_solid_background_frame(width: int = WIDTH, height: int = HEIGHT) -> np.ndarray:
    img = Image.new("RGB", (width, height), COLORS["bg_dark"])
    draw = ImageDraw.Draw(img)
    top_color = np.array(COLORS["bg_dark"])
    bottom_color = np.array([20, 30, 70])
    for y in range(height):
        ratio = y / height
        color = tuple((top_color * (1 - ratio) + bottom_color * ratio).astype(int))
        draw.line([(0, y), (width, y)], fill=color)
    return np.array(img)


# ===== メイン動画生成 =====

def generate_video(
    script_data: dict,
    audio_path: str,
    output_path: str,
    date_str: str,
    episode_num: int = 1,
    fps: int = 30,
    bgm_path: Optional[str] = None,
    pexels_api_key: Optional[str] = None,
) -> str:
    """
    スクリプトデータと音声から動画を生成

    Args:
        script_data: スクリプトデータ
        audio_path: 音声ファイルのパス (.mp3)
        output_path: 出力動画パス (.mp4)
        date_str: 表示用日付文字列
        episode_num: エピソード番号
        bgm_path: BGM音楽ファイルパス (オプション)
        pexels_api_key: Pexels APIキー (環境変数 PEXELS_API_KEY からも取得可)
    Returns:
        出力ファイルパス
    """
    logger.info(f"動画生成開始: {output_path}")

    if pexels_api_key is None:
        pexels_api_key = os.environ.get("PEXELS_API_KEY")

    main_audio = mp.AudioFileClip(audio_path)
    total_duration = main_audio.duration
    logger.info(f"音声長: {total_duration:.1f}秒 ({total_duration/60:.1f}分)")

    segments = script_data.get("segments", [])
    total_topics = len(segments)

    ticker_topics = " | ".join([seg.get("headline", "") for seg in segments])
    ticker_text = f"本日のニュース: {ticker_topics} | チャンネル登録お願いします！"

    highlights = [seg.get("headline", "") for seg in segments[:5]]

    intro_duration = 30.0
    outro_duration = 30.0
    segment_total = total_duration - intro_duration - outro_duration
    segment_duration = segment_total / max(total_topics, 1)

    # ===== 字幕の読み込み =====
    subtitles = load_subtitles(audio_path)
    logger.info(f"字幕エントリ: {len(subtitles)}件 {'(字幕なし)' if not subtitles else ''}")

    # ===== Pexels背景動画の準備 =====
    use_pexels = bool(pexels_api_key)
    logger.info(f"Pexels背景動画: {'有効' if use_pexels else '無効 (APIキーなし)'}")

    def make_clip_with_bg(
        bg_keywords: List[str],
        overlay_type: str,
        overlay_data: dict,
        duration: float,
        clip_start_time: float = 0.0,
        subtitles: Optional[List[dict]] = None,
    ) -> mp.VideoClip:
        overlay_data["has_bg_video"] = use_pexels
        overlay_arr = create_overlay_image(overlay_type, overlay_data)
        overlay_img = Image.fromarray(overlay_arr, "RGBA")
        overlay_rgb = np.array(overlay_img.convert("RGB"))
        overlay_alpha = np.array(overlay_img.split()[3]) / 255.0  # (H, W)

        if use_pexels:
            bg_clip = get_background_video(bg_keywords, pexels_api_key, duration)
        else:
            bg_clip = None

        if bg_clip is not None:
            # 背景動画にオーバーレイを合成 → さらに字幕を重ねる
            def make_frame(t):
                bg_frame = bg_clip.get_frame(t).astype(np.float32)
                ov = overlay_rgb.astype(np.float32)
                alpha_3d = overlay_alpha[:, :, np.newaxis]
                composited = (bg_frame * (1 - alpha_3d) + ov * alpha_3d).astype(np.uint8)
                if subtitles:
                    sub = find_active_subtitle(subtitles, clip_start_time + t)
                    if sub:
                        composited = render_subtitle_on_frame(composited, sub)
                return composited

            clip = mp.VideoClip(make_frame, duration=duration)
        else:
            # Pexels失敗時: 単色背景 + オーバーレイ
            bg_arr = create_solid_background_frame()
            static_frame = (
                bg_arr.astype(np.float32) * (1 - overlay_alpha[:, :, np.newaxis])
                + overlay_rgb.astype(np.float32) * overlay_alpha[:, :, np.newaxis]
            ).astype(np.uint8)

            if subtitles:
                def make_frame(t):
                    sub = find_active_subtitle(subtitles, clip_start_time + t)
                    if sub:
                        return render_subtitle_on_frame(static_frame, sub)
                    return static_frame
                clip = mp.VideoClip(make_frame, duration=duration)
            else:
                clip = ImageClip(static_frame, duration=duration)

        return clip

    clips = []
    clip_start_time = 0.0

    # イントロ
    logger.info("イントロクリップ生成中...")
    intro_data = {
        "channel_name": script_data.get("title", "AIテックマネー速報"),
        "date_str": date_str,
        "highlights": highlights,
        "ticker_text": ticker_text,
        "episode_num": episode_num,
    }
    intro_clip = make_clip_with_bg(
        ["news studio", "technology broadcast"],
        "intro", intro_data, intro_duration,
        clip_start_time=clip_start_time,
        subtitles=subtitles or None,
    ).fx(fadein, 1.0)
    clips.append(intro_clip)
    clip_start_time += intro_duration

    # セグメント
    for i, seg in enumerate(segments, 1):
        logger.info(f"セグメント {i}/{total_topics} クリップ生成中...")
        headline = seg.get("headline", "")
        seg_keywords = _headline_to_keywords(headline)

        seg_data = {
            "date_str": date_str,
            "episode_num": episode_num,
            "headline": headline,
            "script_preview": seg.get("script", "")[:220],
            "topic_num": i,
            "total_topics": total_topics,
            "key_point": seg.get("key_point", ""),
            "money_angle": seg.get("money_angle", ""),
            "ticker_text": ticker_text,
        }
        seg_clip = make_clip_with_bg(
            seg_keywords, "segment", seg_data, segment_duration,
            clip_start_time=clip_start_time,
            subtitles=subtitles or None,
        )
        clips.append(seg_clip)
        clip_start_time += segment_duration

    # アウトロ
    logger.info("アウトロクリップ生成中...")
    outro_data = {
        "date_str": date_str,
        "episode_num": episode_num,
        "ticker_text": ticker_text,
    }
    outro_clip = make_clip_with_bg(
        ["thank you subscribe", "city lights"],
        "outro", outro_data, outro_duration,
        clip_start_time=clip_start_time,
        subtitles=subtitles or None,
    ).fx(fadeout, 1.0)
    clips.append(outro_clip)

    # ===== 結合 =====
    logger.info("クリップ結合中...")
    video = mp.concatenate_videoclips(clips, method="compose")

    # ===== 音声 =====
    if bgm_path and os.path.exists(bgm_path):
        bgm = mp.AudioFileClip(bgm_path).volumex(0.15)
        if bgm.duration < total_duration:
            bgm = mp.afx.audio_loop(bgm, duration=total_duration)
        bgm = bgm.subclip(0, total_duration)
        final_audio = mp.CompositeAudioClip([main_audio, bgm])
    else:
        final_audio = main_audio

    video = video.set_audio(final_audio)
    video = video.set_duration(total_duration)

    # ===== 出力 =====
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

    video.write_videofile(
        output_path,
        fps=fps,
        codec="libx264",
        audio_codec="aac",
        preset="fast",
        threads=4,
        logger=None,
        remove_temp=False,
    )

    logger.info(f"動画生成完了: {output_path}")
    return output_path


def _headline_to_keywords(headline: str) -> List[str]:
    """
    日本語の見出しから英語の検索キーワードを推定する簡易マッピング
    """
    keyword_map = [
        (["AI", "人工知能", "ChatGPT", "GPT", "LLM", "機械学習"], "artificial intelligence technology"),
        (["株", "株式", "市場", "相場", "日経", "NYSE"], "stock market trading"),
        (["仮想通貨", "ビットコイン", "暗号", "BTC", "ETH", "crypto"], "cryptocurrency bitcoin"),
        (["Apple", "Google", "Microsoft", "Meta", "Amazon", "GAFA"], "tech company office"),
        (["スタートアップ", "起業", "投資", "VC", "資金調達"], "startup business investment"),
        (["半導体", "チップ", "NVIDIA", "Intel", "AMD"], "computer chip semiconductor"),
        (["景気", "経済", "GDP", "インフレ", "金利"], "economy finance business"),
        (["ロボット", "自動化", "自動運転"], "robot automation technology"),
        (["サイバー", "セキュリティ", "ハッキング"], "cybersecurity technology"),
        (["宇宙", "SpaceX", "NASA", "ロケット"], "space rocket launch"),
    ]

    for keywords, english_query in keyword_map:
        if any(kw in headline for kw in keywords):
            return [english_query, "technology news"]

    return ["technology news", "business finance"]


# ===== サムネイル生成 =====

def create_thumbnail(
    script_data: dict,
    output_path: str,
    date_str: str,
    width: int = 1280,
    height: int = 720,
    pexels_api_key: Optional[str] = None,
) -> str:
    """YouTube サムネイル画像を生成"""
    if pexels_api_key is None:
        pexels_api_key = os.environ.get("PEXELS_API_KEY")

    # 背景: Pexels画像 or グラデーション
    bg_img = None
    if pexels_api_key:
        try:
            headers = {"Authorization": pexels_api_key}
            resp = requests.get(
                "https://api.pexels.com/v1/search",
                headers=headers,
                params={"query": "technology news background", "per_page": 1, "orientation": "landscape"},
                timeout=10,
            )
            if resp.ok:
                photos = resp.json().get("photos", [])
                if photos:
                    photo_url = photos[0]["src"]["large2x"]
                    photo_resp = requests.get(photo_url, timeout=20)
                    if photo_resp.ok:
                        from io import BytesIO
                        bg_img = Image.open(BytesIO(photo_resp.content)).convert("RGB")
                        bg_img = bg_img.resize((width, height))
                        # 少し暗くする
                        bg_arr = np.array(bg_img).astype(np.float32) * 0.45
                        bg_img = Image.fromarray(bg_arr.astype(np.uint8))
        except Exception as e:
            logger.warning(f"サムネイル背景取得失敗: {e}")

    if bg_img is None:
        bg_arr_np = np.zeros((height, width, 3), dtype=np.uint8)
        top_c = np.array(COLORS["bg_dark"])
        bot_c = np.array([20, 30, 70])
        for y in range(height):
            r = y / height
            bg_arr_np[y] = (top_c * (1 - r) + bot_c * r).astype(np.uint8)
        bg_img = Image.fromarray(bg_arr_np)

    img = bg_img.convert("RGBA")
    draw = ImageDraw.Draw(img)

    thumbnail_text = script_data.get("thumbnail_text", "今日の衝撃ニュース")
    title = script_data.get("title", "")

    big_font = load_font(88, bold=True)
    lines = wrap_text(thumbnail_text, big_font, width - 100)
    y = 70
    for line in lines[:2]:
        # シャドウ
        draw.text((55, y + 4), line, fill=(0, 0, 0, 200), font=big_font)
        draw.text((50, y), line, fill=(*COLORS["accent_gold"], 255), font=big_font)
        y += 108

    sub_font = load_font(40)
    sub_lines = wrap_text(title[:60], sub_font, width - 100)
    y = max(y + 20, height - 190)
    for line in sub_lines[:2]:
        draw.text((50, y), line, fill=(*COLORS["text_white"], 230), font=sub_font)
        y += 52

    date_font = load_font(32, bold=True)
    _draw_rounded_rect(draw, (50, height - 75, 350, height - 22), (*COLORS["accent_cyan"], 220), radius=8)
    draw.text((65, height - 63), f"📅 {date_str}", fill=(*COLORS["bg_dark"], 255), font=date_font)

    img.convert("RGB").save(output_path, "JPEG", quality=95)
    logger.info(f"サムネイル生成: {output_path}")
    return output_path
