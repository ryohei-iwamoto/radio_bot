"""
テキスト音声合成 (TTS) - デュアルホストラジオ形式
edge-tts + SSML で「聞きたくなる」声を実現

設計:
- ナナミ (女性): 明るく元気、ニュース読み上げ・盛り上げ担当
- ケイタ (男性): 落ち着いた低音、解説・ツッコミ担当
- SSML で抑揚・ポーズ・強調を細かく制御
- 2人の掛け合いを別ファイルで生成 → moviepy で結合
"""
import asyncio
import os
import re
import logging
import tempfile
from typing import List, Tuple, Optional
from dataclasses import dataclass
import edge_tts

logger = logging.getLogger(__name__)


# ===== ホスト設定 =====
@dataclass
class HostVoice:
    name: str
    voice_id: str
    rate: str        # 話速 (-50%〜+100%)
    pitch: str       # ピッチ (Hz単位 例: "+10Hz")
    personality: str # キャラクター説明

HOSTS = {
    "NANAMI": HostVoice(
        name="ナナミ",
        voice_id="ja-JP-NanamiNeural",
        rate="+5%",       # 自然な会話スピード
        pitch="+0Hz",     # neural voiceデフォルトピッチを活かす
        personality="元気で明るいメインMC",
    ),
    "KEITA": HostVoice(
        name="ケイタ",
        voice_id="ja-JP-KeitaNeural",
        rate="-3%",       # わずかにゆっくり
        pitch="+0Hz",     # neural voiceデフォルトピッチを活かす
        personality="物知りな解説担当",
    ),
}

# デフォルトスピーカー割り当て
DEFAULT_SPEAKER = "NANAMI"


def get_prosody_params(host: HostVoice, segment_type: str) -> dict:
    """
    セグメントタイプに応じたprosodyパラメータを返す。
    edge-ttsのCommunicateに直接渡す形式 (SSMLなし)。
    """
    # セグメントタイプ別の rate/pitch 調整値 (ホストのベース値に加算)
    adjustments = {
        "intro":    {"rate_delta": +3,  "pitch_delta": +1},
        "headline": {"rate_delta": -3,  "pitch_delta": +0},
        "analysis": {"rate_delta": -2,  "pitch_delta": -1},
        "exciting": {"rate_delta": +5,  "pitch_delta": +2},
        "outro":    {"rate_delta": +0,  "pitch_delta": +0},
        "normal":   {"rate_delta": +0,  "pitch_delta": +0},
    }
    adj = adjustments.get(segment_type, adjustments["normal"])

    # ホストのベース rate を数値にパース (例: "+5%" → 5)
    base_rate = int(re.sub(r"[^0-9\-+]", "", host.rate) or "0")
    base_pitch = int(re.sub(r"[^0-9\-+]", "", host.pitch) or "0")

    rate = base_rate + adj["rate_delta"]
    pitch = base_pitch + adj["pitch_delta"]

    return {
        "rate": f"{rate:+d}%",
        "pitch": f"{pitch:+d}Hz",
        "volume": "+0%",
    }


def parse_dialogue_script(full_text: str) -> List[Tuple[str, str, str]]:
    """
    スクリプトテキストを (speaker, segment_type, text) のリストに分解

    フォーマット:
        [NANAMI:headline] テキスト...
        [KEITA:analysis] テキスト...
        [NANAMI] テキスト...  ← typeなしはnormal
    """
    pattern = re.compile(r"\[([A-Z]+)(?::([a-z]+))?\]\s*(.*?)(?=\[[A-Z]|\Z)", re.DOTALL)
    matches = pattern.findall(full_text)

    if not matches:
        # タグがない場合はデフォルトスピーカーで全部読む
        return [(DEFAULT_SPEAKER, "normal", full_text.strip())]

    result = []
    for speaker, seg_type, text in matches:
        speaker = speaker.upper()
        if speaker not in HOSTS:
            speaker = DEFAULT_SPEAKER
        seg_type = seg_type or "normal"
        text = text.strip()
        if text:
            result.append((speaker, seg_type, text))

    return result


async def generate_segment_audio(
    speaker: str,
    seg_type: str,
    text: str,
    output_path: str,
    rate_offset: int = 0,
) -> str:
    """1セグメントの音声を生成 (SSML不使用・plain text)"""
    host = HOSTS.get(speaker, HOSTS[DEFAULT_SPEAKER])
    params = get_prosody_params(host, seg_type)

    if rate_offset:
        base = int(re.sub(r"[^0-9\-+]", "", params["rate"]) or "0")
        params = {**params, "rate": f"{base + rate_offset:+d}%"}

    communicate = edge_tts.Communicate(
        text,
        host.voice_id,
        rate=params["rate"],
        pitch=params["pitch"],
        volume=params["volume"],
    )
    await communicate.save(output_path)
    return output_path


