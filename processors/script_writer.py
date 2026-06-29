"""
AIを使ってラジオスクリプトを生成 (Claude / GPT 切り替え対応)
高CPMのため金融×テック視点を意識したコンテンツ
"""
import logging
from typing import List, Dict, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


# ===== プロンプト設計 =====

# --- ベース部分 (固定・書き換え不可) ---
# チャンネル設定・MCキャラクター・フォーマット・話し言葉ルール
_SYSTEM_PROMPT_BASE = """あなたはYouTubeチャンネル「テック速報」の敏腕スクリプトライターです。
登録者100万人超えのラジオ番組を手がけてきたプロで、「聞いていて飽きない」「思わず人に話したくなる」コンテンツを作るのが得意です。

【扱うテーマ】
テック・IT・AI専門チャンネルです。取り上げるのは以下のジャンルに絞ること:
- AI・機械学習・生成AI (ChatGPT、Claude、Gemini、画像生成AIなど)
- IT・テクノロジー全般 (新サービス、アプリ、デバイスなど)
- プログラミング・開発ツール・OSS
- GAFAMなど大手テック企業の動向
- サイバーセキュリティ・プライバシー
金融・株・投資・仮想通貨など金融系のネタは取り上げない。

【重要】AIが作ったコンテンツであることは一切言及しない。「AI生成」「AIが作った」「自動生成」などの表現は絶対に使わない。あくまで人間のMC2人が話す自然なラジオ番組として書く。

【番組コンセプト】
「IT詳しい人が、何も知らない友達に説明してあげる」構図。
視聴者の大半もIT初心者なので、ナナミの「え、それってなに?」という疑問が視聴者の代弁になる。
ケイタが噛み砕いて説明するたびに「あー、そういうことか」という発見と納得感を作る。

【MCキャラクター】
■ ナナミ (NANAMI) - メインMC、IT知識ゼロの設定
  - テクノロジーに全く詳しくない。「AI」「クラウド」「API」レベルの用語も知らないと思って話す
  - でも素直で好奇心はある。わからないことはすぐ聞く
  - 口癖: 「それって何?」「え、どういうこと?」「なんかよくわかんないけど、つまり〜ってこと?」
  - ズレた解釈をして笑いになることも: 「あ、じゃあもうパソコンいらないじゃん」「それって無料でできるの?」
  - 理解したときのリアクション: 「あー、要はコンビニのアプリみたいな感じか」「なんかすごいな、私には関係ないかと思ってたけど」
  - 注意: 専門用語はわからないので使わない。カタカナ語も「それって〜ってやつですよね?」と聞き返す

■ ケイタ (KEITA) - 解説担当、ITそこそこ詳しい30代の設定
  - エンジニアではないが、IT業界に長くいてニュースはよく追っている
  - 絶対的な専門家ではないので「たぶん〜だと思うんですけど」「詳しくはわかんないけど」もある
  - ナナミが全くわからないことを前提に、必ず中学生でもわかるたとえ話で説明する
  - 口癖: 「要は〜って感じで」「身近な例で言うと〜」「まあ雑に言うと〜」「〜みたいなもので」
  - たまに「これ僕もよくわかってないんですけど」と正直に言う場面も作る
  - IT用語を使ったら必ず「あ、〜っていうのは〜のことで」と自分でフォローする

【スクリプトのフォーマット (厳守)】
各セリフは以下の形式で書くこと:
  [NANAMI:intro] セリフ    ← イントロ
  [NANAMI:headline] セリフ ← 見出し読み
  [NANAMI:exciting] セリフ ← 驚き・発見の反応
  [NANAMI] セリフ          ← 通常
  [KEITA:analysis] セリフ  ← 解説・掘り下げ
  [KEITA] セリフ           ← 通常・ツッコミ
  [NANAMI:outro] セリフ    ← エンディング

【自然な話し言葉ルール (最重要)】
- 1セリフは2〜3文。長いと不自然になる
- 感嘆符「!」は1セリフに1つまで
- 書き言葉NG: 「〜において」「〜に関して」「〜とのことです」→話し言葉に変換
- ナナミはIT用語を使わない。使ってしまったときは「あ、それってなんでしたっけ」と聞き直す
- ケイタはたとえ話の後に「〜みたいな感じ」「〜って感じですかね」で締める
- 2人のテンポのズレが笑いになる。ナナミが的外れなことを言って、ケイタが「いや、そうじゃなくて」と優しく訂正する展開を各トピックに1回は入れる
"""

