"""
パフォーマンスフィードバックループ

「予測スコア vs 実際の再生数・視聴維持率」を分析し、
動画の選題・構成指示を自動改善する。

蓄積先:
  experiment_log.json ... 全アップロード履歴 + 改善履歴 (轍を踏まないため)
  script_config.json  ... 選題・構成の設定値 (script_writer.py が毎回読み込む)

改善の流れ:
  1. 意思決定を行う
  2. 次回の feedback 実行時に「その決定の後に実績が変化したか」を自動評価
  3. 評価結果を含む履歴を次の意思決定に渡す
"""
import json
import logging
import os
import re
from datetime import datetime, timedelta
from typing import List, Optional

logger = logging.getLogger(__name__)

EXPERIMENT_LOG = "experiment_log.json"
SCRIPT_CONFIG  = "script_config.json"
PROMPT_CONFIG  = "prompt_config.json"

# ===== 書き換え可能なプロンプトルール (デフォルト値) =====
# script_writer.py の SYSTEM_PROMPT から分離した「コンテンツ品質ルール」セクション。
# フィードバックループが実績データを元に書き換える。
DEFAULT_SYSTEM_RULES = """\
【ケイタが必ず説明する3点セット (これを省くのは絶対NG)】
① 「誰が・何者か」の説明
   ハッカー集団・企業・サービス・人物が登場したら「それって何者なの?」を必ず説明する
   例: ハッカー集団 → 「このグループ、実はもう何年も活動してて、過去にも〇〇社を攻撃したことで有名で」
   例: 企業 → 「このOpenAIってどんな会社かっていうと、もともとマスクさんとかが作った非営利団体で、それが今や〜」
② 「どうやって起きたか」の説明
   抽象的な「ハッキングされた」「脆弱性があった」で終わらせない。
   「どうやって侵入したか/どういう仕組みで動くか」を中学生にわかるレベルで必ず説明する
   例: 「まあ雑に言うと、Xboxのログイン画面に裏口みたいな抜け穴があって、そこに特定の文字列を入れると管理者権限で入れちゃうんですよ」
③ 「具体的に何が起きたか・数字・固有名詞」
   「多くのユーザーが被害」はNG。「1億2千万アカウントのパスワードと支払い情報が」のように具体的に言い切る

【面白いコンテンツを作る鉄則】
1. ナナミの「全くわかってない疑問」が笑いと納得を生む
   例: ケイタ「このAIはクラウドで動いていて〜」
       ナナミ「あの、クラウドって雲ですよね。雲でどうやって動くんですか」
       ケイタ「あー、雲じゃなくて、インターネット上のサーバーのことで。要は他人のパソコンで動かしてる感じ」
       ナナミ「他人のパソコン? それって大丈夫なんですか」

2. 説明は必ず「身近なたとえ」でしめる
   技術的な説明 → 「要は〜と同じで」のたとえ話 → ナナミが「あ、なるほど」と納得
   例: 「LLMって、大量の文章を読んで文章の続きを予測するAIで、
        要はスマホの予測変換が死ぬほど賢くなった感じです」

3. 「So what?」= 視聴者の生活・仕事・お金への影響を必ず入れる
   NG: 「〇〇が新機能を発表しました」
   OK: ナナミ「それって私たちには関係ある話ですか?」
       ケイタ「めちゃくちゃあって、〜みたいな感じで使えるんですよ」

4. 各トピックの最後に「今日からできるアクション」を1つ
   難しいことじゃなく「これだけ試してみてください」レベルで

5. 【最初の30秒 = Pattern Interrupt】最も重要なフック設計
   視聴者の33%は最初の30秒で離脱する。開始5秒以内で「え、それどういうこと?」と思わせること
   - 0〜5秒: 最も衝撃的なニュースの結論をいきなり言う (前置きゼロ)
     NG: 「こんにちは、テック速報のナナミです、今日も最新ニュースをお届けします!」
     OK: [NANAMI:intro]「ちょっと待って、OpenAIが人間のトップ研究者を超えたって本当ですか!?」
   - 5〜15秒: 価値の約束。「この動画で何がわかるか」を1文で
     例: [KEITA]「そう、今日はその話を含めて3つの衝撃ニュースを解説します」
   - 15秒以降: 通常のラジオ進行へ
   チャンネル名の読み上げ・自己紹介はフックの"後"に入れること\
"""

