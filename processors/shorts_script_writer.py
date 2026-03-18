"""
YouTube Shorts 用スクリプト生成 (45〜55秒)

2つの生成モード:
  generate_shorts_script()    : メイン動画の script_data から生成 (05:00 フルパイプライン用)
  generate_shorts_from_news() : ニュース記事から直接生成 (12:00/18:00 Shorts 単体用)
"""
import json
import logging
import re
from typing import Dict, List

logger = logging.getLogger(__name__)

SHORTS_TEMPLATE = """\
以下のITニュース情報から、YouTubeショート動画 (45〜55秒) のスクリプトを生成してください。

【元ニュース】
見出し: {headline}
キーポイント: {key_point}
衝撃の事実: {wow_fact}
今日からできること: {action}

【構成ルール — 必ずこの順番で書くこと】
① 衝撃の結論を最初の1文でズバリ言い切る
   例:「OpenAIがついに人間超えのAIを無料公開した」「Googleが検索を廃止すると発表した」
   ポイント: 結論を最初に言うことで「え、なんで!?」と続きを聞きたくさせる

② 「実は〜」「なぜかというと〜」で背景・仕組みを解説 (驚きの理由を説明)

③ 「つまり私たちの生活・仕事に〇〇な影響がある」と具体的に落とし込む

④ 「気になった人はチャンネル登録して最新テックニュースをゲットしてね！」で締める

【その他ルール】
- ナナミ (女性MC) の一人語り・話し言葉のみ
- 合計 200〜250文字 (45〜55秒で読める量)
- 最初の1文で視聴者を釘付けにすること (ここが最重要)

【絶対禁止ワード — 使ったら失格】
以下のような「何も言っていない言葉」は一切使うな:
「想定外の穴」「影響が出るかも」「安全性が心配」「注目されています」
「今後の動向に注目」「私たちの生活に影響」「セキュリティが問題」
→ 代わりに: 具体的に何が起きたか・何のデータが漏れたか・何人が被害を受けたか
   を数字と固有名詞で言い切ること

【良い例 vs 悪い例】
悪い: 「セキュリティに想定外の穴があって影響が出るかも」
良い: 「認証バイパスの脆弱性で、ユーザーのゲームデータと決済情報にアクセスできた」

悪い: 「私たちのゲーム体験にも影響があるかもしれない」
良い: 「Xbox Liveの1億アカウントが対象で、パスワード変更が必要になる可能性がある」

【出力 (JSON のみ・他の文字は一切含めない)】
```json
{{
  "shorts_hook": "衝撃の結論を凝縮した10字以内のフレーズ (例:「OpenAI無料で人間超え」「Google検索が消える」)",
  "shorts_script": "ナナミのセリフ (200〜250文字・話し言葉・改行なし・①〜④の構成で・禁止ワード使用禁止)",
  "shorts_title": "【テック速報】で始まるタイトル (30字以内・具体的な固有名詞を必ず入れる・抽象的NG)",
  "image_prompts": [
    "cinematic tech background prompt in English (dark, moody, futuristic, no text)",
    "second background image prompt in English",
    "third background image prompt in English"
  ]
}}
```
"""


def generate_shorts_script(
    script_data: Dict,
    api_key: str,
    provider: str = "anthropic",
    model: str = "",
    openai_api_key: str = "",
) -> Dict:
    """
    メイン動画の script_data から Shorts 用スクリプトを生成。
    segments[0] (最重要トピック) を使用。

    Returns:
        {
            "shorts_hook": str,
            "shorts_script": str,
            "shorts_title": str,
            "image_prompts": List[str]
        }
    """
    segments = script_data.get("segments", [])
    if not segments:
        raise ValueError("segments が空です。先にメインスクリプトを生成してください。")

    seg = segments[0]
    prompt = SHORTS_TEMPLATE.format(
        headline=seg.get("headline", ""),
        key_point=seg.get("key_point", ""),
        wow_fact=seg.get("wow_fact", ""),
        action=seg.get("action", ""),
    )

    logger.info("Shorts スクリプト生成中...")

    from processors.script_writer import _call_anthropic, _call_openai

    response_text = (
        _call_openai(openai_api_key or api_key, model, prompt)
        if provider == "openai"
        else _call_anthropic(api_key, model, prompt)
    )

    def _extract_json(text: str) -> str:
        m = re.search(r"```(?:json)?\s*(\{)", text)
        if m:
            start = m.start(1)
            depth = 0
            for i in range(start, len(text)):
                depth += (text[i] == "{") - (text[i] == "}")
                if depth == 0:
                    return text[start : i + 1]
        b = text.find("{")
        if b >= 0:
            depth = 0
            for i in range(b, len(text)):
                depth += (text[i] == "{") - (text[i] == "}")
                if depth == 0:
                    return text[b : i + 1]
        raise ValueError("JSONを抽出できませんでした")

    data = json.loads(_extract_json(response_text))
    data.setdefault("shorts_hook", "これ知らないとヤバい")
    data.setdefault("shorts_script", "")
    data.setdefault(
        "shorts_title",
        script_data.get("title", "【テック速報】今日のITニュース")[:30],
    )
    data.setdefault(
        "image_prompts",
        [
            "futuristic AI chip glowing blue dark background cinematic 4k",
            "digital data stream neon abstract technology dark",
            "modern tech city night aerial view neon lights",
        ],
    )

    logger.info(f"Shorts スクリプト生成完了: '{data['shorts_title']}'")
    return data