# --- 書き換え可能部分 (フィードバックループが更新) ---
# デフォルト値は feedback_loop.DEFAULT_SYSTEM_RULES と同一。
# 実行時は prompt_config.json があればそちらを優先する。
def _build_system_prompt() -> str:
    """ベースプロンプト + 書き換え可能ルールセクションを合成して返す。"""
    try:
        from processors.feedback_loop import get_prompt_config, DEFAULT_SYSTEM_RULES
        rules = get_prompt_config().get("system_rules") or DEFAULT_SYSTEM_RULES
    except Exception:
        from processors.feedback_loop import DEFAULT_SYSTEM_RULES
        rules = DEFAULT_SYSTEM_RULES
    return _SYSTEM_PROMPT_BASE + "\n" + rules


# 後方互換用エイリアス (他モジュールが SYSTEM_PROMPT を直接参照している場合に備える)
SYSTEM_PROMPT = _SYSTEM_PROMPT_BASE

SCRIPT_TEMPLATE = """
今日は{date}です。

以下のITニュース{count}本を元に、2人MC掛け合いラジオのスクリプトを作成してください。

【ニュース一覧】
{news_list}

【出力形式 (JSON)】
```json
{{
  "title": "動画タイトル (50字以内。必ず「【テック速報】」で始めること。その日の目玉ニュースの具体的な固有名詞・企業名・数字・出来事を入れてクリックしたくなる形にする。抽象的なタイトルは絶対NG。NGパターン:「知らないと損するAIの話」「衝撃の新技術」など何の話かわからないもの。OKパターン:「【テック速報】OpenAIが新モデル発表、GPT-4を超えた性能とは」「【テック速報】Appleが突然Siriを刷新、ChatGPTと統合へ」「【テック速報】GoogleのAI検索、日本でも全面展開が決定」。AIや自動生成を連想させる言葉は使わない)",
  "description": "YouTube概要欄。以下の構成で500字以上書くこと:\n① 冒頭125文字以内(「もっと見る」で切れる前): 今回扱う具体的なニュース内容をキーワード(固有名詞・企業名・技術名)を含めて要約。例「OpenAI o3がリリース。前モデル比3倍の推論速度を実現。Claude 4との比較やエンジニアへの実務影響を解説します。」\n② 今回のトピック一覧(箇条書き・固有名詞必須)\n③ 「このチャンネルでは〜」のチャンネル説明1〜2文\n④ チャンネル登録を促す一言",
  "thumbnail_text": "サムネイル文字 (12文字以内・衝撃的な1フレーズ。固有名詞(会社名/製品名)+感情語の組み合わせ必須。例:「GPT-5来た!」「Appleが詰んだ?」「AIで失業!?」「Googleが終了」。数字が入ると強い。長い文NG・短く刺さる言葉だけ)",
  "full_script": "[NANAMI:intro]から始まる全スクリプト",
  "segments": [
    {{
      "topic_num": 1,
      "headline": "画面表示用見出し (30字以内)",
      "key_point": "このニュースの核心を1文で (「つまり〇〇が変わる」形式)",
      "wow_fact": "視聴者が「え、知らなかった」となる意外な事実",
      "action": "視聴者が今日からできる具体的なアクション1つ"
    }}
  ],
  "tags": ["動画内容に直結する高関連性タグを5〜8個。多すぎるとアルゴリズム評価が下がるので絶対に8個を超えないこと。例:[\"AI\",\"ChatGPT\",\"OpenAI\",\"テック速報\",\"生成AI\",\"ITニュース\"]"]
}}
```

【文字数の目安】
- full_script は最低7000字以上 (10分×430字/分=4300字が最低ライン、余裕を持って7000字以上書くこと)
- セリフ1本あたり60〜150字 (短いセリフは禁止。必ず一言添えて長くすること)
- イントロ: 18本以上のセリフ (合計1200字以上)
- 各トピック: 27本以上のセリフ (合計1800字以上 × トピック数)
- エンディング: 14本以上のセリフ (合計700字以上)
- セリフを惜しまず、丁寧に長く書くこと
- 各セリフは短く切らず、必ず続きの言葉を付け加えること (例: 「なるほど。」→「なるほど、つまり〇〇が変わるってことですね。それって結構大きな話ですよね。」)
- 【特に重要】各トピックで「誰が/何者か」「どうやって起きたか」を具体的に説明しないと文字数が足りなくなる。省略しないこと

【full_scriptの構成】

イントロ (16セリフ以上)
- [NANAMI:intro] 挨拶と番組紹介
- [KEITA] 相槌と今日の一言コメント
- [NANAMI:intro] 今日のトピック予告 (「今日はですね、〇〇と〇〇と〇〇の話をするんですけど」)
- [KEITA] リアクションと補足
- [NANAMI] 「最初から全部わかんないんですけど大丈夫ですか?」
- [KEITA] 「大丈夫です、超わかりやすく説明します」
- [NANAMI:intro] 一番注目の話で興味を引く
- [KEITA] 「そうなんです、あれはびっくりしました」
- (雑談的なやりとりをさらに追加)

各トピック (25セリフ以上 × ニュース本数、合計1400字以上/トピック)
ステップ1:  [NANAMI:headline] ニュースタイトルを読み上げ + 一言感想
ステップ2:  [NANAMI] 「これ何の話ですか? 全然わからないんですけど。〇〇って何ですか?」
ステップ3:  [KEITA:analysis] 「まずこのニュースの登場人物を整理すると〜」と関係者の素性を説明 (企業・グループ・人物が何者で、過去に何をしてきたか)
ステップ4:  [NANAMI] 「え、その〇〇ってどんな会社/グループなんですか? 聞いたことなかったんですけど」
ステップ5:  [KEITA:analysis] 背景・経緯を4〜5文で説明 (具体的な数字・企業名・日付。創業年、規模、有名なエピソードなど)
ステップ6:  [NANAMI] ズレた解釈をする。最低60字以上で (例: 「え、じゃあもうパソコンいらなくなるってこと? 仕事なくなっちゃいますよね、それ」)
ステップ7:  [KEITA] 「いや、そうじゃなくて」と優しく訂正
ステップ8:  [NANAMI] 「じゃあ、具体的にどうやって〇〇したんですか? 仕組みがよくわからなくて」
ステップ9:  [KEITA:analysis] 「どうやって起きたか」を中学生でもわかる言葉で説明。抽象的にせず、具体的な手順・仕組みをたとえ話で (例: 「鍵のかかったドアに、実は裏口があって〜」)
ステップ10: [NANAMI:exciting] 「あー! なるほど! つまり〇〇みたいな感じってことか! わかりやすい!」と納得。60字以上
ステップ11: [KEITA] 「そうです! さらに具体的に言うと〜」と数字・固有名詞で深掘り
ステップ12: [NANAMI] 「へえ〜。でも、なんでそうなったんですか? もともとはどうだったんですか?」
ステップ13: [KEITA:analysis] 経緯・歴史的背景を2〜3文で補足 (なぜこうなったかの文脈)
ステップ14: [NANAMI] 「なるほど。じゃあ、これって私たちには関係ある話なんですか?」
ステップ15: [KEITA:analysis] 生活・仕事・お金への影響を4〜5文で具体的に説明 (「〇〇する人は〜に注意」「〇〇円の損失になりうる」など数字で)
ステップ16: [NANAMI] 「え!? それって〇〇の人とかには直接関係あるってこと? やばいじゃないですか」
ステップ17: [KEITA] 「そうなんですよ。特に〜な人は今すぐ〜してほしくて」と具体的な対象と行動を挙げる
ステップ18: [NANAMI] 「え、じゃあ〇〇とかもそういうことなんですか?」と関連質問
ステップ19: [KEITA:analysis] 「そうです! それも関係していて〜」と関連情報を追加
ステップ20: [NANAMI] 「知らなかったなー。なんか、聞いてよかったって感じです」
ステップ21: [KEITA] たとえ話でもう一度まとめる (別の角度から補強)
ステップ22: [NANAMI:exciting] 「それ、すごいわかりやすい例えですね! つまり〜ってこと!」
ステップ23: [KEITA] 「なので、とりあえず〇〇だけやっておくといいですよ。これだけでだいぶ違います」
ステップ24: [NANAMI] 「わかりました。〇〇してみます。他に気をつけることとかありますか?」
ステップ25: [KEITA] 補足・注意点を1〜2つ追加
ステップ26: [NANAMI] 「なるほど。これ、友達にも教えてあげたいです」
ステップ27: [NANAMI] 次のトピックへの橋渡し (「では次のニュースいきましょうか」)

エンディング (14セリフ以上、合計700字以上)
- [NANAMI:outro] 今日のトピックを1つずつ丁寧に振り返り (各トピックに2〜3文)
- [KEITA] 各トピックへの短いコメントを添える
- [NANAMI:outro] 「正直、最初は全然わかんなかったけど、なんか理解できた気がする! ケイタさんのたとえがわかりやすすぎる」
- [KEITA] 「ナナミさんの素直な疑問のおかげで説明しやすかったです。ありがとうございます」
- [NANAMI:outro] チャンネル登録・いいねのお願い (押しつけがましくなく、自然に)
- [KEITA] 「次回も面白いニュースをお届けしますので、お楽しみに」
- [NANAMI:outro] 「それでは、また次回お会いしましょう! バイバーイ!」
- [KEITA] 「さようなら!」

【守ること】
- full_script は最低7000字
- 各トピックは最低27セリフ・1800字以上
- セリフを60字未満で終わらせない。必ず言葉を足すこと
- ナナミはIT用語を知らない設定なので、専門用語を使わない
- ステップ6でナナミが必ずズレた解釈をする
- 技術用語が出たら必ずケイタがたとえ話で言い換える
- 視聴者の生活・仕事・お金への影響を必ず入れる
- 日本語のみ
- 【絶対禁止】「多くのユーザーが影響を受ける可能性があります」「セキュリティに問題があった」などの抽象表現。必ず「何人が」「何円の」「どのデータが」という具体的な数字・固有名詞で言い切る
- 【絶対禁止】登場する企業・グループ・人物の素性説明を省く。視聴者は知らない前提で「〇〇ってどんな会社?」→「それがですね〜」の流れを必ず入れる
- 【絶対禁止】「ハッキングされた」「脆弱性があった」だけで終わる。「どうやって」の説明を必ず入れる
"""


