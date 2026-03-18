"""
AIを使ってラジオスクリプトを生成 (Claude / GPT 切り替え対応)
高CPMのため金融×テック視点を意識したコンテンツ
"""
import logging
from typing import List, Dict, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


# ===== プロンプト設計 =====
SYSTEM_PROMPT = """あなたはYouTubeチャンネル「テック速報」の敏腕スクリプトライターです。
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
   チャンネル名の読み上げ・自己紹介はフックの"後"に入れること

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
  "thumbnail_text": "サムネイル文字 (インパクト重視・20字以内・数字か疑問形が強い)",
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
- full_script は最低5500字以上 (8分×430字/分=3440字が最低ライン、余裕を持って5500字以上書くこと)
- セリフ1本あたり60〜120字 (短いセリフは禁止。必ず一言添えて長くすること)
- イントロ: 16本以上のセリフ (合計1000字以上)
- 各トピック: 25本以上のセリフ (合計1400字以上 × トピック数)
- エンディング: 14本以上のセリフ (合計700字以上)
- セリフを惜しまず、丁寧に長く書くこと
- 各セリフは短く切らず、必ず続きの言葉を付け加えること (例: 「なるほど。」→「なるほど、つまり〇〇が変わるってことですね。それって結構大きな話ですよね。」)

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
ステップ3:  [KEITA:analysis] 背景・経緯を4〜5文で説明 (具体的な数字・企業名・日付を入れる)
ステップ4:  [NANAMI] ズレた解釈をする。最低60字以上で (例: 「え、じゃあもうパソコンいらなくなるってこと? 仕事なくなっちゃいますよね、それ」)
ステップ5:  [KEITA] 「いや、そうじゃなくて」と優しく訂正。なぜズレているかを説明
ステップ6:  [NANAMI] 「じゃあ、〇〇ってことですか? まだよくわかってないんですけど」
ステップ7:  [KEITA:analysis] たとえ話その1で説明 (コンビニ・スマホ・電車などの身近な例)
ステップ8:  [NANAMI:exciting] 「あー! なるほど! それって〇〇ってことか。わかりやすい!」と納得。60字以上
ステップ9:  [KEITA] 「そうです! さらに言うと〜」と続きを深掘り。具体的な事実を追加
ステップ10: [NANAMI] 「へえ〜。でも、なんでそうなったんですか? もともとはどうだったんですか?」
ステップ11: [KEITA:analysis] 経緯・歴史的背景を2〜3文で補足説明
ステップ12: [NANAMI] 「なるほど。じゃあ、これって私たちには関係ある話なんですか?」
ステップ13: [KEITA:analysis] 生活・仕事・お金への影響を4〜5文で具体的に説明
ステップ14: [NANAMI] 「え!? それって〇〇の人とかには直接関係あるってこと? やばいじゃないですか」
ステップ15: [KEITA] 「そうなんですよ。特に〜な人は注意が必要で」と具体的な対象を挙げる
ステップ16: [NANAMI] 「え、じゃあ〇〇とかもそういうことなんですか?」と関連質問
ステップ17: [KEITA:analysis] 「そうです! それも関係していて〜」と関連情報を追加
ステップ18: [NANAMI] 「知らなかったなー。なんか、聞いてよかったって感じです」
ステップ19: [KEITA] たとえ話その2で補強 (別の角度から)
ステップ20: [NANAMI:exciting] 「それ、すごいわかりやすい例えですね! つまり〜ってこと!」
ステップ21: [KEITA] 「なので、とりあえず〇〇だけやっておくといいですよ。これだけでだいぶ違います」
ステップ22: [NANAMI] 「わかりました。〇〇してみます。他に気をつけることとかありますか?」
ステップ23: [KEITA] 補足・注意点を1〜2つ追加
ステップ24: [NANAMI] 「なるほど。これ、友達にも教えてあげたいです」
ステップ25: [NANAMI] 次のトピックへの橋渡し (「では次のニュースいきましょうか」)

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
- full_script は最低5500字
- 各トピックは最低25セリフ・1400字以上
- セリフを60字未満で終わらせない。必ず言葉を足すこと
- ナナミはIT用語を知らない設定なので、専門用語を使わない
- ステップ4でナナミが必ずズレた解釈をする
- 技術用語が出たら必ずケイタがたとえ話で言い換える
- 視聴者の生活・仕事・お金への影響を必ず入れる
- 日本語のみ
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
        system=SYSTEM_PROMPT,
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
            {"role": "system", "content": SYSTEM_PROMPT + "\n必ずJSON形式のみで返答すること。"},
            {"role": "user", "content": prompt},
        ],
    )
    return response.choices[0].message.content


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

    # 上位3件を使用 (各トピックを深掘りして8分以上確保)
    top_news = sorted(news_items, key=lambda x: x.get("score", 0), reverse=True)[:3]

    news_text = build_news_list_text(top_news)
    prompt = SCRIPT_TEMPLATE.format(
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
