"""数秘術の記事を1本だけ試しに生成し、無料部分と有料部分の見出し・文字数をログに出す（投稿はしない）。

公開リポジトリのログは誰でも見られるため、有料部分は見出しと文字数だけを出す。
使い方: python scripts/preview_numerology.py [daily|concern] [ナンバー(1〜9,11,22,33)]
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from src.content.concern_themes import load_all_themes
from src.content.gemini_client import GeminiClient
from src.content.horoscope_generator import HoroscopeGenerator
from src.utils.numerology_data import NUMBERS


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "daily"
    num = int(sys.argv[2]) if len(sys.argv) > 2 else 11
    seg = next(s for s in NUMBERS if s["number"] == num)
    gen = HoroscopeGenerator(GeminiClient())
    if kind == "concern":
        teaser, paid = gen.generate_concern(seg, load_all_themes("general")[0])
    else:
        # 公開済みの過去の日付で試す（この試し書きが売り物の先出しにならないように）
        res = gen.generate_daily_batch([seg], date(2026, 12, 20))
        teaser, paid = res[seg["en"]]
    print("===== 無料部分 =====")
    print(teaser)
    print(f"===== 有料部分: {len(paid)}文字 / 見出し =====")
    for line in paid.splitlines():
        if line.startswith("#"):
            print(line)


if __name__ == "__main__":
    main()