async def generate_dialogue_audio_async(
    full_script: str,
    output_path: str,
    temp_dir: Optional[str] = None,
    rate_offset: int = 0,
) -> str:
    """
    デュアルホスト形式のスクリプトから音声を生成

    処理フロー:
        1. スクリプトを (speaker, type, text) に分解
        2. 各セグメントを別ファイルで並列生成
        3. moviepy で結合 (Python 3.13 対応・pydub不要)
        4. 字幕タイミングを subtitles.json として保存
    """
    import json
    import moviepy.editor as mp

    segments = parse_dialogue_script(full_script)
    logger.info(f"音声セグメント数: {len(segments)}")

    if temp_dir is None:
        temp_dir = tempfile.mkdtemp(prefix="radio_tts_")

    # 各セグメントを並列生成
    seg_paths = []
    tasks = []
    for i, (speaker, seg_type, text) in enumerate(segments):
        path = os.path.join(temp_dir, f"seg_{i:03d}_{speaker}.mp3")
        seg_paths.append(path)
        tasks.append(generate_segment_audio(speaker, seg_type, text, path, rate_offset=rate_offset))

    # 並列実行 (同時5件まで)
    semaphore = asyncio.Semaphore(5)
    async def _limited(coro):
        async with semaphore:
            return await coro

    await asyncio.gather(*[_limited(t) for t in tasks])

    # ===== moviepy で音声を結合 & 字幕タイミング計測 =====
    logger.info("音声ファイルを結合中 (moviepy)...")
    clips = []
    prev_speaker = None
    current_time = 0.0
    subtitles = []
    SILENCE_DURATION = 0.3  # スピーカー切替時の無音

    for path, (speaker, _, text) in zip(seg_paths, segments):
        if not os.path.exists(path):
            logger.warning(f"スキップ: {path}")
            continue

        # スピーカーが変わる時に0.3秒の無音を挿入
        if prev_speaker is not None and prev_speaker != speaker:
            silence = mp.AudioClip(lambda t: [0, 0], duration=SILENCE_DURATION, fps=44100)
            clips.append(silence)
            current_time += SILENCE_DURATION

        audio_clip = mp.AudioFileClip(path)
        seg_duration = audio_clip.duration

        # 字幕エントリを記録
        subtitles.append({
            "start": current_time,
            "end": current_time + seg_duration,
            "speaker": speaker,
            "speaker_name": HOSTS.get(speaker, HOSTS[DEFAULT_SPEAKER]).name,
            "text": text,
        })

        clips.append(audio_clip)
        current_time += seg_duration
        prev_speaker = speaker

    if not clips:
        raise RuntimeError("音声セグメントが1つも生成されませんでした")

    combined = mp.concatenate_audioclips(clips)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    combined.write_audiofile(output_path, fps=44100, bitrate="192k", logger=None)

    duration_sec = combined.duration
    combined.close()
    for c in clips:
        c.close()

    logger.info(f"音声生成完了: {output_path} ({duration_sec:.1f}秒 / {duration_sec/60:.1f}分)")

    # ===== subtitles.json を保存 =====
    subtitles_path = os.path.join(os.path.dirname(output_path), "subtitles.json")
    with open(subtitles_path, "w", encoding="utf-8") as f:
        json.dump(subtitles, f, ensure_ascii=False, indent=2)
    logger.info(f"字幕ファイル保存: {subtitles_path} ({len(subtitles)}エントリ)")

    # 一時ファイルを削除
    for path in seg_paths:
        try:
            os.remove(path)
        except Exception:
            pass

    return output_path


def generate_audio(
    full_text: str,
    output_path: str,
    voice: str = "ja-JP-NanamiNeural",  # 後方互換性のために残す
    rate: str = "+10%",
    rate_offset: int = 0,
) -> str:
    """
    メイン音声生成関数 (同期ラッパー)
    デュアルホストスクリプト対応
    rate_offset: Shorts等で全ホストのrateを底上げする値 (例: 30 → +30%)
    """
    return asyncio.run(generate_dialogue_audio_async(full_text, output_path, rate_offset=rate_offset))


def list_available_voices():
    """利用可能な日本語ボイスを一覧表示"""
    async def _list():
        voices = await edge_tts.list_voices()
        ja_voices = [v for v in voices if v["Locale"].startswith("ja")]
        print("\n=== 利用可能な日本語ボイス ===")
        for v in ja_voices:
            print(f"  {v['ShortName']}: {v['FriendlyName']} ({v['Gender']})")
    asyncio.run(_list())


# テスト用
if __name__ == "__main__":
    test_script = """
[NANAMI:intro] 皆さん、こんにちは！AIテックマネー速報、始まります！今日も熱いニュースをお届けしますよ！
[KEITA:normal] よろしくお願いします。今日は特に注目のニュースが揃っていますね。
[NANAMI:headline] まず最初のニュース！OpenAIが新モデルを発表、性能が前モデル比150%向上です！
[KEITA:analysis] これは業界に大きな衝撃を与えましたね。特に企業向けの活用が加速しそうです。コスト削減の観点でも注目です。
[NANAMI:exciting] すごい！これ投資的にも注目ですよね？！
[KEITA:analysis] そうですね。AI関連銘柄への影響も出てくるでしょう。特にNVIDIAやMicrosoftの動向が気になります。
[NANAMI:outro] いかがでしたか？チャンネル登録と通知設定をお忘れなく！また明日お会いしましょう！
[KEITA:outro] ご視聴ありがとうございました。
"""
    generate_audio(test_script, "test_output.mp3")
    print("生成完了: test_output.mp3")
