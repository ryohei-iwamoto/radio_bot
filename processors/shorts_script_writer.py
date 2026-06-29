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
以下のITニュース情報から、YouTubeショート動画 (55〜65秒) のスクリプトを生成してください。

【元ニュース】
見出し: {headline}
キーポイント: {key_point}
衝撃の事実: {wow_fact}
今日からできること: {action}

【構成ルール — 必ずこの順番で書くこと】
① 衝撃の結論を最初の1文でズバリ言い切る (固有名詞・数字必須)
   例:「OpenAIがついに人間超えのAIを無料公開した」「Googleが検索を廃止すると発表した」
   ポイント: 結論を最初に言うことで「え、なんで!?」と続きを聞きたくさせる

② 「この〇〇って何者かっていうと〜」で登場人物・企業・グループの素性を説明
   視聴者は名前を聞いたことがない前提で、「どんな存在か」を1〜2文で説明する
   例 (ハッカー集団の場合): 「このBlissってグループ、実は3年前にソニーも攻撃した超有名なハッカー集団で」
   例 (企業の場合): 「OpenAIって、もともとイーロン・マスクたちが作った非営利団体で、今や世界最大のAI企業で」

③ 「なぜかというと〜」「具体的にどうやってかというと〜」で仕組み・手口を解説
   「ハッキングされた」「脆弱性があった」で終わらせない。「どうやって」を中学生でもわかる言葉で
   例: 「ログイン画面に特殊な文字列を入力すると管理者として入れちゃう抜け穴があって」

④ 「つまり〇〇な人は〜なので、今すぐ〜してください」と具体的な影響と行動を言い切る
   数字・固有名詞を必ず入れること。「影響があるかもしれない」はNG

⑤ 「気になった人はチャンネル登録して最新テックニュースをゲットしてね！」で締める

【その他ルール】
- ナナミ (女性MC) の一人語り・話し言葉のみ
- 合計 280〜350文字 (55〜65秒で読める量)
- 最初の1文で視聴者を釘付けにすること (ここが最重要)

【絶対禁止ワード — 使ったら失格】
「想定外の穴」「影響が出るかも」「安全性が心配」「注目されています」
「今後の動向に注目」「私たちの生活に影響」「セキュリティが問題」「多くのユーザーに影響」
→ 代わりに: 具体的に何が起きたか・何のデータが漏れたか・何人が被害を受けたかを数字で

【良い例 vs 悪い例】
悪い: 「マイクロソフトのXboxがハッキングされました。セキュリティに問題がありました。多くのユーザーに影響が出るかもしれません。」
良い: 「マイクロソフトのXbox Liveが、ハッカー集団Blissにやられました。このBlissってグループ、実は去年PlayStation Networkも落とした超凶悪なグループで。ログイン認証をバイパスする脆弱性を使って、1億2千万アカウントのパスワードとクレカ情報にアクセスされたんです。Xboxアカウント持ってる人は今すぐパスワード変えてください。」

