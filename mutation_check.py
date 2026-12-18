"""Проверка тестов "от обратного": ломаем price_diff.py в одном месте за раз
и смотрим, замечают ли это тесты. Запуск: python mutation_check.py"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, "price_diff.py")
TESTS = os.path.join(HERE, "test_price_diff.py")

# (что ломаем, фрагмент кода, чем заменяем); фрагменты могут быть кортежами - тогда ломаем сразу несколько мест
MUTANTS = [
    ("цена упаковки не делится на штук в упаковке", "(pack_price / per_pack).quantize", "pack_price.quantize"),
    ("остаток упаковок не умножается на штук в упаковке", '"stock": packs * per_pack}', '"stock": packs}'),
    ("округление до копеек не вверх, а к чётному", 'Decimal("0.01"), ROUND_HALF_UP', 'Decimal("0.01"), "ROUND_HALF_EVEN"'),
    ("любой дубль считается конфликтом", "if len(variants) > 1:", "if len(rows) > 1:"),
    ("конфликтующие дубли молча берутся по первой строке", "if len(variants) > 1:", "if False:"),
    ("артикул не приводится к верхнему регистру", ".upper().translate(LOOKALIKES)", ".translate(LOOKALIKES)"),
    ("кириллические двойники не заменяются", ".upper().translate(LOOKALIKES)", ".upper()"),
    ("пробелы в артикуле не убираются", 're.sub(r"[\\s" + INVISIBLE + "]+", "", raw.translate(DASHES))', "raw.translate(DASHES)"),
    ("разные тире не приводятся к дефису", "raw.translate(DASHES)", "raw"),
    ("нулевой остаток не помечается как недоступный", 'if n["stock"] == 0:', "if False:"),
    ("пустое поле считается нулём", 'raise RowError(f"пустое поле «{what}»")', "return Decimal(0)"),
    ("нулевая упаковка не проверяется", "if per_pack == 0:", "if False:"),
    ("нулевая цена упаковки не проверяется", "if pack_price == 0:", "if False:"),
    ("отрицательные числа принимаются", "if v < 0:", "if False:"),
    ("дробные штуки принимаются", "if v != v.to_integral_value():", "if False:"),
    ("снижение цены не замечается", 'if n["price"] != c["price"]:', 'if n["price"] > c["price"]:'),
    ("уменьшение остатка не замечается", 'if n["stock"] != c["stock"]:', 'if n["stock"] > c["stock"]:'),
    ("заголовок не пропускается при --skip-header", "(skip_header and i == 0)", "(False and i == 0)"),
    ("теряются номера исходных строк", "lines = [n for n, _, _ in rows]", "lines = [rows[0][0]]"),
    ("позиции из каталога без прайса не показываются", "if art not in new and art not in new_check:", "if False:"),
    ("конфликт внутри каталога не замечается", "for art, why in sorted(cat_check.items()):", "for art, why in []:"),
    ("позиция с проблемой в каталоге всё равно сравнивается", "        if art in cat_check:\n            status[art]", "        if False:\n            status[art]"),
    ("строка без артикула не отлавливается", "if not art:", "if False:"),
    ("BOM не снимается ни при чтении файла, ни в артикуле",
     ('default="utf-8-sig"', 'INVISIBLE = "\\u200b\\ufeff"'), ('default="utf-8"', 'INVISIBLE = "\\u200b"')),
    ("флаг «дубль» не ставится", '"dup": len(rows) > 1', '"dup": False'),
]


def run_tests(directory):
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", "-q"], cwd=directory,
                       capture_output=True, encoding="utf-8")
    return r.returncode == 0, (r.stderr.strip().splitlines() or [""])[-1]


def main():
    with open(SOURCE, encoding="utf-8") as f:
        source = f.read()
    with tempfile.TemporaryDirectory() as d:
        shutil.copy(TESTS, d)
        with open(os.path.join(d, "price_diff.py"), "w", encoding="utf-8") as f:
            f.write(source)
        ok, last = run_tests(d)
        print(f"исходный код: тесты {'проходят' if ok else 'НЕ проходят'} ({last})")
        if not ok:
            sys.exit(1)
        survived = 0
        for title, old, new in MUTANTS:
            pairs = list(zip(old, new)) if isinstance(old, tuple) else [(old, new)]
            broken = source
            for o, n in pairs:
                if broken.count(o) != 1:
                    sys.exit(f"фрагмент для «{title}» найден {broken.count(o)} раз, нужно ровно 1")
                broken = broken.replace(o, n)
            with open(os.path.join(d, "price_diff.py"), "w", encoding="utf-8") as f:
                f.write(broken)
            ok, last = run_tests(d)
            survived += ok
            print(f"{'ПРОПУЩЕНА' if ok else 'поймана'}: {title}")
        print(f"\nпоймано {len(MUTANTS) - survived} из {len(MUTANTS)}")
        sys.exit(1 if survived else 0)


if __name__ == "__main__":
    main()