_ANALYSIS_PROMPT = """\
あなたはYouTubeチャンネル「テック速報」のプロデューサーです。
データを診断し、再生数・視聴維持率を改善するための具体的な設定値とプロンプトルールを決定してください。

【直近{n}本の実績データ】
{performance_data}

指標の意味:
- persona_score  : 事前AI予測「ペルソナへの適合度」(0-10点)
- views          : 実際の視聴回数
- avg_view_%     : 平均視聴維持率(%) ← 最重要。50%以上=良好 / 30%以下=要改善
- sub_gained     : 登録者増加数

【現在の設定値 (前回AIが決定した値)】
{current_config}

【過去の意思決定とその結果 (重要: 効果があった施策・なかった施策を区別して参考にすること)】
{decision_history}

【現在のプロンプトルール (書き換え可能部分)】
以下は「スクリプト生成AIへの品質ルール指示」です。データに基づき改善が必要な場合のみ書き換えてください。
変更しない場合は prompt_updates.system_rules を null にしてください。

{current_system_rules}

【あなたのタスク】
データと過去の施策結果を踏まえ、以下の設定値と (必要なら) プロンプトルールを決定してください。
「〜すべき」という提案ではなく、実際に次回から適用する値を決めること。
過去に効果がなかった施策は繰り返さないこと。

設定値の説明:
- num_topics             : 1本の動画で扱うニュースの本数 (2〜5の整数)
- intro_max_lines        : イントロのセリフ本数の上限 (視聴維持率が低ければ減らす)
- topic_min_chars        : 各トピックの最低文字数 (説明が薄ければ増やす)
- full_script_min_chars  : スクリプト全体の最低文字数
- preferred_sources      : 優先するニュースソース名のリスト (例: ["rss", "hackernews"])
- banned_topic_patterns  : 避けるべきトピックのキーワードパターンリスト (例: ["企業向けSaaS", "株価"])
- topic_hook_required    : 各トピック冒頭に小フックを入れるか (true/false)
- who_explanation_lines  : 登場人物の素性説明の最低セリフ数 (0=任意)
- how_explanation_lines  : 「どうやって起きたか」説明の最低セリフ数 (0=任意)

JSONのみで回答 (余分な説明不要):
{{
  "analysis": "3文以内の診断結果",
  "decisions": [
    {{"problem": "具体的な問題", "action": "どの設定値またはルールをどう変えるか", "reason": "なぜそうするか (過去の結果も根拠にすること)"}}
  ],
  "config": {{
    "num_topics": 3,
    "intro_max_lines": 16,
    "topic_min_chars": 1800,
    "full_script_min_chars": 7000,
    "preferred_sources": [],
    "banned_topic_patterns": [],
    "topic_hook_required": false,
    "who_explanation_lines": 2,
    "how_explanation_lines": 2
  }},
  "prompt_updates": {{
    "system_rules": null,
    "template_extra": ""
  }}
}}
"""


# ===== ログ管理 =====

def _load_log() -> dict:
    if os.path.exists(EXPERIMENT_LOG):
        with open(EXPERIMENT_LOG, encoding="utf-8") as f:
            return json.load(f)
    return {"uploads": [], "improvements": []}


