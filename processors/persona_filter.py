"""
ペルソナベースのニュースフィルタリング

対象ペルソナ: テック速報チャンネルの視聴者
→ 20〜35歳の会社員・学生・フリーランス
→ ChatGPTは知っているが API は知らない層
→ 「自分に関係ある?」「無料で使える?」「仕事が変わる?」が気になる

フロー:
  1. AIがニュース候補のタイトルをペルソナ適合度でスコアリング (0〜10点)
  2. 高スコア件数が閾値を下回れば補完フィードから追加取得・再スコアリング
  3. ペルソナスコア降順で返す
"""
import json
import logging
import os
import re
from typing import List, Dict

logger = logging.getLogger(__name__)

_PERSONA_CONFIG_FILE = "persona_config.json"

# ── ペルソナ定義 (デフォルト) ──
# feedback_loop.py が persona_config.json に改善済み定義を保存した場合はそちらを優先使用
PERSONA = """
【テック速報】視聴者のペルソナ:
- 年齢: 20〜35歳の会社員・学生・フリーランス
- ITリテラシー: ChatGPTは知っている、APIやOSSは知らない、という層
- 動機: 「流行り遅れたくない」「仕事や生活に役立てたい」「ちょっと賢くなりたい」
- 好きなテーマ (高スコア):
  ・生成AI・ChatGPT・Gemini・Claudeの新機能、使い方、無料/有料変更
  ・Apple・Google・Microsoft・Metaの新製品・新サービス発表
  ・「〇〇が無料になった」「〇〇が廃止される」「値上げ・値下げ」
  ・仕事が変わる系: 「AIで〇〇の仕事が消える/生まれる」
  ・スマホアプリ・SNS・サブスクの話 (身近なもの)
  ・サイバー攻撃・個人情報漏洩 (「自分のデータは大丈夫?」)
  ・日本語で使える・日本でも提供開始、という話
- 嫌いなテーマ (低スコア):
  ・B2Bエンタープライズ向けサービス・SaaS
  ・低レイヤー技術 (カーネル・コンパイラ・OSS開発)
  ・金融・株・仮想通貨・NFT
  ・海外政治・規制・法律の詳細
  ・学術論文・ベンチマーク比較だけの話
  ・英語のみで提供・日本未対応のもの
"""

# 補完スクレイピングのトリガー条件
SCORE_THRESHOLD = 5       # このスコア以上を「良い記事」とみなす
MIN_HIGH_SCORE_ITEMS = 3  # 良い記事がこれ未満なら補完フィードを取得

# 補完フィード (既存 rss_feeds と被らないもの)
SUPPLEMENTARY_FEEDS = [
    {"url": "https://jp.techcrunch.com/feed/", "category": "tech"},
    {"url": "https://ascii.jp/rss/", "category": "tech"},
    {"url": "https://www.itmedia.co.jp/news/rss/2.0/news_bursts.xml", "category": "tech"},
    {"url": "https://www.watch.impress.co.jp/data/rss/1.0/pcw/feed.rdf", "category": "tech"},
]

