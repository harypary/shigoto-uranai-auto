"""数秘術（ライフパスナンバー）の区分データと計算。

2026-12-22 に12星座の仕事運から数秘術へ切り替えた。記事は12区分（1〜9・11・22・33）ごとに出す。
各区分の辞書は、これまでの星座データと同じキー（name / en / symbol / period / element /
ruling_planet / keywords）を持たせ、投稿処理をそのまま使えるようにしている。
- name: タイトルに入る表記。「ナンバー1」は「ナンバー11」の一部でもあるため、
  タイトルとの照合は必ず in_title() を使う（後ろに数字が続く一致を除外する）。
- period: 読者が自分の数字を確かめるための一言（プロンプトに渡す）。
- element: その数字の性質を表す一語（プロンプトに渡す）。
"""

import re
from datetime import date

MASTER_NUMBERS = {11, 22, 33}

_RAW = [
    (1, "リーダー", "開拓・独立・意志の強さ", "太陽", ["始まり", "独立心", "決断力"]),
    (2, "調和の人", "協調・感受性・支える力", "月", ["共感", "パートナーシップ", "繊細さ"]),
    (3, "表現者", "創造・楽しさ・言葉の力", "木星", ["表現力", "楽観", "人を明るくする"]),
    (4, "建設者", "安定・努力・積み上げる力", "天王星", ["誠実", "継続", "土台づくり"]),
    (5, "自由人", "変化・冒険・好奇心", "水星", ["自由", "行動力", "変化に強い"]),
    (6, "愛の守り手", "責任・愛情・美しさ", "金星", ["奉仕", "家族", "美意識"]),
    (7, "探究者", "分析・内省・真理の追求", "海王星", ["洞察", "孤高", "専門性"]),
    (8, "達成者", "成功・豊かさ・統率力", "土星", ["実現力", "お金の器", "権威"]),
    (9, "博愛の人", "完成・受容・人を癒す力", "火星", ["包容力", "理想", "手放す力"]),
    (11, "直感の人", "インスピレーション・使命感（マスターナンバー）", "月と海王星", ["直感", "霊感", "人を導く光"]),
    (22, "大きな建築家", "大きな夢を形にする力（マスターナンバー）", "天王星と土星", ["構想力", "社会への影響", "現実化"]),
    (33, "無償の愛の人", "人を癒し包み込む力（マスターナンバー）", "金星と海王星", ["慈愛", "癒し", "自己犠牲"]),
]

NUMBERS = [
    {
        "number": n,
        "name": f"ナンバー{n}",
        "en": f"lp{n}",
        "symbol": str(n),
        "title": title,
        "period": f"ライフパスナンバー{n}（生年月日の数字を足して{n}になる人）",
        "element": essence,
        "ruling_planet": planet,
        "keywords": keywords,
        "tag": f"ライフパスナンバー{n}",
    }
    for n, title, essence, planet, keywords in _RAW
]


def in_title(seg: dict, title: str) -> bool:
    """タイトルにこの区分の表記が入っているか（「ナンバー1」が「ナンバー11」に一致しないようにする）"""
    return re.search(re.escape(seg["name"]) + r"(?![0-9０-９])", title or "") is not None


def _digit_sum(n: int) -> int:
    return sum(int(d) for d in str(n))


def reduce_number(n: int, keep_master: bool = True) -> int:
    """数字を1桁まで足し合わせる。keep_master=True なら 11・22・33 で止める"""
    while n > 9 and not (keep_master and n in MASTER_NUMBERS):
        n = _digit_sum(n)
    return n


def universal_year(d: date) -> int:
    """その年の数（例: 2027 → 2+0+2+7 = 11）"""
    return reduce_number(_digit_sum(d.year))


def universal_month(d: date) -> int:
    return reduce_number(_digit_sum(d.year) + _digit_sum(d.month))


def universal_day(d: date) -> int:
    """その日の数（年・月・日の数字をすべて足したもの）"""
    return reduce_number(_digit_sum(d.year) + _digit_sum(d.month) + _digit_sum(d.day))


def number_context(d: date) -> str:
    """プロンプトに渡す、その時点の数の流れ"""
    return (f"今年（{d.year}年）の数: {universal_year(d)} / 今月の数: {universal_month(d)} / "
            f"今日の数: {universal_day(d)}")