【出力 (JSON のみ・他の文字は一切含めない)】
```json
{{
  "shorts_hook": "衝撃の結論を凝縮した10字以内のフレーズ (例:「Xbox1億人流出」「OpenAI無料で人間超え」)",
  "shorts_script": "ナナミのセリフ (280〜350文字・話し言葉・改行なし・①〜⑤の構成で・禁止ワード使用禁止・WHO/HOW必須)",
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

    def _extract_json(text: str) -> str:
        if not text:
            raise ValueError("APIレスポンスが空またはNullです")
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

    data = None
    for attempt in range(1, 4):
        try:
            response_text = (
                _call_openai(openai_api_key or api_key, model, prompt)
                if provider == "openai"
                else _call_anthropic(api_key, model, prompt)
            )
            data = json.loads(_extract_json(response_text))
            break
        except Exception as e:
            logger.warning(f"Shorts スクリプト生成失敗 (試行{attempt}/3): {e}")
            if attempt == 3:
                raise
            logger.info("リトライします...")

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
以下の最新ITニュース1件から、YouTubeショート動画 (55〜65秒) のスクリプトを生成してください。

【ニュース】
タイトル: {title}
内容: {content}

【構成ルール — 必ずこの順番で書くこと】
① 衝撃の結論を最初の1文でズバリ言い切る (固有名詞・数字必須)
   例:「OpenAIがついに人間超えのAIを無料公開した」「Googleが検索を廃止すると発表した」
   ポイント: 結論を最初に言うことで「え、なんで!?」と続きを聞きたくさせる

② 「この〇〇って何者かっていうと〜」で登場人物・企業・グループの素性を説明 (1〜2文)
   視聴者は名前を聞いたことがない前提。「どんな存在か・過去に何をしたか」を伝える
   例: 「このBlissってグループ、実は去年PlayStationも落とした超有名なハッカー集団で」
   例: 「このAnthropicって、元OpenAIのメンバーが作った会社で、GoogleやAmazonが出資してる企業で」

③ 「なぜかというと〜」「どうやったかというと〜」で仕組み・手口を具体的に解説
   「ハッキングされた」「発表された」で終わらせない。「どうやって」を中学生でもわかる言葉で
   例: 「ログイン画面に特殊なコードを入れると管理者として侵入できる抜け穴があって」

④ 「Xboxアカウント持ってる人は今すぐパスワード変えてください」など具体的な行動を言い切る
   数字・固有名詞必須。「影響があるかも」はNG

⑤ 「気になった人はチャンネル登録して最新テックニュースをゲットしてね！」で締める

【その他ルール】
- ナナミ (女性MC) の一人語り・話し言葉のみ
- 合計 280〜350文字 (55〜65秒で読める量)
- 最初の1文で視聴者を釘付けにすること (ここが最重要)

【絶対禁止ワード — 使ったら失格】
「想定外の穴」「影響が出るかも」「安全性が心配」「注目されています」
「今後の動向に注目」「私たちの生活に影響」「セキュリティが問題」「多くのユーザーに影響」
→ 代わりに: 具体的に何が起きたか・何のデータが漏れたか・何人が被害を受けたかを数字で

【良い例 vs 悪い例】
悪い: 「マイクロソフトのXboxがハッキングされました。セキュリティに問題がありました。多くのユーザーに影響が出るかもしれません。」
良い: 「マイクロソフトのXbox Liveが、ハッカー集団Blissにやられました。このBlissってグループ、実は去年PlayStation Networkも落とした超凶悪なグループで。ログイン認証をバイパスする脆弱性を使って、1億2千万アカウントのパスワードとクレカ情報にアクセスされたんです。Xboxアカウント持ってる人は今すぐパスワード変えてください。」

【出力 (JSON のみ・他の文字は一切含めない)】
```json
{{
  "shorts_hook": "衝撃の結論を凝縮した10字以内のフレーズ (例:「Xbox1億人流出」「OpenAI無料で人間超え」)",
  "shorts_script": "ナナミのセリフ (280〜350文字・話し言葉・改行なし・①〜⑤の構成で・禁止ワード使用禁止・WHO/HOW必須)",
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

    from processors.news_dedup import filter_news, mark_used as _mark_used

    # 使用済みを除外してからスコア順に並べる
    unused_news = filter_news(news_items, pipeline="shorts")
    sorted_news = sorted(unused_news, key=lambda x: x.get("score", 0), reverse=True)
    item = sorted_news[0]
    logger.info(f"未使用ニュース {len(unused_news)}/{len(news_items)} 件から選択: {item.get('title', '')[:50]}")

    content = (item.get("article_content") or item.get("summary") or "")[:600]

    # フィードバックループが決定した設定値を適用
    who_lines = 2
    how_lines = 2
    banned    = []
    try:
        from processors.feedback_loop import get_script_config
        cfg       = get_script_config()
        who_lines = cfg.get("who_explanation_lines", 2)
        how_lines = cfg.get("how_explanation_lines", 2)
        banned    = cfg.get("banned_topic_patterns", [])
    except Exception:
        pass

    # 禁止トピックチェック (該当しても除外はせず警告のみ)
    if banned and any(p in item.get("title", "") for p in banned):
        logger.warning(f"[shorts] 禁止トピックパターン該当: {item.get('title','')[:50]}")

    # WHO/HOW の強度をプロンプトに反映
    depth_note = ""
    if who_lines > 0 or how_lines > 0:
        depth_note = (
            f"\n【AI決定: 説明の深さ】\n"
            + (f"- 登場人物・企業・グループの素性説明を最低{who_lines}文入れること\n" if who_lines > 0 else "")
            + (f"- 「どうやって起きたか」の説明を最低{how_lines}文入れること\n" if how_lines > 0 else "")
        )

    prompt = _SHORTS_FROM_NEWS_TEMPLATE.format(
        title=item.get("title", ""),
        content=content,
    ) + depth_note

    logger.info(f"Shorts スクリプト生成中 (ニュース直接): {item.get('title', '')[:50]}")

    from processors.script_writer import _call_anthropic, _call_openai

    def _extract_json(text: str) -> str:
        if not text:
            raise ValueError("APIレスポンスが空またはNullです")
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

    data = None
    for attempt in range(1, 4):
        try:
            response_text = (
                _call_openai(openai_api_key or api_key, model, prompt)
                if provider == "openai"
                else _call_anthropic(api_key, model, prompt)
            )
            data = json.loads(_extract_json(response_text))
            break
        except Exception as e:
            logger.warning(f"Shorts スクリプト生成失敗 (試行{attempt}/3): {e}")
            if attempt == 3:
                raise
            logger.info("リトライします...")
    data.setdefault("shorts_hook", "これ知らないとヤバい")
    data.setdefault("shorts_script", "")
    data.setdefault("shorts_title", "【テック速報】今日のITニュース")
    data.setdefault("image_prompts", _DEFAULT_IMAGE_PROMPTS)

    # 使用済みとして記録 (URL + タイトルをheadlineとして保存)
    _mark_used([item], [item.get("title", "")], pipeline="shorts")

    logger.info(f"Shorts スクリプト生成完了: '{data['shorts_title']}'")
    return data