def _get_persona() -> str:
    """有効なペルソナ定義を返す (persona_config.json があれば優先)"""
    if os.path.exists(_PERSONA_CONFIG_FILE):
        try:
            with open(_PERSONA_CONFIG_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if data.get("persona"):
                return data["persona"]
        except Exception:
            pass
    return PERSONA


_SCORE_PROMPT = """\
あなたはYouTubeチャンネル「テック速報」のコンテンツ編集者です。
以下のペルソナを持つ視聴者にとって「どれだけ見たくなるか」を採点してください。

{persona}

【ニュース候補】
{news_list}

各候補をペルソナへの適合度で 0〜10 点採点:
10点 = 絶対に見たくなる・誰もが気になる
7〜9点 = かなり興味ある
5〜6点 = そこそこ興味ある
3〜4点 = あまり関係ない
0〜2点 = 全く刺さらない・難しすぎる

JSONのみで回答 (説明なし):
{{"scores": [{{"id": "A", "score": 8}}, {{"id": "B", "score": 3}}, ...]}}
"""


def score_by_persona(
    news_items: List[Dict],
    api_key: str,
    provider: str = "anthropic",
    model: str = "",
    openai_api_key: str = "",
) -> List[Dict]:
    """
    AIを使ってニュース候補をペルソナ適合度でスコアリング。
    各アイテムに persona_score (0-10) を追加して返す。
    """
    if not news_items:
        return news_items

    # ID付きリスト (最大26件 A-Z)
    candidates = [
        {"id": chr(65 + i), "title": item.get("title", ""), "source": item.get("source", "")}
        for i, item in enumerate(news_items[:26])
    ]
    news_list_text = "\n".join(
        f'{c["id"]}. [{c["source"]}] {c["title"]}' for c in candidates
    )

    prompt = _SCORE_PROMPT.format(persona=_get_persona(), news_list=news_list_text)

    score_map: Dict[str, int] = {}
    try:
        if provider == "openai":
            from openai import OpenAI
            client = OpenAI(api_key=openai_api_key or api_key)
            resp = client.chat.completions.create(
                model=model or "gpt-4o-mini",
                max_tokens=1024,
                response_format={"type": "json_object"},
                messages=[{"role": "user", "content": prompt}],
            )
            raw = resp.choices[0].message.content or ""
        else:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = msg.content[0].text if msg.content else ""

        m = re.search(r'\{.*\}', raw, re.DOTALL)
        parsed = json.loads(m.group()) if m else json.loads(raw)
        score_map = {r["id"]: int(r.get("score", 5)) for r in parsed.get("scores", [])}
        logger.info(f"[persona] スコアリング完了: {len(score_map)}件")

    except Exception as e:
        logger.warning(f"[persona] AIスコアリング失敗 → デフォルトスコア5: {e}")
        score_map = {chr(65 + i): 5 for i in range(len(candidates))}

    for i, item in enumerate(news_items[:26]):
        item["persona_score"] = score_map.get(chr(65 + i), 5)
    for item in news_items[26:]:
        item.setdefault("persona_score", 5)

    return news_items


def filter_by_persona(
    news_items: List[Dict],
    api_key: str,
    provider: str = "anthropic",
    model: str = "",
    openai_api_key: str = "",
) -> List[Dict]:
    """
    ペルソナスコアリングを実行し、スコア順に並び替えて返す。
    スコアが閾値以上の件数が不足していれば補完スクレイピングも行う。

    Returns:
        persona_score 降順 (同点は HN score 降順) に並んだニュースリスト
    """
    logger.info(f"[persona] フィルタリング開始: {len(news_items)}件")

    scored = score_by_persona(news_items, api_key, provider, model, openai_api_key)

    high_score = [x for x in scored if x.get("persona_score", 0) >= SCORE_THRESHOLD]
    logger.info(f"[persona] スコア{SCORE_THRESHOLD}以上: {len(high_score)}件")

    if len(high_score) < MIN_HIGH_SCORE_ITEMS:
        logger.info(
            f"[persona] 高スコア不足 ({len(high_score)} < {MIN_HIGH_SCORE_ITEMS})"
            " → 補完スクレイピング実行"
        )
        extra = _fetch_supplementary()
        if extra:
            existing_urls = {x.get("url", "") for x in scored}
            new_items = [x for x in extra if x.get("url", "") not in existing_urls]
            logger.info(f"[persona] 補完ニュース: {len(new_items)}件追加")
            if new_items:
                scored_extra = score_by_persona(
                    new_items, api_key, provider, model, openai_api_key
                )
                scored = scored + scored_extra

        # 補完後も高スコアが足りているか再確認
        high_score_after = [x for x in scored if x.get("persona_score", 0) >= SCORE_THRESHOLD]
        if len(high_score_after) < MIN_HIGH_SCORE_ITEMS:
            best = max((x.get("persona_score", 0) for x in scored), default=0)
            logger.warning(
                f"[persona] ⚠ 補完後も高スコア記事が不足 ({len(high_score_after)}件, 最高{best}点)。"
                " 今日のニュースはペルソナ適合度が低い可能性があります。"
                " 最善候補で続行します。"
            )

    result = sorted(
        scored,
        key=lambda x: (x.get("persona_score", 0), x.get("score", 0)),
        reverse=True,
    )

    logger.info("[persona] 上位5件:")
    for item in result[:5]:
        logger.info(
            f"  {item.get('persona_score', '?')}点 [{item.get('source', '')}]"
            f" {item.get('title', '')[:60]}"
        )

    return result


def _fetch_supplementary() -> List[Dict]:
    """補完フィードからニュースを追加取得する"""
    try:
        from fetchers.rss_fetcher import fetch_rss_news
        items = fetch_rss_news(SUPPLEMENTARY_FEEDS, max_per_feed=5)
        logger.info(f"[persona] 補完フィード取得: {len(items)}件")
        return items
    except Exception as e:
        logger.warning(f"[persona] 補完スクレイピング失敗: {e}")
        return []
