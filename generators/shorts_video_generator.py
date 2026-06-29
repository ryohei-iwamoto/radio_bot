"""
YouTube Shorts 動画生成 (縦型 1080×1920)

背景: fal.ai Flux で画像生成 → Ken Burns (ズームパン) エフェクト
     APIキーなし時は Pexels 縦クロップ → グラデーションにフォールバック
オーバーレイ: PIL でチャンネル名・フックテキスト・CTA を描画
組み立て: ffmpeg filter_complex (Python フレームループなし)
"""
import os
import re
import sys
import site
import logging
import subprocess
import tempfile
import shutil
import requests

# ユーザーsite-packagesをパスに追加 (fal_client等がuser installの場合に対応)
_user_site = site.getusersitepackages()
if _user_site not in sys.path:
    sys.path.insert(0, _user_site)
from pathlib import Path
from typing import Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont
import numpy as np

logger = logging.getLogger(__name__)

SW = 1080   # Shorts width
SH = 1920   # Shorts height
FPS = 30

COLORS = {
    "bg_dark":    (8,   10,  25),
    "accent_cyan": (0,  212, 255),
    "accent_gold": (255, 215, 0),
    "white":      (255, 255, 255),
    "gray":       (180, 190, 210),
}

SHORTS_CACHE_DIR = Path(__file__).parent.parent / "assets" / "shorts_img_cache"


# ===== フォント =====

def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "C:/Windows/Fonts/YuGothB.ttc",
        "C:/Windows/Fonts/YuGothM.ttc",
        "C:/Windows/Fonts/meiryob.ttc",
        "C:/Windows/Fonts/meiryo.ttc",
        "C:/Windows/Fonts/msgothic.ttc",
        "C:/Windows/Fonts/arial.ttf",
    ]
    if not bold:
        candidates = candidates[1:] + candidates[:1]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> List[str]:
    lines, current = [], ""
    for char in text:
        test = current + char
        bbox = font.getbbox(test)
        if bbox[2] - bbox[0] > max_width:
            if current:
                lines.append(current)
            current = char
        else:
            current = test
    if current:
        lines.append(current)
    return lines


# ===== 背景画像取得 =====

def _fetch_fal_image(prompt: str, api_key: str, out_path: str) -> bool:
    """fal.ai Flux で縦型画像を生成"""
    try:
        import fal_client
        os.environ["FAL_KEY"] = api_key
        result = fal_client.run(
            "fal-ai/flux/dev",
            arguments={
                "prompt": prompt,
                "image_size": "portrait_16_9",   # 720x1280
                "num_inference_steps": 28,
                "guidance_scale": 3.5,
                "num_images": 1,
                "enable_safety_checker": True,
            },
        )
        image_url = result["images"][0]["url"]
        resp = requests.get(image_url, timeout=30)
        resp.raise_for_status()
        # 1080x1920 にリサイズして保存
        from io import BytesIO
        img = Image.open(BytesIO(resp.content)).convert("RGB")
        img = img.resize((SW, SH), Image.LANCZOS)
        img.save(out_path, "JPEG", quality=92)
        logger.info(f"fal.ai 画像生成完了: {out_path}")
        return True
    except Exception as e:
        logger.warning(f"fal.ai 画像生成失敗: {e}")
        return False


