"""
悩み特化の高単価記事（常設販売）を投稿する。GitHub Actions の concern_note.yml から呼び出される。

1回の実行で1テーマ × 12星座を投稿する（転職・天職・適職・使命・昇進・人間関係・独立・副業／金運・収入・貯金）。
テーマは環境変数 CONCERN_THEME で指定。未指定なら週番号で自動ローテーションし、
毎週1テーマずつ常設カタログを積み上げる。
重複投稿防止: output/post_log.json（常設なので一度公開したら二度と再投稿しない）。
"""

import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

JST = timezone(timedelta(hours=9))

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from src.content import content_cache
from src.content.gemini_client import GeminiClient
from src.content.horoscope_generator import HoroscopeGenerator
from src.content.concern_themes import (
    get_theme,
    load_all_themes,
    save_dynamic_theme,
)
from src.content.concern_theme_generator import generate_new_theme
from src.publishers.note_publisher import NotePublisher
from src.publishers.post_logger import (
    PostLogger,
    fetch_published_signs,
    give_up_draft_if_stuck,
    infer_published,
    published_url_if_live,
)
# 2026-12-22 から数秘術（ライフパスナンバー12区分）。変数名は星座時代のまま使っている
from src.utils.numerology_data import NUMBERS as ZODIAC_SIGNS, in_title
from src.utils.logger import get_logger

logger = get_logger("run_concern")

POST_INTERVAL = 40
PERIOD = "permanent"  # 常設記事なので固定（再実行時は公開済みをスキップ）


def _has_remaining_signs(plog: PostLogger, theme: dict) -> bool:
    """未公開の星座が残っているか。post_log（Actionsキャッシュ）は消えることがあるため、
    note.com 本体の公開済み記事も確認し、両方で公開済みと分かる星座は除く。"""
    post_type = f"concern_{theme['key']}"
    remaining = [s for s in ZODIAC_SIGNS if not plog.is_published(post_type, PERIOD, s["en"])]
    if not remaining:
        return False
    on_note = _signs_on_note(theme["title"])
    return any(s["en"] not in on_note for s in remaining)


_ALL_TITLES: list[str] | None = None


def _signs_on_note(theme_title: str) -> set:
    """note.com の全公開記事（1回だけ全ページ取得して使い回す）から、このテーマで公開済みの星座を返す。
    悩み特化は常設記事で古い記事ほど奥のページにあるため、ページ数で打ち切らず最後まで見る。"""
    global _ALL_TITLES
    if _ALL_TITLES is None:
        import requests
        titles = []
        try:
            for page in range(1, 1000):
                d = requests.get(f"https://note.com/api/v2/creators/{os.environ.get('NOTE_USER_ID', '')}/contents",
                                 params={"kind": "note", "page": page}, headers={"User-Agent": "Mozilla/5.0"},
                                 timeout=15).json().get("data", {})
                titles += [n.get("name", "") for n in d.get("contents", [])]
                if d.get("isLastPage") or not d.get("contents"):
                    break
        except Exception as e:
            logger.warning(f"note.com の公開済み記事の取得に失敗: {e}（post_logのみで判定します）")
        _ALL_TITLES = titles
    return {s["en"] for t in _ALL_TITLES if theme_title in t for s in ZODIAC_SIGNS if in_title(s, t)}


def _select_theme(plog: PostLogger, gemini: GeminiClient, group: str) -> dict:
    """投稿するテーマを決める。

    1. CONCERN_THEME 指定があればそれを優先
    2. 未公開の星座が残る既存テーマを定義順に1つ選ぶ（自然に1テーマずつ消化）
    3. 全テーマ公開済みなら Gemini で新テーマを生成して永続化（永久ループ）

    group は "general"（仕事・キャリア）か "money"（お金特化）。枠ごとに別のテーマ群を消化する。
    """
    override = os.environ.get("CONCERN_THEME")
    if override:
        t = get_theme(override)
        if t:
            return t
        logger.warning(f"指定テーマ '{override}' が見つかりません。自動選択にフォールバック")

    all_themes = load_all_themes(group)
    for t in all_themes:
        if _has_remaining_signs(plog, t):
            return t

    logger.info(f"[{group}] 全テーマが公開済み。新テーマを自動生成します...")
    new_theme = generate_new_theme(gemini, all_themes, group=group)
    save_dynamic_theme(new_theme)
    return new_theme