# ── ニュース直接入力テンプレート (Shorts 単体パイプライン用) ──

_SHORTS_FROM_NEWS_TEMPLATE = """\
以下の最新ITニュース1件から、YouTubeショート動画 (45〜55秒) のスクリプトを生成してください。

【ニュース】
タイトル: {title}
内容: {content}

【構成ルール — 必ずこの順番で書くこと】
① 衝撃の結論を最初の1文でズバリ言い切る
   例:「OpenAIがついに人間超えのAIを無料公開した」「Googleが検索を廃止すると発表した」
   ポイント: 結論を最初に言うことで「え、なんで!?」と続きを聞きたくさせる

② 「実は〜」「なぜかというと〜」で背景・仕組みを解説 (驚きの理由を説明)

③ 「つまり私たちの生活・仕事に〇〇な影響がある」と具体的に落とし込む

④ 「気になった人はチャンネル登録して最新テックニュースをゲットしてね！」で締める

【その他ルール】
- ナナミ (女性MC) の一人語り・話し言葉のみ
- 合計 200〜250文字 (45〜55秒で読める量)
- 最初の1文で視聴者を釘付けにすること (ここが最重要)

【絶対禁止ワード — 使ったら失格】
以下のような「何も言っていない言葉」は一切使うな:
「想定外の穴」「影響が出るかも」「安全性が心配」「注目されています」
「今後の動向に注目」「私たちの生活に影響」「セキュリティが問題」
→ 代わりに: 具体的に何が起きたか・何のデータが漏れたか・何人が被害を受けたか
   を数字と固有名詞で言い切ること

【良い例 vs 悪い例】
悪い: 「セキュリティに想定外の穴があって影響が出るかも」
良い: 「認証バイパスの脆弱性で、ユーザーのゲームデータと決済情報にアクセスできた」

悪い: 「私たちのゲーム体験にも影響があるかもしれない」
良い: 「Xbox Liveの1億アカウントが対象で、パスワード変更が必要になる可能性がある」

【出力 (JSON のみ・他の文字は一切含めない)】
```json
{{
  "shorts_hook": "衝撃の結論を凝縮した10字以内のフレーズ (例:「OpenAI無料で人間超え」「Google検索が消える」)",
  "shorts_script": "ナナミのセリフ (200〜250文字・話し言葉・改行なし・①〜④の構成で・禁止ワード使用禁止)",
  "shorts_title": "【テック速報】で始まるタイトル (30字以内・具体的な固有名詞を必ず入れる・抽象的NG)",
  "image_prompts": [
    "cinematic tech background prompt in English (dark, moody, futuristic, no text)",
    "second background image prompt in English",
    "third background image prompt in English"
  ]
}}
```
"""

_DEFAULT_IMAGE_PROMPTS = [
    "futuristic AI chip glowing blue dark background cinematic 4k",
    "digital data stream neon abstract technology dark",
    "modern tech city night aerial view neon lights",
]


def generate_shorts_from_news(
    news_items: List[Dict],
    api_key: str,
    provider: str = "anthropic",
    model: str = "",
    openai_api_key: str = "",
) -> Dict:
    """
    ニュース記事リストから直接 Shorts スクリプトを生成。
    Shorts 単体パイプライン (12:00 / 18:00) 用。
    使用済みトピックを除外してスコア上位1件を使用。
    """
    if not news_items:
        raise ValueError("ニュースが空です")

    from processors.shorts_tracker import filter_unused_news, mark_used

    # 使用済みを除外してからスコア順に並べる
    unused_news = filter_unused_news(news_items)
    sorted_news = sorted(unused_news, key=lambda x: x.get("score", 0), reverse=True)
    item = sorted_news[0]
    logger.info(f"未使用ニュース {len(unused_news)}/{len(news_items)} 件から選択: {item.get('title', '')[:50]}")

    content = (item.get("article_content") or item.get("summary") or "")[:600]
    prompt = _SHORTS_FROM_NEWS_TEMPLATE.format(
        title=item.get("title", ""),
        content=content,
    )

    logger.info(f"Shorts スクリプト生成中 (ニュース直接): {item.get('title', '')[:50]}")

    from processors.script_writer import _call_anthropic, _call_openai

    response_text = (
        _call_openai(openai_api_key or api_key, model, prompt)
        if provider == "openai"
        else _call_anthropic(api_key, model, prompt)
    )

    def _extract_json(text: str) -> str:
        m = re.search(r"```(?:json)?\s*(\{)", text)
        if m:
            start = m.start(1)
            depth = 0
            for i in range(start, len(text)):
                depth += (text[i] == "{") - (text[i] == "}")
                if depth == 0:
                    return text[start : i + 1]
        b = text.find("{")
        if b >= 0:
            depth = 0
            for i in range(b, len(text)):
                depth += (text[i] == "{") - (text[i] == "}")
                if depth == 0:
                    return text[b : i + 1]
        raise ValueError("JSONを抽出できませんでした")

    data = json.loads(_extract_json(response_text))
    data.setdefault("shorts_hook", "これ知らないとヤバい")
    data.setdefault("shorts_script", "")
    data.setdefault("shorts_title", "【テック速報】今日のITニュース")
    data.setdefault("image_prompts", _DEFAULT_IMAGE_PROMPTS)

    # 使用済みとして記録
    mark_used(item.get("url", ""), item.get("title", ""))

    logger.info(f"Shorts スクリプト生成完了: '{data['shorts_title']}'")
    return data