def _fetch_pexels_image(query: str, api_key: str, out_path: str) -> bool:
    """Pexels から縦型写真を取得してセンタークロップ"""
    try:
        resp = requests.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": api_key},
            params={"query": query, "per_page": 5, "orientation": "portrait"},
            timeout=15,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos", [])
        if not photos:
            return False

        from io import BytesIO
        img_resp = requests.get(photos[0]["src"]["large2x"], timeout=30)
        img_resp.raise_for_status()
        img = Image.open(BytesIO(img_resp.content)).convert("RGB")

        # center-crop to 9:16
        w, h = img.size
        target_w = min(w, h * 9 // 16)
        target_h = min(h, w * 16 // 9)
        left = (w - target_w) // 2
        top  = (h - target_h) // 2
        img = img.crop((left, top, left + target_w, top + target_h))
        img = img.resize((SW, SH), Image.LANCZOS)
        img.save(out_path, "JPEG", quality=92)
        logger.info(f"Pexels 画像取得完了: {out_path}")
        return True
    except Exception as e:
        logger.warning(f"Pexels 画像取得失敗: {e}")
        return False


def _gradient_fallback(out_path: str, index: int = 0):
    """
    フォールバック: ノイズ入りグラデーション。
    Ken Burns でズームされても破綻しないよう高周波テクスチャを混ぜる。
    """
    import random
    rng = random.Random(index * 42)

    palettes = [
        [(5, 8, 30),   (0, 50, 120)],
        [(25, 5, 40),  (80, 0, 130)],
        [(5, 25, 15),  (0, 80, 60)],
    ]
    top, bot = palettes[index % len(palettes)]

    # numpy でベースグラデーションを作成
    img_arr = np.zeros((SH, SW, 3), dtype=np.uint8)
    for y in range(SH):
        ratio = y / SH
        img_arr[y, :, 0] = int(top[0] + (bot[0] - top[0]) * ratio)
        img_arr[y, :, 1] = int(top[1] + (bot[1] - top[1]) * ratio)
        img_arr[y, :, 2] = int(top[2] + (bot[2] - top[2]) * ratio)

    # 低輝度ノイズを加算してテクスチャ感を出す
    noise = np.random.RandomState(index).randint(0, 18, (SH, SW, 3), dtype=np.uint8)
    img_arr = np.clip(img_arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)

    # 放射状グロー (中央上を明るく) — numpy で一括計算
    cx, cy = SW // 2, SH // 3
    xs = np.arange(SW, dtype=np.float32)
    ys = np.arange(SH, dtype=np.float32)
    xx, yy = np.meshgrid(xs, ys)
    dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    glow = np.clip(35 * (1 - dist / 700), 0, 35).astype(np.uint8)
    img_arr = np.clip(img_arr.astype(np.int16) + glow[:, :, np.newaxis], 0, 255).astype(np.uint8)

    Image.fromarray(img_arr).save(out_path, "JPEG", quality=92)


def _fetch_background_images(
    prompts: List[str],
    temp_dir: str,
    fal_api_key: str = None,
    pexels_api_key: str = None,
    num_images: int = 3,
) -> List[str]:
    """背景画像を取得してローカルパスのリストを返す (キャッシュあり)"""
    SHORTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    paths = []

    for i, prompt in enumerate(prompts[:num_images]):
        out_path = os.path.join(temp_dir, f"bg_{i}.jpg")

        # キャッシュチェック
        safe = re.sub(r"[^\w]", "_", prompt)[:50]
        cache_path = SHORTS_CACHE_DIR / f"{safe}.jpg"
        if cache_path.exists():
            shutil.copy(str(cache_path), out_path)
            logger.info(f"背景キャッシュ使用: {i + 1}")
            paths.append(out_path)
            continue

        success = False
        if fal_api_key:
            success = _fetch_fal_image(prompt, fal_api_key, out_path)
        if not success and pexels_api_key:
            # 英語プロンプト先頭3語 + 汎用フォールバックで検索
            words = [w for w in prompt.split() if w.isalpha()][:3]
            for q in [" ".join(words), "technology", "digital", "abstract"]:
                if _fetch_pexels_image(q, pexels_api_key, out_path):
                    success = True
                    break
        if not success:
            _gradient_fallback(out_path, i)
            logger.info(f"グラデーション背景使用: {i + 1}")
        else:
            shutil.copy(out_path, str(cache_path))

        paths.append(out_path)

    # 枚数が足りない場合は先頭画像を繰り返す
    while len(paths) < num_images:
        paths.append(paths[0])

    return paths[:num_images]


# ===== オーバーレイ描画 =====

def _create_overlay(hook: str, channel_name: str = "テック速報") -> str:
    """
    Shorts オーバーレイ RGBA PNG を生成してパスを返す。
    レイアウト:
      上部 (0-200px)   : 暗いグラデーション + チャンネル名 + #Shorts
      中央 (280-600px) : フックテキスト (大・半透明パネル)
      下部 (1650-1920px): 暗いグラデーション + CTA
    """
    img = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # ── 上部グラデーション ──
    for y in range(220):
        alpha = int(210 * (1 - y / 220))
        draw.line([(0, y), (SW, y)], fill=(0, 0, 0, alpha))

    logo_font   = load_font_pub = _load_font(54, bold=True)
    shorts_font = _load_font(34)
    draw.text((44, 26), "◆", fill=(*COLORS["accent_cyan"], 255), font=logo_font)
    draw.text((106, 30), channel_name, fill=(*COLORS["accent_cyan"], 255), font=logo_font)
    badge = "#Shorts"
    bw = draw.textbbox((0, 0), badge, font=shorts_font)[2]
    draw.text((SW - bw - 40, 46), badge, fill=(*COLORS["accent_gold"], 220), font=shorts_font)

    # ── フックテキスト (中央上) ──
    hook_font  = _load_font(90, bold=True)
    hook_lines = _wrap_text(hook, hook_font, SW - 100)[:3]
    line_h     = 106
    panel_h    = len(hook_lines) * line_h + 44
    panel_top  = 290

    # 半透明パネル
    panel_img  = Image.new("RGBA", (SW - 72, panel_h), (0, 0, 0, 0))
    panel_draw = ImageDraw.Draw(panel_img)
    panel_draw.rounded_rectangle([0, 0, SW - 72, panel_h], radius=20, fill=(0, 10, 40, 200))
    img.paste(panel_img, (36, panel_top), panel_img)
    # 左シアンボーダー
    draw.rectangle([(36, panel_top), (50, panel_top + panel_h)], fill=(*COLORS["accent_cyan"], 255))

    y = panel_top + 22
    for line in hook_lines:
        draw.text((68, y), line, fill=(*COLORS["white"], 255), font=hook_font)
        y += line_h

    # ── 下部グラデーション ──
    grad_start = SH - 300
    for dy in range(300):
        alpha = int(190 * (dy / 300))
        draw.line([(0, grad_start + dy), (SW, grad_start + dy)], fill=(0, 0, 0, alpha))

    cta_font = _load_font(48, bold=True)
    cta      = "🔔 チャンネル登録してね！"
    cta_w    = draw.textbbox((0, 0), cta, font=cta_font)[2]
    draw.text(((SW - cta_w) // 2, SH - 230), cta, fill=(*COLORS["accent_gold"], 240), font=cta_font)

    sub_font = _load_font(32)
    sub      = "毎日最新テックニュースをお届け"
    sub_w    = draw.textbbox((0, 0), sub, font=sub_font)[2]
    draw.text(((SW - sub_w) // 2, SH - 162), sub, fill=(*COLORS["gray"], 200), font=sub_font)

    # 一時 PNG として保存
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".png")
    os.close(tmp_fd)
    img.save(tmp_path, "PNG")
    return tmp_path


# ===== ffmpeg ビルド =====

def _build_kenburns_clip(
    image_path: str,
    overlay_path: str,
    duration: float,
    output_path: str,
    zoom_direction: str = "in",
) -> str:
    """
    静止画 + Ken Burns ズームパン + オーバーレイ合成を ffmpeg で一発レンダリング。
    入力画像を 2x にスケールアップしてからズームパンすることで品質を確保。
    """
    total_frames = max(1, int(duration * FPS))
    scale_w = SW * 2
    scale_h = SH * 2

    if zoom_direction == "in":
        zoom_expr = "min(zoom+0.0007,1.25)"
        x_expr    = "iw/2-(iw/zoom/2)"
        y_expr    = "ih/2-(ih/zoom/2)"
    else:  # out
        zoom_expr = "if(lte(zoom,1.0),1.25,max(zoom-0.0007,1.0))"
        x_expr    = "iw/2-(iw/zoom/2)"
        y_expr    = "ih/2-(ih/zoom/2)"

    filter_complex = (
        f"[0:v]scale={scale_w}:{scale_h},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}'"
        f":d={total_frames}:s={SW}x{SH}:fps={FPS}[bg];"
        f"[bg][1:v]overlay=0:0:format=auto[out]"
    )

    cmd = [
        "ffmpeg", "-y",
        "-loop", "1", "-i", image_path,
        "-i", overlay_path,
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-an",
        output_path,
    ]

    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg Ken Burns 失敗:\n"
            f"{result.stderr.decode(errors='replace')[-600:]}"
        )
    return output_path


def _concat_and_mux(
    clip_paths: List[str],
    audio_path: str,
    output_path: str,
    bgm_path: Optional[str] = None,
    bgm_volume: float = 0.07,
):
    """
    クリップを結合して音声を合成。
    bgm_path が指定されていれば BGM を bgm_volume の音量でナレーションに重ねる。
    BGM は動画長に合わせてループ再生する。
    """
    list_fd, list_file = tempfile.mkstemp(suffix=".txt")
    os.close(list_fd)
    concat_path = output_path.replace(".mp4", "_noaudio.mp4")
    try:
        with open(list_file, "w", encoding="utf-8") as f:
            for p in clip_paths:
                abs_p = os.path.abspath(p).replace("\\", "/")
                f.write(f"file '{abs_p}'\n")

        result = subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "concat", "-safe", "0", "-i", list_file,
                "-c", "copy",
                concat_path,
            ],
            capture_output=True,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"concat 失敗:\n{result.stderr.decode(errors='replace')[-400:]}"
            )

        if bgm_path and os.path.exists(bgm_path):
            # ナレーション + BGM (ループ) をミックス
            result = subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", concat_path,
                    "-i", audio_path,
                    "-stream_loop", "-1", "-i", bgm_path,
                    "-filter_complex",
                    f"[1:a]volume=1.0[narr];[2:a]volume={bgm_volume}[bgm];[narr][bgm]amix=inputs=2:duration=first[a]",
                    "-map", "0:v",
                    "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    output_path,
                ],
                capture_output=True,
            )
        else:
            result = subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-i", concat_path,
                    "-i", audio_path,
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    output_path,
                ],
                capture_output=True,
            )

        if result.returncode != 0:
            raise RuntimeError(
                f"音声合成失敗:\n{result.stderr.decode(errors='replace')[-400:]}"
            )
    finally:
        os.remove(list_file)
        if os.path.exists(concat_path):
            os.remove(concat_path)