def main(depth: int = 0):
    group = os.environ.get("CONCERN_GROUP", "general")
    gemini = GeminiClient()
    plog = PostLogger()
    theme = _select_theme(plog, gemini, group)
    post_type = f"concern_{theme['key']}"
    hashtags_base = theme["hashtags"]
    price = theme["price"]

    logger.info(f"=== 悩み特化投稿開始[{group}]: {theme['title']} (¥{price}) ===")

    generator = HoroscopeGenerator(gemini)
    note = NotePublisher()

    success_count = 0
    fail_count = 0
    limited = False  # 1日の投稿枠に達して途中で止めたか
    posted_now = 0   # この実行で新たに公開できた本数（次のテーマへ続けるかの判断に使う）

    # post_log は Actions キャッシュ依存で欠落しうる。note.com 本体を正として
    # 同じテーマの記事が既にある星座を除外する（常設記事なので全期間を深く見る）
    already_on_note = _signs_on_note(theme["title"])
    if already_on_note:
        logger.info(f"note.comで公開済みの星座: {len(already_on_note)}件")

    for i, sign in enumerate(ZODIAC_SIGNS):
        sign_en = sign["en"]
        hashtags = [sign["tag"]] + hashtags_base

        if plog.is_published(post_type, PERIOD, sign_en) or sign_en in already_on_note:
            logger.info(f"[{i+1}/12] {sign['name']} → 既に公開済みのためスキップ")
            success_count += 1
            continue

        from src.publishers.post_logger import other_quota_reached
        if other_quota_reached():
            limited = True
            break

        # 公開確認が404で遅れただけの記事を作り直すと同じ記事が増えるため、
        # 前回「未確認」で残した下書きは新規作成せず公開フローだけやり直す
        draft_url = plog.get_draft_url(post_type, PERIOD, sign_en)
        if draft_url:
            m = re.search(r"/notes/(n[a-f0-9]+)", draft_url)
            live = published_url_if_live(m.group(1)) if m else None
            if live:
                logger.info(f"[{i+1}/12] {sign['name']} → 実は公開済み: {live}")
                plog.record_published(post_type, PERIOD, sign_en, live)
                success_count += 1
                continue
            try:
                logger.info(f"[{i+1}/12] {sign['name']} 下書きから公開: {draft_url}")
                url = note.publish_existing_draft(draft_url, price=price, hashtags=hashtags)
                if infer_published(url):
                    plog.record_published(post_type, PERIOD, sign_en, url)
                    success_count += 1
                    posted_now += 1
                else:
                    logger.warning(f"[{i+1}/12] {sign['name']} 公開未確認: {url}")
                    give_up_draft_if_stuck(plog, post_type, PERIOD, sign_en, sign["name"])
                    fail_count += 1
            except Exception as e:
                logger.error(f"[{i+1}/12] {sign['name']} 下書き公開失敗: {e}")
                give_up_draft_if_stuck(plog, post_type, PERIOD, sign_en, sign["name"])
                fail_count += 1
            if i < len(ZODIAC_SIGNS) - 1:
                time.sleep(POST_INTERVAL)
            continue

        try:
            logger.info(f"[{i+1}/12] {sign['name']} 処理開始...")
            cached = content_cache.load(post_type, PERIOD, sign_en)
            if cached:
                teaser, paid = cached["teaser"], cached["paid"]
            else:
                teaser, paid = generator.generate_concern(sign, theme)
                content_cache.save(post_type, PERIOD, sign_en, teaser=teaser, paid=paid)
            title = f"【{sign['name']}】{theme['title']}"
            logger.info(f"  note投稿中: {title}")

            url = note.publish_article(
                title=title,
                teaser_content=teaser,
                paid_content=paid,
                price=price,
                cover_image_path=None,
                hashtags=hashtags,
            )

            if infer_published(url):
                plog.record_published(post_type, PERIOD, sign_en, url)
                logger.info(f"[{i+1}/12] {sign['name']} 公開完了: {url}")
                success_count += 1
                posted_now += 1
            else:
                # 下書きとして記録し、次回は作り直さずこの記事の公開をやり直す
                plog.record_draft(post_type, PERIOD, sign_en, url, title=title, price=price)
                logger.warning(f"[{i+1}/12] {sign['name']} 公開未確認（下書き保存）: {url}")
                fail_count += 1

        except Exception as e:
            logger.error(f"[{i+1}/12] {sign['name']} 失敗: {e}")
            fail_count += 1

        if i < len(ZODIAC_SIGNS) - 1:
            logger.info(f"  {POST_INTERVAL}秒待機中...")
            time.sleep(POST_INTERVAL)

    logger.info(f"=== 悩み特化投稿完了: 成功{success_count}件 / 失敗{fail_count}件 ===")

    # 1件でも未投稿があれば失敗扱いにし、ジョブ内リトライとバックアップcronで残りを埋める
    # （公開済みの星座は post_log で判定してスキップされる）
    if limited:
        logger.info("今日の投稿枠に達したため、残りの星座は翌日の補充枠で投稿します")
        return
    if fail_count > 0:
        logger.error(f"未投稿: {fail_count}件 → ワークフローが再試行します")
        sys.exit(1)

    # 前回の残りを出し終えて今日の投稿枠が余っていれば、次のテーマへ続ける。
    # （1回の実行が1テーマで終わると、残り3本だけ出して枠の大半が空く）。最大3テーマまで。
    if posted_now > 0 and depth < 2:
        logger.info("このテーマは全星座公開済み。今日の投稿枠が残っていれば次のテーマへ続けます")
        main(depth + 1)


if __name__ == "__main__":
    main()