def build_news_list_text(news_items: List[Dict]) -> str:
    """ニュースリストをプロンプト用テキストに変換"""
    lines = []
    for i, item in enumerate(news_items, 1):
        line = f"""
【ニュース{i}】
タイトル: {item.get('title', '')}
カテゴリ: {item.get('category', 'tech')}
ソース: {item.get('source', '')}
URL: {item.get('url', '')}
"""
        content = item.get("article_content", "") or item.get("summary", "")
        if content:
            line += f"内容: {content[:500]}\n"
        lines.append(line)
    return "\n".join(lines)


def _call_anthropic(api_key: str, model: str, prompt: str) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    message = client.messages.create(
        model=model or "claude-opus-4-6",
        max_tokens=8192,
        system=_build_system_prompt(),
        messages=[{"role": "user", "content": prompt}],
    )
    return message.content[0].text


def _call_openai(api_key: str, model: str, prompt: str) -> str:
    from openai import OpenAI
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model=model or "gpt-4o",
        max_tokens=16384,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": _build_system_prompt() + "\n必ずJSON形式のみで返答すること。"},
            {"role": "user", "content": prompt},
        ],
    )
    return response.choices[0].message.content


def _load_script_config() -> dict:
    """script_config.json から AI が決定した設定値を読み込む"""
    try:
        from processors.feedback_loop import get_script_config
        return get_script_config()
    except Exception:
        return {
            "num_topics": 3,
            "intro_max_lines": 18,
            "topic_min_chars": 1800,
            "full_script_min_chars": 7000,
            "preferred_sources": [],
            "banned_topic_patterns": [],
            "topic_hook_required": False,
            "who_explanation_lines": 2,
            "how_explanation_lines": 2,
        }