def _save_log(data: dict):
    with open(EXPERIMENT_LOG, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ===== スクリプト設定管理 =====

DEFAULT_CONFIG = {
    "num_topics":             3,
    "intro_max_lines":        18,
    "topic_min_chars":        1800,
    "full_script_min_chars":  7000,
    "preferred_sources":      [],
    "banned_topic_patterns":  [],
    "topic_hook_required":    False,
    "who_explanation_lines":  2,
    "how_explanation_lines":  2,
}


def get_script_config() -> dict:
    """
    script_config.json を返す。
    なければデフォルト値を返す (ファイルは作らない)。
    """
    if os.path.exists(SCRIPT_CONFIG):
        try:
            with open(SCRIPT_CONFIG, encoding="utf-8") as f:
                data = json.load(f)
            return {**DEFAULT_CONFIG, **data}
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def _save_script_config(cfg: dict):
    cfg["updated_at"] = datetime.now().isoformat()
    with open(SCRIPT_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    logger.info("[feedback] script_config.json を更新しました")


# ===== プロンプト設定管理 =====

def get_prompt_config() -> dict:
    """
    prompt_config.json を返す。
    なければデフォルト値を返す (ファイルは作らない)。
    """
    if os.path.exists(PROMPT_CONFIG):
        try:
            with open(PROMPT_CONFIG, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"system_rules": None, "template_extra": ""}


def _save_prompt_config(cfg: dict):
    cfg["updated_at"] = datetime.now().isoformat()
    with open(PROMPT_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    logger.info("[feedback] prompt_config.json を更新しました")


# ===== 施策の効果評価 =====

def _avg_metrics(uploads: list) -> Optional[dict]:
    """analytics 取得済み動画リストの平均指標を返す。空なら None。"""
    valid = [u for u in uploads if u.get("analytics")]
    if not valid:
        return None
    return {
        "views":              sum(u["analytics"].get("views", 0) for u in valid) / len(valid),
        "avg_view_percentage":sum(u["analytics"].get("avg_view_percentage", 0) for u in valid) / len(valid),
        "subscribers_gained": sum(u["analytics"].get("subscribers_gained", 0) for u in valid) / len(valid),
        "n": len(valid),
    }


def _evaluate_improvements(uploads: list, improvements: list) -> list:
    """
    各 improvement について「適用前後の実績変化」を計算して result フィールドを付与する。

    比較ウィンドウ: 改善日から前後 14 日以内の動画を使用。
    既に result が付いている場合はスキップ (再計算しない)。
    """
    evaluated = []
    for imp in improvements:
        # 既に評価済みならそのまま
        if imp.get("result"):
            evaluated.append(imp)
            continue

        imp_date = datetime.fromisoformat(imp["date"])
        window   = timedelta(days=14)

        before_uploads = [
            u for u in uploads
            if u.get("analytics")
            and (imp_date - window) <= datetime.fromisoformat(u["date"]) < imp_date
        ]
        after_uploads = [
            u for u in uploads
            if u.get("analytics")
            and imp_date <= datetime.fromisoformat(u["date"]) <= (imp_date + window)
        ]

        before = _avg_metrics(before_uploads)
        after  = _avg_metrics(after_uploads)

        if before and after:
            delta_view_pct = after["avg_view_percentage"] - before["avg_view_percentage"]
            delta_views    = after["views"] - before["views"]
            delta_subs     = after["subscribers_gained"] - before["subscribers_gained"]

            if delta_view_pct >= 5:
                verdict = "効果あり ✓"
            elif delta_view_pct <= -5:
                verdict = "悪化 ✗"
            else:
                verdict = "変化なし –"

            imp["result"] = {
                "verdict":               verdict,
                "before_avg_view_%":     round(before["avg_view_percentage"], 1),
                "after_avg_view_%":      round(after["avg_view_percentage"], 1),
                "delta_avg_view_%":      round(delta_view_pct, 1),
                "before_avg_views":      round(before["views"]),
                "after_avg_views":       round(after["views"]),
                "delta_views":           round(delta_views),
                "delta_subscribers":     round(delta_subs, 1),
                "before_n":              before["n"],
                "after_n":               after["n"],
            }
            logger.info(
                f"[feedback] 施策評価 [{imp['date'][:10]}]: {verdict} "
                f"(視聴維持率 {before['avg_view_percentage']:.1f}% → {after['avg_view_percentage']:.1f}%)"
            )
        else:
            imp["result"] = {"verdict": "データ不足 (評価不可)", "before_n": len(before_uploads), "after_n": len(after_uploads)}

        evaluated.append(imp)
    return evaluated


def _format_decision_history(improvements: list) -> str:
    """意思決定履歴を AI に渡す文字列に整形する。"""
    if not improvements:
        return "なし (初回分析)"

    lines = []
    for imp in improvements[-5:]:  # 直近5件
        result = imp.get("result", {})
        verdict = result.get("verdict", "未評価")

        # 結果サマリー
        if result.get("delta_avg_view_%") is not None:
            result_text = (
                f"結果: {verdict} | "
                f"視聴維持率 {result.get('before_avg_view_%','?')}% → {result.get('after_avg_view_%','?')}% "
                f"({result.get('delta_avg_view_%',0):+.1f}%) | "
                f"再生数変化 {result.get('delta_views',0):+.0f}"
            )
        else:
            result_text = f"結果: {verdict}"

        # 決定内容
        decisions_text = "\n".join(
            f"    ・{d.get('problem','')} → {d.get('action','')}"
            for d in imp.get("decisions", [])
        )

        lines.append(
            f"[{imp['date'][:10]}] {imp.get('analysis','')}\n"
            f"{decisions_text}\n"
            f"  {result_text}"
        )

    return "\n\n".join(lines)


# ===== 公開API =====

def log_upload(
    video_id: str,
    title: str,
    persona_score: float,
    pipeline: str = "long",
    segments: Optional[List[str]] = None,
):
    """
    アップロード成功後に呼ぶ。動画メタデータを experiment_log.json に記録。
    """
    data = _load_log()
    data["uploads"].append({
        "date":              datetime.now().isoformat(),
        "video_id":          video_id,
        "title":             title,
        "persona_score":     persona_score,
        "pipeline":          pipeline,
        "segments":          segments or [],
        "analytics_fetched": False,
        "analytics":         None,
    })
    _save_log(data)
    logger.info(f"[feedback] アップロード記録: {title[:50]} (score={persona_score:.1f})")


def run_feedback(
    api_key: str,
    provider: str = "anthropic",
    client_secrets_file: str = "client_secrets.json",
    openai_api_key: str = "",
    min_videos: int = 5,
):
    """
    フィードバックループを実行。

    1. 48時間以上経過した動画の Analytics を取得
    2. 過去の施策の効果を前後比較で評価 → experiment_log.json に記録
    3. データが min_videos 件以上あれば AI で分析 (過去結果も参照)
    4. AI が設定値を決定 → script_config.json に反映
    """
    data    = _load_log()
    uploads = data.get("uploads", [])
    now     = datetime.now()
    cutoff  = now - timedelta(hours=48)

    # ── Step 1: Analytics 取得 ──
    pending = [
        u for u in uploads
        if not u.get("analytics_fetched")
        and u.get("video_id")
        and datetime.fromisoformat(u["date"]) < cutoff
    ]

    if pending:
        logger.info(f"[feedback] アナリティクス取得: {len(pending)}件")
        try:
            from fetchers.analytics_fetcher import fetch_video_analytics
            analytics = fetch_video_analytics(
                [u["video_id"] for u in pending], client_secrets_file
            )
            for upload in uploads:
                vid = upload.get("video_id")
                if vid and vid in analytics:
                    upload["analytics"]         = analytics[vid]
                    upload["analytics_fetched"] = True
            _save_log(data)
        except Exception as e:
            logger.error(f"[feedback] Analytics取得失敗: {e}")
            return
    else:
        logger.info("[feedback] アナリティクス取得対象なし")

    # ── Step 2: 過去の施策を評価 ──
    improvements = data.get("improvements", [])
    if improvements:
        evaluated = _evaluate_improvements(uploads, improvements)
        data["improvements"] = evaluated
        _save_log(data)

    # ── Step 3: 分析可能データを確認 ──
    analysable = [
        u for u in uploads
        if u.get("analytics") and u.get("persona_score") is not None
    ]

    if len(analysable) < min_videos:
        logger.info(
            f"[feedback] 分析可能データ {len(analysable)}/{min_videos} 件未満 → スキップ"
        )
        return

    # 直近30件
    recent = sorted(analysable, key=lambda x: x["date"], reverse=True)[:30]
    logger.info(f"[feedback] AI分析開始: {len(recent)}件")

    # ── Step 4: プロンプト組み立て ──
    perf_lines = []
    for u in recent:
        a = u["analytics"] or {}
        perf_lines.append(
            f"・「{u['title'][:55]}\"\n"
            f"  persona_score={u.get('persona_score','?')}/10 | "
            f"views={a.get('views',0)} | "
            f"avg_view_%={a.get('avg_view_percentage',0):.1f}% | "
            f"sub_gained={a.get('subscribers_gained',0)}"
        )

    current_cfg = get_script_config()
    current_config_text = json.dumps(
        {k: v for k, v in current_cfg.items() if k != "updated_at"},
        ensure_ascii=False, indent=2
    )

    decision_history = _format_decision_history(data.get("improvements", []))

    # 現在のプロンプトルール (書き換え可能部分)
    prompt_cfg = get_prompt_config()
    current_system_rules = prompt_cfg.get("system_rules") or DEFAULT_SYSTEM_RULES

    prompt = _ANALYSIS_PROMPT.format(
        n=len(recent),
        performance_data="\n".join(perf_lines),
        current_config=current_config_text,
        decision_history=decision_history,
        current_system_rules=current_system_rules,
    )

    # ── Step 5: AI に意思決定させる ──
    try:
        if provider == "openai":
            from openai import OpenAI
            client = OpenAI(api_key=openai_api_key or api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                max_tokens=2048,
                response_format={"type": "json_object"},
                messages=[{"role": "user", "content": prompt}],
            )
            raw = resp.choices[0].message.content or ""
        else:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=2048,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = msg.content[0].text if msg.content else ""

        m      = re.search(r'\{.*\}', raw, re.DOTALL)
        result = json.loads(m.group() if m else raw)

    except Exception as e:
        logger.error(f"[feedback] AI分析失敗: {e}")
        return

    logger.info(f"[feedback] 診断: {result.get('analysis', '')}")
    for d in result.get("decisions", []):
        logger.info(
            f"[feedback] 決定: {d.get('problem','')} → {d.get('action','')} "
            f"(理由: {d.get('reason','')})"
        )

    # ── Step 6: 設定値を適用 ──
    new_cfg = {**DEFAULT_CONFIG, **result.get("config", {})}
    _save_script_config(new_cfg)

    changed = [
        f"{k}: {current_cfg.get(k)} → {new_cfg.get(k)}"
        for k in DEFAULT_CONFIG
        if current_cfg.get(k) != new_cfg.get(k)
    ]
    logger.info(f"[feedback] 設定変更: {', '.join(changed)}" if changed else "[feedback] 設定変更なし")

    # ── Step 6b: プロンプトルールを更新 ──
    prompt_updates = result.get("prompt_updates", {})
    new_system_rules = prompt_updates.get("system_rules")  # None = 変更なし
    new_template_extra = prompt_updates.get("template_extra", "")

    current_prompt_cfg = get_prompt_config()
    prompt_changed = False

    if new_system_rules and new_system_rules != current_system_rules:
        current_prompt_cfg["system_rules"] = new_system_rules
        prompt_changed = True
        logger.info("[feedback] system_rules を更新しました")

    if new_template_extra != current_prompt_cfg.get("template_extra", ""):
        current_prompt_cfg["template_extra"] = new_template_extra
        prompt_changed = True
        logger.info(f"[feedback] template_extra を更新しました: {new_template_extra[:80]}")

    if prompt_changed:
        _save_prompt_config(current_prompt_cfg)
    else:
        logger.info("[feedback] プロンプトルール変更なし")

    # ── Step 7: 意思決定を記録 (result は次回評価時に付与) ──
    data["improvements"].append({
        "date":            now.isoformat(),
        "videos_analyzed": len(recent),
        "analysis":        result.get("analysis", ""),
        "decisions":       result.get("decisions", []),
        "previous_config": current_cfg,
        "new_config":      new_cfg,
        "result":          None,  # 次回 run_feedback 時に _evaluate_improvements が埋める
    })
    _save_log(data)
    logger.info("[feedback] 意思決定を記録しました (効果は次回評価)")
