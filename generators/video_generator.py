"""
動画生成モジュール
ffmpeg filter_complex で直接レンダリング (moviepy make_frame ループ排除)
→ NVENC GPU を最大限活用
Pexels APIからストック動画を背景として使用
"""
import os
import re
import json
import logging
import subprocess
import tempfile
import shutil
import requests
import numpy as np

# Pillow 10+ で PIL.Image.ANTIALIAS が削除されたため moviepy 1.0.3 の resize が失敗する対策
import PIL.Image
if not hasattr(PIL.Image, "ANTIALIAS"):
    PIL.Image.ANTIALIAS = PIL.Image.LANCZOS
from pathlib import Path
from typing import List, Dict, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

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
    "overlay_dark": (0, 0, 0),
}

WIDTH = 1920
HEIGHT = 1080

# Pexels 動画キャッシュディレクトリ
PEXELS_CACHE_DIR = Path(__file__).parent.parent / "assets" / "pexels_cache"


# ===== Pexels API =====

def fetch_pexels_video(query: str, api_key: str, min_duration: int = 30) -> Optional[str]:
    PEXELS_CACHE_DIR.mkdir(parents=True, exist_ok=True)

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

        long_videos = [v for v in videos if v.get("duration", 0) >= min_duration]
        target = long_videos[0] if long_videos else videos[0]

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


def _resize_video_ffmpeg(input_path: str, width: int, height: int) -> str:
    """ffmpegで動画をリサイズしてキャッシュファイルに保存。"""
    base = input_path.rsplit(".", 1)[0]
    resized_path = f"{base}_{width}x{height}.mp4"
    if os.path.exists(resized_path):
        return resized_path
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-i", input_path,
            "-vf", f"scale={width}:{height}",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23",
            "-an", resized_path,
        ],
        capture_output=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg resize failed: {result.stderr.decode(errors='replace')}")
    return resized_path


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
    # 常に透明ベース — 背景 (Pexels動画 or アニメーション) を透かして見せる
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    alpha_panel = 155  # 200→155: パネルを半透明にして背景を見せる

    if frame_type == "intro":
        _draw_intro_overlay(draw, frame_data, alpha_panel)
    elif frame_type == "segment":
        _draw_segment_overlay(draw, frame_data, alpha_panel)
    elif frame_type == "outro":
        _draw_outro_overlay(draw, frame_data, alpha_panel)

    return np.array(img)


def _draw_rounded_rect(draw: ImageDraw.Draw, xy: tuple, fill: tuple, radius: int = 12):
    x0, y0, x1, y1 = xy
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill)