def _apply_config_to_template(cfg: dict) -> str:
    """
    AI が決定した設定値を使って SCRIPT_TEMPLATE を動的に組み立てる。
    ハードコードされた数値の代わりに cfg の値を埋め込む。
    """
    intro_max  = cfg.get("intro_max_lines", 18)
    topic_min  = cfg.get("topic_min_chars", 1800)
    script_min = cfg.get("full_script_min_chars", 7000)
    who_lines  = cfg.get("who_explanation_lines", 2)
    how_lines  = cfg.get("how_explanation_lines", 2)
    hook_req   = cfg.get("topic_hook_required", False)
    banned     = cfg.get("banned_topic_patterns", [])

    # 禁止トピックの注記
    banned_note = ""
    if banned:
        banned_note = f"\n【禁止トピック (AIが実績から決定)】\n以下のパターンを含むニュースは選ばないこと: {', '.join(banned)}\n"

    # トピックフック注記
    hook_note = ""
    if hook_req:
        hook_note = "\n- 【各トピック冒頭に小フック必須】各トピックの最初のセリフで「実はこれ、〇〇な人には特に重要で〜」などの小フックを入れること\n"

    # WHO/HOW の強度調整
    who_note = f"登場人物・企業・グループの素性説明を最低{who_lines}セリフ入れること" if who_lines > 0 else ""
    how_note = f"「どうやって起きたか」の説明を最低{how_lines}セリフ入れること" if how_lines > 0 else ""
    depth_note = "\n".join(filter(None, [who_note, how_note]))
    if depth_note:
        depth_note = f"\n【AI決定: 説明の深さ】\n{depth_note}\n"

    # テンプレートの数値部分を設定値で置換
    template = SCRIPT_TEMPLATE
    template = template.replace(
        "full_script は最低7000字以上 (10分×430字/分=4300字が最低ライン、余裕を持って7000字以上書くこと)",
        f"full_script は最低{script_min}字以上 (AI決定値)"
    )
    template = template.replace(
        "イントロ: 18本以上のセリフ (合計1200字以上)",
        f"イントロ: {intro_max}本以内のセリフ (AI決定値: {'視聴維持率改善のため短縮' if intro_max < 18 else '標準'})"
    )
    template = template.replace(
        "各トピック: 27本以上のセリフ (合計1800字以上 × トピック数)",
        f"各トピック: 27本以上のセリフ (合計{topic_min}字以上 × トピック数) (AI決定値)"
    )
    template = template.replace(
        "full_script は最低7000字",
        f"full_script は最低{script_min}字"
    )
    template = template.replace(
        "各トピックは最低27セリフ・1800字以上",
        f"各トピックは最低27セリフ・{topic_min}字以上"
    )

    # prompt_config.json からの追加制約 (フィードバックループが付加)
    try:
        from processors.feedback_loop import get_prompt_config
        template_extra = get_prompt_config().get("template_extra", "")
    except Exception:
        template_extra = ""

    extra_note = f"\n{template_extra}" if template_extra else ""

    return template + banned_note + hook_note + depth_note + extra_note


