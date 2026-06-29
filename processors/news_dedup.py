"""
ニュース重複防止モジュール
- URLベース    : 同じURL記事は7日間スキップ (高速・無コスト)
- トピック判定 : AIが意味的な重複を判定 (14日間有効)
  → キーワード一致ではなく「同じ出来事か」を意味レベルで判断
- pipeline="long" / "shorts" で独立管理
  → long ↔ shorts 間の被りは許容 (同じネタを両方で使ってOK)
"""
import json
import logging
import os
import re
from datetime import datetime, timedelta
from typing import List

logger = logging.getLogger(__name__)

DEDUP_FILE = "used_topics.json"
URL_KEEP_DAYS = 7
TOPIC_KEEP_DAYS = 14

_AI_PROMPT = """\
あなたはニュース重複判定アシスタントです。テレビ番組の編成担当者として、「視聴者が既に聞いた話」かどうかを判定してください。

【過去に放送済みのトピック一覧】
{used_list}

【今回の候補記事タイトル一覧】
{candidate_list}

各候補について「過去トピックと同じテーマかどうか」を判定してください。

【「同じテーマ」と判断する基準】
- 同じ企業・製品・人物の同じ出来事を報じている
- 角度が少し違っても、視聴者が「もうその話聞いた」と感じるレベル
- 例: 「OpenAIがGPT-5発表」と「GPT-5の性能が人間超え」→ 同じ (true)
- 例: 「OpenAIがGPT-5発表」と「MetaがLlama更新」→ 別 (false)
- 例: 「Appleの新iPhone発売」と「iPhone 16の購入レビュー」→ 同じ (true)

JSONのみで回答。余分な説明・コードブロック不要:
{{"results": [{{"id": "A", "duplicate": true}}, {{"id": "B", "duplicate": false}}]}}
"""


# ===== 内部ユーティリティ =====

def _load() -> dict:
    if os.path.exists(DEDUP_FILE):
        with open(DEDUP_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"long": [], "shorts": []}


def _save(data: dict):
    with open(DEDUP_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _get_valid_entries(pipeline: str, entry_type: str, max_days: int) -> list:
    data = _load()
    now = datetime.now()
    return [
        e for e in data.get(pipeline, [])
        if e.get("type") == entry_type
        and (now - datetime.fromisoformat(e["date"])).days < max_days
    ]


def _ai_check_duplicates(candidates: list, used_headlines: list, api_key: str, provider: str) -> dict:
    """
    AIを使って候補記事が過去トピックと重複するか一括判定。

    Args:
        candidates     : [{"id": "A", "title": "..."}, ...]
        used_headlines : 過去に使用したヘッドライン文字列リスト
        api_key        : APIキー
        provider       : "anthropic" | "openai"

    Returns:
        {"A": True, "B": False, ...}  True=重複
    """
    if not used_headlines:
        return {c["id"]: False for c in candidates}

    used_list = "\n".join(f"{i+1}. {h}" for i, h in enumerate(used_headlines))
    candidate_list = "\n".join(f"{c['id']}. {c['title']}" for c in candidates)

    prompt = _AI_PROMPT.format(used_list=used_list, candidate_list=candidate_list)

    if provider == "openai":
        from openai import OpenAI
        client = OpenAI(api_key=api_key)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            max_tokens=512,
            response_format={"type": "json_object"},
            messages=[{"role": "user", "content": prompt}],
        )
        raw = resp.choices[0].message.content
    else:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text

    # JSON抽出
    m = re.search(r'\{.*\}', raw, re.DOTALL)
    parsed = json.loads(m.group()) if m else json.loads(raw)
    results = parsed.get("results", [])
    return {r["id"]: r.get("duplicate", False) for r in results}


def _keyword_fallback(title: str, used_headlines: list) -> bool:
    """AIが使えない場合のキーワードベースフォールバック"""
    def extract(text):
        en   = {w.lower() for w in re.findall(r'[A-Za-z]{3,}', text)}
        kata = set(re.findall(r'[ァ-ヶー]{4,}', text))
        nums = set(re.findall(r'\d+[%億万兆ドル円TBGMK]+', text))
        return en | kata | nums

    ka = extract(title)
    if not ka:
        return False
    for uh in used_headlines:
        kb = extract(uh)
        if kb and len(ka & kb) / len(ka | kb) >= 0.45:
            return True
    return False


# ===== 公開API =====

