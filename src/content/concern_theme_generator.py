"""既存の悩みテーマが全て公開済みになったとき、Geminiで新しい悩みテーマを自動生成する。

これにより悩み特化カタログが尽きることなく、永遠に新テーマを積み増せる。
生成テーマは data/concern_themes_dynamic.json に永続化され、リポジトリにコミットされる。
"""

import json
import re

from src.content.gemini_client import GeminiClient
from src.utils.logger import get_logger

logger = get_logger("concern_theme_generator")

NEW_THEME_PRICE = 1980

_MONEY_CONSTRAINT = "- 必ずお金の領域（金運・収入・貯金・お金の不安・臨時収入・お金の使い方・豊かさ）のテーマにすること。投資の銘柄や商品を推奨する内容にはしないこと"
_GENERAL_CONSTRAINT = "- 人生の領域（使命・才能・性格・天職・転機・人間関係・相性・生き方・心の悩み）のテーマにすること。お金だけのテーマにはしない"

_PROMPT = """あなたは占い・スピリチュアル系の有料note記事を企画するプロの編集者です。
日本の検索ユーザーが「お金を払ってでも占ってほしい」と切実に悩む、新しい鑑定テーマを1つ考えてください。

【すでにある（重複NG）テーマ】
{existing}

【条件】
- 上のテーマと内容が被らない、新しい切り口の悩みであること
- 検索流入が見込め、悩みが深く課金されやすい領域であること
{extra_constraint}
- 数秘術でライフパスナンバー12種類（1〜9・11・22・33）それぞれに個別鑑定できるテーマであること

【出力】以下のJSONだけを出力してください。前後に説明文やコードブロック記号を付けないこと。
{{
  "key": "英小文字とアンダースコアのみの短いスラッグ（例: family_compatibility）",
  "title": "記事タイトル（〇〇占い｜で始まる魅力的な見出し。例: 家族との相性占い｜あの人とうまくやれる？）",
  "audience": "この記事を読む人の切実な状況を1文で",
  "keyword": "鑑定の中心となる短いキーワード（例: 上司との相性）",
  "core_question": "読者が最も知りたい問いを1文で",
  "bullets": "この鑑定で視えることを3つ、それぞれ『・』で始め『\\n』で区切った1つの文字列で",
  "hashtags": ["関連ハッシュタグを4個。最後は必ず 数秘術"]
}}
"""

_REQUIRED_KEYS = ("key", "title", "audience", "keyword", "core_question", "bullets", "hashtags")


def _extract_json(raw: str) -> dict:
    """Gemini出力からJSONオブジェクトを取り出す。コードフェンスや前置きを許容する。"""
    text = raw.strip()
    text = re.sub(r"^```(?:json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"JSONが見つかりません: {raw[:200]}")
    # Geminiが文字列内に生の改行を混ぜることがあるため strict=False で許容
    return json.loads(text[start : end + 1], strict=False)


def _slugify(key: str, fallback_index: int) -> str:
    key = re.sub(r"[^a-z0-9_]", "", (key or "").lower().replace(" ", "_"))
    return key or f"dyn_{fallback_index}"


def generate_new_theme(
    gemini: GeminiClient, existing_themes: list[dict], group: str = "general"
) -> dict:
    """既存テーマと被らない新しい悩みテーマを1つ生成して返す。

    group="money" のときはお金の領域、それ以外は人生・使命・人間関係などの領域に限定したテーマを生成する。
    """
    existing_titles = [t.get("title", "") for t in existing_themes]
    existing_keys = {t.get("key", "") for t in existing_themes}

    prompt = _PROMPT.format(
        existing="\n".join(f"- {t}" for t in existing_titles) or "（なし）",
        extra_constraint=_MONEY_CONSTRAINT if group == "money" else _GENERAL_CONSTRAINT,
    )
    # 思考型モデル（gemini-3.x系）は出力枠を思考に使うため、1024トークンではJSONが
    # 書き切れず途中で切れる。枠を広げ、それでも壊れていれば作り直す。
    data = None
    last_error: Exception | None = None
    for attempt in range(3):
        raw = gemini.generate(prompt, max_tokens=8192, temperature=0.95)
        try:
            candidate = _extract_json(raw)
            missing = [k for k in _REQUIRED_KEYS if k not in candidate]
            if missing:
                raise ValueError(f"必須キー不足 {missing}")
            data = candidate
            break
        except Exception as e:
            last_error = e
            logger.warning(
                f"新テーマJSONの解析に失敗 (試行{attempt + 1}/3): {str(e)[:150]} / 応答先頭={raw[:120]!r}"
            )
    if data is None:
        raise ValueError(f"新テーマを生成できませんでした: {last_error}")

    # キーの正規化＋重複回避
    base_key = _slugify(str(data["key"]), len(existing_themes))
    if not base_key.startswith("num_"):  # 星座時代のテーマと記録が混ざらないよう数秘術のテーマは num_ で始める
        base_key = f"num_{base_key}"
    key = base_key
    suffix = 2
    while key in existing_keys:
        key = f"{base_key}_{suffix}"
        suffix += 1
    data["key"] = key

    # hashtags が文字列で返ってきた場合に配列化
    if isinstance(data["hashtags"], str):
        data["hashtags"] = [h.strip() for h in re.split(r"[,、\s]+", data["hashtags"]) if h.strip()]
    # note の入力欄は「#」不要。「#星座占い」と「星座占い」が二重に入らないよう正規化する
    tags = []
    for h in data["hashtags"]:
        t = str(h).lstrip("#").strip()
        if t and t not in tags:
            tags.append(t)
    # 投稿時に先頭へ「ライフパスナンバーN」が付くため、ここでは4個まで
    if "数秘術" not in tags:
        tags = tags[:3] + ["数秘術"]
    data["hashtags"] = tags[:4]

    data["price"] = NEW_THEME_PRICE
    data["group"] = group

    logger.info(f"新テーマ生成[{group}]: {data['key']} / {data['title']} (¥{data['price']})")
    return data