def _draw_intro_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(42, bold=True)
    draw.text((50, 20), "◆ テック速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

    panel_top = 130
    panel_bot = 460
    _draw_rounded_rect(
        draw, (80, panel_top, WIDTH - 80, panel_bot),
        (0, 0, 0, int(alpha * 0.85)),
        radius=16,
    )
    draw.rectangle([(80, panel_top), (88, panel_bot)], fill=(*COLORS["accent_cyan"], 255))

    title_font = load_font(76, bold=True)
    draw.text((120, panel_top + 30), "テック速報", fill=(*COLORS["accent_cyan"], 255), font=title_font)

    date_font = load_font(46)
    draw.text((120, panel_top + 125), data.get("date_str", ""), fill=(*COLORS["accent_gold"], 255), font=date_font)

    hl_font = load_font(34)
    y = panel_top + 210
    for i, hl in enumerate(data.get("highlights", [])[:5], 1):
        draw.text((120, y), f"▶  {hl[:55]}", fill=(*COLORS["text_white"], 230), font=hl_font)
        y += 48

    _draw_ticker(draw, data.get("ticker_text", ""), alpha)


def _draw_segment_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(38, bold=True)
    draw.text((50, 22), "◆ テック速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

    font_date = load_font(26)
    date_text = f"#{data.get('episode_num', 1):04d}  {data.get('date_str', '')}"
    bbox = draw.textbbox((0, 0), date_text, font=font_date)
    text_w = bbox[2] - bbox[0]
    draw.text((WIDTH - text_w - 50, 30), date_text, fill=(*COLORS["text_gray"], 255), font=font_date)

    badge_font = load_font(28, bold=True)
    badge_text = f"TOPIC {data.get('topic_num', 1)}/{data.get('total_topics', 3)}"
    _draw_rounded_rect(draw, (50, 105, 290, 150), (*COLORS["accent_gold"], 230), radius=8)
    draw.text((65, 113), badge_text, fill=(*COLORS["bg_dark"], 255), font=badge_font)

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

    key_point = data.get("key_point", "")
    if key_point:
        kp_font = load_font(30, bold=True)
        _draw_rounded_rect(draw, (50, HEIGHT - 220, WIDTH - 50, HEIGHT - 150), (0, 50, 100, 200), radius=10)
        draw.rectangle([(50, HEIGHT - 220), (60, HEIGHT - 150)], fill=(*COLORS["accent_cyan"], 255))
        draw.text((80, HEIGHT - 206), f"POINT: {key_point[:80]}", fill=(*COLORS["accent_cyan"], 255), font=kp_font)

    money_angle = data.get("money_angle", "")
    if money_angle:
        money_font = load_font(28)
        _draw_rounded_rect(draw, (50, HEIGHT - 140, WIDTH - 50, HEIGHT - 75), (0, 40, 20, 200), radius=10)
        draw.rectangle([(50, HEIGHT - 140), (60, HEIGHT - 75)], fill=(*COLORS["green"], 255))
        draw.text((75, HEIGHT - 128), f"💰 {money_angle[:90]}", fill=(*COLORS["green"], 255), font=money_font)

    _draw_ticker(draw, data.get("ticker_text", ""), alpha)


def _draw_outro_overlay(draw: ImageDraw.Draw, data: dict, alpha: int):
    _draw_rounded_rect(draw, (0, 0, WIDTH, 90), (*COLORS["bg_dark"], alpha), radius=0)
    draw.rectangle([(0, 85), (WIDTH, 90)], fill=(*COLORS["accent_cyan"], 255))

    font_logo = load_font(38, bold=True)
    draw.text((50, 22), "◆ テック速報", fill=(*COLORS["accent_cyan"], 255), font=font_logo)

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
    subtitles_path = os.path.join(os.path.dirname(audio_path), "subtitles.json")
    if not os.path.exists(subtitles_path):
        return []
    try:
        with open(subtitles_path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning(f"字幕ファイル読み込み失敗: {e}")
        return []


# ===== ffmpeg直接レンダリング =====

def _time_to_ass(seconds: float) -> str:
    """秒数を ASS 形式時刻文字列に変換 (H:MM:SS.cs)"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = min(99, int(round((seconds % 1) * 100)))
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _write_ass_file(
    subtitles: List[dict],
    output_path: str,
    clip_start_time: float,
    clip_duration: float,
) -> None:
    """クリップ内相対時刻で ASS 字幕ファイルを生成"""
    clip_end = clip_start_time + clip_duration
    header = "\n".join([
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {WIDTH}",
        f"PlayResY: {HEIGHT}",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: NANAMI,Yu Gothic,38,&H00D4FFFF,&H000000FF,&H00000000,&HB4000000,-1,0,0,0,100,100,0,0,1,2,1,2,40,40,90,1",
        "Style: KEITA,Yu Gothic,38,&H0000D7FF,&H000000FF,&H00000000,&HB4000000,-1,0,0,0,100,100,0,0,1,2,1,2,40,40,90,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ])
    dialogues = []
    for sub in subtitles:
        s_start, s_end = sub["start"], sub["end"]
        if s_end <= clip_start_time or s_start >= clip_end:
            continue
        rel_s = max(0.0, s_start - clip_start_time)
        rel_e = min(clip_duration, s_end - clip_start_time)
        speaker = sub.get("speaker", "NANAMI")
        style = "NANAMI" if speaker == "NANAMI" else "KEITA"
        speaker_name = sub.get("speaker_name", "ナナミ")
        text = (sub.get("text", "")
                .replace("\\", "\\\\")
                .replace("{", "\\{")
                .replace("}", "\\}"))
        dialogues.append(
            f"Dialogue: 0,{_time_to_ass(rel_s)},{_time_to_ass(rel_e)},{style},,0,0,0,,{{\\an2}}{speaker_name}: {text}"
        )
    with open(output_path, "w", encoding="utf-8-sig") as f:
        f.write(header + "\n" + "\n".join(dialogues) + "\n")


def _render_clip_via_ffmpeg(
    bg_video_path: Optional[str],
    overlay_arr: np.ndarray,
    duration: float,
    fps: int,
    output_path: str,
    codec: str = "libx264",
    ass_path: Optional[str] = None,
    fade_in_sec: float = 0.0,
    fade_out_sec: float = 0.0,
    width: int = WIDTH,
    height: int = HEIGHT,
) -> str:
    """
    ffmpeg filter_complex で背景動画 + オーバーレイ PNG + ASS字幕を合成エンコード。
    Python フレームループなし → NVENC GPU 使用率最大化。
    """
    tmp_ov_fd, tmp_ov_path = tempfile.mkstemp(suffix=".png")
    os.close(tmp_ov_fd)
    try:
        Image.fromarray(overlay_arr, "RGBA").save(tmp_ov_path)

        inputs: List[str] = []
        filter_chains: List[str] = []
        vid_idx = 0

        if bg_video_path:
            inputs += ["-stream_loop", "-1", "-i", bg_video_path]
            inputs += ["-i", tmp_ov_path]
            filter_chains.append(
                f"[0:v]trim=duration={duration:.3f},setpts=PTS-STARTPTS[bg];"
                f"[bg][1:v]overlay=0:0:format=auto[v{vid_idx}]"
            )
        else:
            # Pexels なし: geq で流れるテックウェーブ背景を生成
            inputs += [
                "-f", "lavfi",
                "-i", f"color=black:size={width}x{height}:rate={fps}:duration={duration:.3f}",
            ]
            inputs += ["-i", tmp_ov_path]
            wave = (
                f"[0:v]geq="
                f"r='clip(8+18*sin(2*PI*(T*0.07+X*0.002+Y*0.001)),0,255)':"
                f"g='clip(10+22*sin(2*PI*(T*0.05+X*0.0015))*cos(2*PI*(T*0.08+Y*0.002)),0,255)':"
                f"b='clip(28+62*sin(2*PI*(T*0.04+X*0.001))*sin(2*PI*(T*0.06+Y*0.0015)),0,255)'[bg_wave];"
                f"[bg_wave][1:v]overlay=0:0:format=auto[v{vid_idx}]"
            )
            filter_chains.append(wave)

        prev = f"[v{vid_idx}]"
        vid_idx += 1

        if ass_path and os.path.exists(ass_path):
            # Windows パス: バックスラッシュ→スラッシュ、コロンをエスケープ
            ass_esc = ass_path.replace("\\", "/").replace(":", "\\:")
            filter_chains.append(f"{prev}ass=filename='{ass_esc}'[v{vid_idx}]")
            prev = f"[v{vid_idx}]"
            vid_idx += 1

        fade_parts: List[str] = []
        if fade_in_sec > 0:
            fade_parts.append(f"fade=t=in:st=0:d={fade_in_sec:.3f}")
        if fade_out_sec > 0:
            st_out = max(0.0, duration - fade_out_sec)
            fade_parts.append(f"fade=t=out:st={st_out:.3f}:d={fade_out_sec:.3f}")
        if fade_parts:
            filter_chains.append(f"{prev}{','.join(fade_parts)}[v{vid_idx}]")
            prev = f"[v{vid_idx}]"
            vid_idx += 1

        filter_complex = ";".join(filter_chains)

        cmd = ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", filter_complex,
            "-map", prev,
            "-c:v", codec,
            "-t", f"{duration:.3f}",
            "-an",
        ]
        if codec == "h264_nvenc":
            cmd += ["-preset", "p4", "-rc:v", "vbr", "-cq:v", "20", "-pix_fmt", "yuv420p"]
        else:
            cmd += ["-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p"]
        cmd.append(output_path)

        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != 0:
            err = result.stderr.decode(errors="replace")
            raise RuntimeError(f"ffmpegクリップ生成失敗:\n{err[-1500:]}")

        return output_path
    finally:
        try:
            os.unlink(tmp_ov_path)
        except Exception:
            pass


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

    ffmpeg filter_complex で全合成 → NVENC GPU を最大活用
    tqdm で クリップ単位の進捗表示
    """
    from tqdm import tqdm

    logger.info(f"動画生成開始: {output_path}")

    if pexels_api_key is None:
        pexels_api_key = os.environ.get("PEXELS_API_KEY")

    # 音声長を ffprobe で取得
    dur_result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            audio_path,
        ],
        capture_output=True, text=True,
    )
    total_duration = float(dur_result.stdout.strip())
    logger.info(f"音声長: {total_duration:.1f}秒 ({total_duration/60:.1f}分)")

    segments = script_data.get("segments", [])

    # segments が空の場合、full_script の [NANAMI:headline] タグからトピックを復元
    if not segments:
        full_script = script_data.get("full_script", "")
        headlines = re.findall(r'\[NANAMI:headline\]\s*(.+)', full_script)
        segments = [{"headline": h.strip(), "key_point": "", "money_angle": ""} for h in headlines]
        if segments:
            logger.info(f"segmentsが空のためfull_scriptから{len(segments)}件復元")
        else:
            logger.warning("segmentsもfull_scriptのheadlineも見つかりません")

    total_topics = len(segments)

    ticker_topics = " | ".join([seg.get("headline", "") for seg in segments])
    ticker_text = f"本日のニュース: {ticker_topics} | チャンネル登録お願いします！"
    highlights = [seg.get("headline", "") for seg in segments[:5]]

    intro_duration = 30.0
    outro_duration = 30.0
    segment_total = total_duration - intro_duration - outro_duration
    segment_duration = segment_total / max(total_topics, 1)

    subtitles = load_subtitles(audio_path)
    logger.info(f"字幕エントリ: {len(subtitles)}件")

    # GPU 検出
    _nvenc_ok = subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0
    codec = "h264_nvenc" if _nvenc_ok else "libx264"
    logger.info(f"エンコーダー: {codec} ({'GPU' if _nvenc_ok else 'CPU'})")

    use_pexels = bool(pexels_api_key)
    logger.info(f"Pexels背景動画: {'有効' if use_pexels else '無効 (APIキーなし)'}")

    # クリップ仕様リスト: (type, bg_keywords, overlay_data, duration, start_time, fade_in, fade_out)
    clip_specs: List[tuple] = []
    current_time = 0.0

    intro_data = {
        "channel_name": script_data.get("title", "テック速報"),
        "date_str": date_str,
        "highlights": highlights,
        "ticker_text": ticker_text,
        "episode_num": episode_num,
    }
    clip_specs.append(("intro", ["news studio", "technology broadcast"], intro_data, intro_duration, current_time, True, False))
    current_time += intro_duration

    for i, seg in enumerate(segments, 1):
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
        clip_specs.append(("segment", seg_keywords, seg_data, segment_duration, current_time, False, False))
        current_time += segment_duration

    outro_data = {
        "date_str": date_str,
        "episode_num": episode_num,
        "ticker_text": ticker_text,
    }
    clip_specs.append(("outro", ["thank you subscribe", "city lights"], outro_data, outro_duration, current_time, False, True))

    tmp_dir = tempfile.mkdtemp(prefix="radio_video_")
    clip_files: List[str] = []

    try:
        logger.info(f"クリップ生成開始: {len(clip_specs)}個 [{codec}]")

        with tqdm(total=len(clip_specs), desc="クリップ生成", unit="clip", ncols=80) as pbar:
            for idx, (clip_type, bg_keywords, overlay_data, duration, start_time, fade_in, fade_out) in enumerate(clip_specs):
                pbar.set_description(f"[{idx+1}/{len(clip_specs)}] {clip_type}")

                overlay_data["has_bg_video"] = use_pexels
                overlay_arr = create_overlay_image(clip_type, overlay_data)

                # 背景動画パス取得
                bg_video_path: Optional[str] = None
                if use_pexels:
                    fallback_queries = ["technology news", "finance market", "city night", "abstract tech"]
                    for kw in bg_keywords + fallback_queries:
                        p = fetch_pexels_video(kw, pexels_api_key)
                        if p:
                            try:
                                bg_video_path = _resize_video_ffmpeg(p, WIDTH, HEIGHT)
                                break
                            except Exception as e:
                                logger.warning(f"リサイズ失敗 ({kw}): {e}")

                # ASS 字幕ファイル
                ass_path: Optional[str] = None
                if subtitles:
                    ass_path = os.path.join(tmp_dir, f"clip_{idx:03d}.ass")
                    _write_ass_file(subtitles, ass_path, start_time, duration)

                clip_out = os.path.join(tmp_dir, f"clip_{idx:03d}.mp4")
                _render_clip_via_ffmpeg(
                    bg_video_path=bg_video_path,
                    overlay_arr=overlay_arr,
                    duration=duration,
                    fps=fps,
                    output_path=clip_out,
                    codec=codec,
                    ass_path=ass_path,
                    fade_in_sec=1.0 if fade_in else 0.0,
                    fade_out_sec=1.0 if fade_out else 0.0,
                )
                clip_files.append(clip_out)
                pbar.update(1)

        # ffmpeg concat でクリップ結合
        logger.info("クリップ結合中 (ffmpeg concat)...")
        concat_list = os.path.join(tmp_dir, "concat.txt")
        with open(concat_list, "w", encoding="utf-8") as f:
            for cf in clip_files:
                f.write(f"file '{cf.replace(chr(92), '/')}'\n")

        video_no_audio = os.path.join(tmp_dir, "video_no_audio.mp4")
        result = subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0",
             "-i", concat_list, "-c", "copy", video_no_audio],
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(f"concat失敗: {result.stderr.decode(errors='replace')[-500:]}")

        # 音声追加
        logger.info("音声追加中...")
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)

        if bgm_path and os.path.exists(bgm_path):
            audio_filter = (
                f"[1:a]atrim=duration={total_duration:.3f},asetpts=PTS-STARTPTS[main];"
                f"[2:a]aloop=loop=-1:size=2000000000,atrim=duration={total_duration:.3f},volume=0.15[bgm];"
                f"[main][bgm]amix=inputs=2:duration=first[a]"
            )
            result = subprocess.run([
                "ffmpeg", "-y",
                "-i", video_no_audio,
                "-i", audio_path,
                "-stream_loop", "-1", "-i", bgm_path,
                "-filter_complex", audio_filter,
                "-map", "0:v", "-map", "[a]",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{total_duration:.3f}",
                output_path,
            ], capture_output=True)
        else:
            result = subprocess.run([
                "ffmpeg", "-y",
                "-i", video_no_audio,
                "-i", audio_path,
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                output_path,
            ], capture_output=True)

        if result.returncode != 0:
            raise RuntimeError(f"音声追加失敗: {result.stderr.decode(errors='replace')[-500:]}")

        logger.info(f"動画生成完了: {output_path}")
        return output_path

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _headline_to_keywords(headline: str) -> List[str]:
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

    def _stroke_text(draw, pos, text, font, fill, stroke_width=5, stroke_fill=(0, 0, 0, 255)):
        x, y = pos
        for ox in range(-stroke_width, stroke_width + 1):
            for oy in range(-stroke_width, stroke_width + 1):
                if ox != 0 or oy != 0:
                    draw.text((x + ox, y + oy), text, fill=stroke_fill, font=font)
        draw.text((x, y), text, fill=fill, font=font)

    # ===== 速報バッジ (左上) =====
    badge_font = load_font(36, bold=True)
    draw.rounded_rectangle([24, 22, 200, 78], radius=10, fill=(220, 30, 30, 245))
    draw.text((44, 30), "BREAKING", fill=(255, 255, 255, 255), font=badge_font)

    # ===== メインテキスト (超大) =====
    # 感情語 (！？!?) で終わる部分を赤、それ以外を金色
    big_font = load_font(140, bold=True)
    lines = wrap_text(thumbnail_text, big_font, width - 80)

    y = 110
    for i, line in enumerate(lines[:2]):
        # 感情語判定: 最後の行で終端が感情語なら赤
        ends_with_emotion = any(line.endswith(e) for e in ["！", "!?", "!？", "？", "?", "終了", "革命", "崩壊"])
        color = (255, 60, 60, 255) if (i == len(lines[:2]) - 1 and ends_with_emotion) else (*COLORS["accent_gold"], 255)
        _stroke_text(draw, (50, y), line, big_font, color, stroke_width=6)
        y += 160

    # ===== 区切り線 =====
    draw.rectangle([(50, y + 4), (width - 50, y + 8)], fill=(*COLORS["accent_cyan"], 220))
    y += 20

    # ===== サブタイトル (タイトルの核心部分のみ) =====
    sub_font = load_font(40, bold=True)
    sub_text = title.replace("【テック速報】", "").strip()[:40]
    sub_lines = wrap_text(sub_text, sub_font, width - 100)
    for line in sub_lines[:2]:
        _stroke_text(draw, (50, y), line, sub_font, (*COLORS["text_white"], 255), stroke_width=4)
        y += 52

    # ===== チャンネル名バー (下部) =====
    bar_top = height - 72
    draw.rectangle([(0, bar_top), (width, height)], fill=(0, 0, 0, 220))
    draw.rectangle([(0, bar_top), (width, bar_top + 4)], fill=(*COLORS["accent_cyan"], 255))

    ch_font = load_font(32, bold=True)
    draw.text((50, bar_top + 12), "◆ テック速報", fill=(*COLORS["accent_cyan"], 255), font=ch_font)

    date_font = load_font(28)
    date_bbox = draw.textbbox((0, 0), date_str, font=date_font)
    date_w = date_bbox[2] - date_bbox[0]
    draw.text((width - date_w - 50, bar_top + 16), date_str, fill=(*COLORS["text_gray"], 220), font=date_font)

    img.convert("RGB").save(output_path, "JPEG", quality=95)
    logger.info(f"サムネイル生成: {output_path}")
    return output_path