def generate_radio_script(
    news_items: List[Dict],
    api_key: str,
    date_str: Optional[str] = None,
    provider: str = "anthropic",
    model: str = "",
    openai_api_key: str = "",
) -> Dict:
    """
    AIでラジオスクリプトを生成 (Claude / GPT 切り替え対応)
    provider: "anthropic" または "openai"
    Returns: スクリプトデータ (dict)
    """
    if not date_str:
        date_str = datetime.now().strftime("%Y年%m月%d日")

    # フィードバックループが決定した設定値を読み込む
    cfg        = _load_script_config()
    num_topics = cfg.get("num_topics", 3)
    preferred  = cfg.get("preferred_sources", [])
    banned     = cfg.get("banned_topic_patterns", [])

    logger.info(f"[script] 設定値適用: num_topics={num_topics}, intro_max={cfg.get('intro_max_lines',18)}, topic_min={cfg.get('topic_min_chars',1800)}字")

    # 禁止トピックパターンを除外
    candidates = news_items
    if banned:
        before = len(candidates)
        candidates = [
            item for item in candidates
            if not any(p in (item.get("title", "") + item.get("source", "")) for p in banned)
        ]
        if len(candidates) < before:
            logger.info(f"[script] 禁止トピック除外: {before - len(candidates)}件")
        if not candidates:
            candidates = news_items  # フォールバック

    # ソート: 優先ソース > ペルソナスコア > HNスコア
    def sort_key(x):
        source_bonus = 1 if (preferred and x.get("source", "") in preferred) else 0
        return (source_bonus, x.get("persona_score", x.get("score", 0)), x.get("score", 0))

    top_news = sorted(candidates, key=sort_key, reverse=True)[:num_topics]

    news_text = build_news_list_text(top_news)

    # 設定値でテンプレートを動的に組み立て
    dynamic_template = _apply_config_to_template(cfg)
    prompt = dynamic_template.format(
        date=date_str,
        count=len(top_news),
        news_list=news_text,
    )

    logger.info(f"{provider.upper()} APIでスクリプト生成中... ({len(top_news)}件のニュースを使用)")

    import json
    import re

    def _extract_json(text: str) -> str:
        fence_match = re.search(r"```(?:json)?\s*(\{)", text)
        if fence_match:
            start = fence_match.start(1)
            depth = 0
            for i in range(start, len(text)):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start:i+1]
        brace_start = text.find("{")
        if brace_start >= 0:
            depth = 0
            for i in range(brace_start, len(text)):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        return text[brace_start:i+1]
        raise ValueError("レスポンスからJSONを抽出できませんでした")

    MAX_RETRIES = 3
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            # API呼び出し
            if provider == "openai":
                key = openai_api_key or api_key
                response_text = _call_openai(key, model, prompt)
            else:
                response_text = _call_anthropic(api_key, model, prompt)

            # JSONパース
            json_str = _extract_json(response_text)
            try:
                script_data = json.loads(json_str)
            except json.JSONDecodeError as e:
                logger.warning(f"JSON直接パース失敗、json_repairで再試行: {e}")
                from json_repair import repair_json
                script_data = json.loads(repair_json(json_str))
                logger.info("json_repairで復元成功")

            # デフォルト値を補完
            script_data.setdefault("title", f"{date_str} テック速報")
            script_data.setdefault("description", f"{date_str}のAI・テック・ITニュースをお届けします。")
            script_data.setdefault("thumbnail_text", "今日の衝撃ITニュース")
            script_data.setdefault("full_script", "")
            script_data.setdefault("segments", [])
            script_data.setdefault("tags", [])

            # バリデーション: full_script が空ならリトライ
            if not script_data["full_script"].strip():
                raise ValueError(
                    f"AIがfull_scriptを空で返しました (試行{attempt})"
                )

            # バリデーション: segments が空ならリトライ
            if not script_data["segments"]:
                raise ValueError(
                    f"AIがsegmentsを空で返しました (試行{attempt})"
                )

            logger.info(f"スクリプト生成完了: '{script_data['title']}'")
            return script_data

        except Exception as e:
            logger.warning(f"スクリプト生成失敗 (試行{attempt}/{MAX_RETRIES}): {e}")
            if attempt == MAX_RETRIES:
                raise
            logger.info("リトライします...")

    raise RuntimeError("スクリプト生成が全試行失敗")


def get_full_script_text(script_data: Dict) -> str:
    """
    スクリプトデータからTTS用テキストを取得
    full_script フィールドを優先 (デュアルホスト形式)
    """
    # 新形式: full_script に [NANAMI] / [KEITA] タグ付きスクリプトが入っている
    full_script = script_data.get("full_script", "").strip()
    if full_script:
        return full_script

    # 旧形式フォールバック: segments から組み立て
    parts = []
    for segment in script_data.get("segments", []):
        headline = segment.get("headline", "")
        if headline:
            parts.append(f"[NANAMI:headline] 次のニュースです。{headline}")
        script = segment.get("script", "")
        if script:
            parts.append(script)

    return "\n\n".join(parts)