def filter_news(news_items: list, pipeline: str = "long", api_key: str = "", provider: str = "") -> list:
    """
    使用済みニュースをフィルタリングして返す。

    Args:
        news_items: ニュースアイテムのリスト
        pipeline  : "long" | "shorts"
        api_key   : AI API キー (空の場合はconfigから自動取得)
        provider  : "anthropic" | "openai" (空の場合はconfigから自動取得)

    Returns:
        重複を除いたニュースリスト。全件除外された場合は元のリストをそのまま返す。
    """
    # API key / provider を config から補完
    if not api_key or not provider:
        try:
            from config import config as _cfg
            api_key  = api_key  or (_cfg.anthropic_api_key if _cfg.ai_provider == "anthropic" else _cfg.openai_api_key)
            provider = provider or _cfg.ai_provider
        except Exception:
            pass

    # ── Step 1: URL完全一致フィルター (高速) ──
    used_urls = {
        e["value"]
        for e in _get_valid_entries(pipeline, "url", URL_KEEP_DAYS)
    }
    url_filtered = []
    url_skipped = 0
    for item in news_items:
        if item.get("url", "") and item["url"] in used_urls:
            url_skipped += 1
        else:
            url_filtered.append(item)

    if url_skipped:
        logger.info(f"[dedup/{pipeline}] URL重複除外: {url_skipped}件")

    if not url_filtered:
        logger.warning(f"[dedup/{pipeline}] URL除外で全件消滅 → フォールバック: 全件使用")
        return news_items

    # ── Step 2: トピック重複チェック (AI) ──
    used_headlines = [
        e["value"]
        for e in _get_valid_entries(pipeline, "headline", TOPIC_KEEP_DAYS)
    ]

    if not used_headlines:
        return url_filtered  # 過去実績なし → 全件OK

    # 候補リストをID付きで準備
    candidates = [
        {"id": chr(65 + i), "title": item.get("title", "")}
        for i, item in enumerate(url_filtered[:26])  # A-Z最大26件
    ]

    duplicate_map: dict = {}
    use_ai = bool(api_key and provider)

    if use_ai:
        try:
            duplicate_map = _ai_check_duplicates(candidates, used_headlines, api_key, provider)
            logger.info(f"[dedup/{pipeline}] AI重複判定完了: {len(candidates)}件チェック")
        except Exception as e:
            logger.warning(f"[dedup/{pipeline}] AI判定失敗 → キーワードフォールバック: {e}")
            use_ai = False

    if not use_ai:
        duplicate_map = {
            c["id"]: _keyword_fallback(c["title"], used_headlines)
            for c in candidates
        }

    filtered = []
    topic_skipped = 0
    for i, item in enumerate(url_filtered[:26]):
        cid = chr(65 + i)
        if duplicate_map.get(cid, False):
            logger.debug(f"[dedup/{pipeline}] トピック重複スキップ: {item.get('title', '')[:50]}")
            topic_skipped += 1
        else:
            filtered.append(item)

    # 26件超の残りは無条件で追加 (稀なケース)
    filtered.extend(url_filtered[26:])

    if topic_skipped:
        logger.info(f"[dedup/{pipeline}] トピック重複除外: {topic_skipped}件 → 残り {len(filtered)}/{len(news_items)} 件")

    if not filtered:
        logger.warning(f"[dedup/{pipeline}] 全件重複 → フォールバック: 全件使用")
        return news_items

    return filtered


def mark_used(news_items: list, headlines: list, pipeline: str = "long"):
    """
    使用済みとして記録する。パイプライン成功後に呼ぶこと。

    Args:
        news_items: 実際に使用したニュースアイテム (URLを記録)
        headlines : 使用したセグメントのヘッドライン文字列リスト
        pipeline  : "long" | "shorts"
    """
    data = _load()
    now_iso = datetime.now().isoformat()
    entries = data.get(pipeline, [])

    url_count = 0
    for item in news_items:
        url = item.get("url", "")
        if url:
            entries.append({"type": "url", "value": url, "date": now_iso})
            url_count += 1

    hl_count = 0
    for hl in headlines:
        if hl:
            entries.append({"type": "headline", "value": hl, "date": now_iso})
            hl_count += 1

    data[pipeline] = entries
    _save(data)
    logger.info(f"[dedup/{pipeline}] 記録完了: URL {url_count}件 + headline {hl_count}件")