# ===== メイン =====

def generate_shorts_video(
    shorts_data: Dict,
    audio_path: str,
    output_path: str,
    fal_api_key: str = None,
    pexels_api_key: str = None,
    bgm_path: Optional[str] = None,
    bgm_volume: float = 0.07,
) -> str:
    """
    Shorts 動画 (1080×1920) を生成。

    Args:
        shorts_data : generate_shorts_script() の返り値
        audio_path  : TTS 音声ファイルパス
        output_path : 出力 mp4 パス
        fal_api_key : fal.ai API キー (未設定時は Pexels → グラデーション)
        pexels_api_key: Pexels API キー
        bgm_path    : BGM ファイルパス (None の場合は BGM なし)
        bgm_volume  : BGM 音量比率 (デフォルト 0.07 = ナレーションの7%)

    Returns:
        output_path
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="shorts_gen_") as tmp:

        # ── 1. 音声長を取得 ──
        import moviepy.editor as mp
        ac = mp.AudioFileClip(audio_path)
        total_duration = ac.duration
        ac.close()
        logger.info(f"Shorts 音声長: {total_duration:.1f}秒")

        # ── 2. 背景画像を取得 ──
        prompts = shorts_data.get(
            "image_prompts",
            ["futuristic AI chip glowing blue dark", "neon data stream dark", "tech city night"],
        )
        logger.info("背景画像を取得中...")
        bg_paths = _fetch_background_images(
            prompts=prompts,
            temp_dir=tmp,
            fal_api_key=fal_api_key,
            pexels_api_key=pexels_api_key,
            num_images=3,
        )

        # ── 3. オーバーレイ PNG を生成 ──
        hook         = shorts_data.get("shorts_hook", "これ知らないとヤバい")
        overlay_path = _create_overlay(hook)
        logger.info("オーバーレイ生成完了")

        try:
            # ── 4. 各画像に Ken Burns を適用 ──
            n          = len(bg_paths)
            base_dur   = total_duration / n
            directions = ["in", "out", "in"]

            clip_paths = []
            for i, bg_path in enumerate(bg_paths):
                dur       = base_dur if i < n - 1 else total_duration - base_dur * (n - 1)
                clip_out  = os.path.join(tmp, f"clip_{i}.mp4")
                direction = directions[i % len(directions)]
                logger.info(f"Ken Burns クリップ {i + 1}/{n} ({dur:.1f}秒, {direction})...")
                _build_kenburns_clip(bg_path, overlay_path, dur, clip_out, direction)
                clip_paths.append(clip_out)

            # ── 5. 結合 + 音声合成 ──
            logger.info("クリップ結合・音声合成中...")
            _concat_and_mux(clip_paths, audio_path, output_path, bgm_path=bgm_path, bgm_volume=bgm_volume)

        finally:
            try:
                os.remove(overlay_path)
            except Exception:
                pass

    logger.info(f"Shorts 動画生成完了: {output_path}")
    return output_path
