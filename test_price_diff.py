"""Тесты price_diff.py. Запуск: python -m unittest -v   (из папки со скриптом)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal

import price_diff as pd

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "price_diff.py")

# данные из задания один в один
CATALOG = "PBM-101;240;6\nPBM-205;220;2\nPBM-310;1050;4\nPBM-410;900;3\nPBM-520;1450;2\nPBM-700;600;8\n"
PRICE = (
    "pbm-101 ;Свеча;260;1;9\n"
    "PBM-205;Трос;2400;10;2\n"
    "PBM-310;Цепь;1100;1;5\n"
    "PBM-310;Цепь;1180;1;5\n"
    "PBM-410;Колодки;900;1;0\n"
    "PBM-520;Звезда;;1;3\n"
    "PBM-700;Фильтр;600;1;8\n"
    "PBM-810;Грипсы;1790;1;4\n"
    "PBM-820;Рычаг;300;0;3\n"
    "PBM-101;Свеча;260;1;9\n"
)


def write(path, text, encoding="utf-8"):
    with open(path, "w", encoding=encoding, newline="") as f:
        f.write(text)


def run(catalog_text, price_text, delimiter=";", write_enc="utf-8", read_enc="utf-8-sig", skip_header=False):
    """Те же шаги, что в main(): прочитать файлы -> разобрать дубли -> сравнить."""
    with tempfile.TemporaryDirectory() as d:
        cp, pp = os.path.join(d, "catalog.csv"), os.path.join(d, "price.csv")
        write(cp, catalog_text, write_enc)
        write(pp, price_text, write_enc)
        cat, cat_check = pd.resolve(pd.load(cp, pd.parse_catalog, delimiter, read_enc, skip_header))
        new, new_check = pd.resolve(pd.load(pp, pd.parse_price, delimiter, read_enc, skip_header))
    return pd.compare(cat, new, cat_check, new_check)


def arts(out, key):
    return [i["article"] for i in out[key]]


class Article(unittest.TestCase):
    def test_case_and_spaces(self):
        self.assertEqual(pd.norm_article(" pbm-101 "), "PBM-101")

    def test_dash_variants(self):
        for raw in ("pbm\u2010101", "pbm\u2011101", "pbm\u2012101", "pbm\u2013101", "PBM\u2014101", "PBM\u2212101"):
            self.assertEqual(pd.norm_article(raw), "PBM-101", raw)

    def test_missing_or_other_separator(self):
        for raw in ("PBM101", "PBM 101", "pbm_101", "PBM - 101"):
            self.assertEqual(pd.norm_article(raw), "PBM-101", raw)

    def test_cyrillic_lookalikes(self):
        # в аргументе кириллические Р, В, М (U+0420, U+0412, U+041C): на глаз не отличить от латинских P, B, M
        self.assertEqual(pd.norm_article("\u0420\u0412\u041c-101"), "PBM-101")

    def test_invisible_characters(self):
        self.assertEqual(pd.norm_article("\ufeffPBM\u200b-101"), "PBM-101")

    def test_unknown_shape_is_kept_not_guessed(self):
        self.assertEqual(pd.norm_article(" ab-1-x "), "AB-1-X")


class Numbers(unittest.TestCase):
    def test_accepted_formats(self):
        self.assertEqual(pd.num("1 100,50", "x"), Decimal("1100.50"))
        self.assertEqual(pd.num("1\u00a0100", "x"), Decimal("1100"))
        self.assertEqual(pd.num(" 7 ", "x", integer=True), 7)
        self.assertEqual(pd.num("3.0", "x", integer=True), 3)

    def test_bad_values_are_errors(self):
        bad = [("", False), ("  ", False), ("abc", False), ("-5", False), ("nan", False), ("inf", False),
               ("1e3", False), ("12 руб", False), ("2.5", True), ("2,5", True), ("-1", True)]
        for raw, integer in bad:
            with self.assertRaises(pd.RowError, msg=repr(raw)):
                pd.num(raw, "x", integer=integer)


class PackConversion(unittest.TestCase):
    def test_pack_to_pieces(self):
        r = pd.parse_price(["PBM-205", "Трос", "2400", "10", "2"])
        self.assertEqual((r["price"], r["stock"]), (Decimal("240.00"), 20))

    def test_pack_of_one_stays_the_same(self):
        r = pd.parse_price(["A-1", "x", "260", "1", "9"])
        self.assertEqual((r["price"], r["stock"]), (Decimal("260"), 9))

    def test_rounding_is_half_up_to_kopecks(self):
        self.assertEqual(pd.parse_price(["A-1", "x", "1", "8", "1"])["price"], Decimal("0.13"))      # 0,125 -> 0,13
        self.assertEqual(pd.parse_price(["A-1", "x", "1000", "3", "1"])["price"], Decimal("333.33"))


class TaskSample(unittest.TestCase):
    """Данные из задания; ожидаемый результат посчитан вручную до запуска скрипта."""

    @classmethod
    def setUpClass(cls):
        cls.out = run(CATALOG, PRICE)

    def test_groups(self):
        o = self.out
        self.assertEqual(arts(o, "new"), ["PBM-810"])
        self.assertEqual(arts(o, "price"), ["PBM-101", "PBM-205"])
        self.assertEqual(arts(o, "stock"), ["PBM-101", "PBM-205", "PBM-410"])
        self.assertEqual(arts(o, "same"), ["PBM-700"])
        self.assertEqual(arts(o, "unpublishable"), ["PBM-410"])
        self.assertEqual(arts(o, "check"), ["PBM-310", "PBM-520", "PBM-820"])
        self.assertEqual(o["absent"], [])

    def test_values(self):
        by = {i["article"]: i for i in self.out["price"] + self.out["stock"]}
        self.assertEqual((by["PBM-101"]["old_price"], by["PBM-101"]["price"]), ("240", "260.00"))
        self.assertEqual((by["PBM-101"]["old_stock"], by["PBM-101"]["stock"]), (6, 9))      # 9, а не 18: дубль один раз
        self.assertEqual((by["PBM-205"]["old_price"], by["PBM-205"]["price"]), ("220", "240.00"))  # 2400 / 10
        self.assertEqual((by["PBM-205"]["old_stock"], by["PBM-205"]["stock"]), (2, 20))            # 2 упаковки * 10
        self.assertEqual((by["PBM-410"]["old_stock"], by["PBM-410"]["stock"]), (3, 0))

    def test_source_lines(self):
        by = {i["article"]: i for i in self.out["price"] + self.out["new"] + self.out["check"]}
        self.assertEqual(by["PBM-101"]["lines"], [1, 10])
        self.assertTrue(by["PBM-101"]["dup"])
        self.assertEqual(by["PBM-810"]["lines"], [8])
        self.assertEqual(by["PBM-310"]["lines"], [3, 4])
        self.assertEqual(by["PBM-520"]["lines"], [6])
        self.assertEqual(by["PBM-820"]["lines"], [9])

    def test_review_reasons(self):
        why = {i["article"]: i["reason"] for i in self.out["check"]}
        self.assertIn("конфликт дублей", why["PBM-310"])
        self.assertIn("пустое поле", why["PBM-520"])
        self.assertIn("нулевая упаковка", why["PBM-820"])

    def test_every_price_article_lands_in_exactly_one_group(self):
        self.assertEqual(self.out["stats"], {"price_articles": 8, "new": 1, "changed": 3, "same": 1, "check": 3})


class Duplicates(unittest.TestCase):
    def test_identical_duplicates_count_once(self):
        out = run("A-1;10;5\n", "A-1;x;10;1;9\nA-1;x;10;1;9\nA-1;x;10;1;9\n")
        (item,) = out["stock"]
        self.assertEqual((item["stock"], item["lines"], item["dup"]), (9, [1, 2, 3], True))   # 9, а не 18 и не 27

    def test_duplicates_identical_after_normalization(self):
        out = run("A-1;10;5\n", "a-1 ;x;10;1;9\nA-1;X;10;1;9\n")
        self.assertEqual(arts(out, "check"), [])
        self.assertEqual(arts(out, "stock"), ["A-1"])

    def test_conflicting_price_goes_to_review(self):
        out = run("A-1;10;5\n", "A-1;x;10;1;9\nA-1;x;11;1;9\n")
        self.assertEqual(arts(out, "check"), ["A-1"])
        self.assertEqual(out["new"] + out["price"] + out["stock"] + out["same"], [])

    def test_conflicting_stock_goes_to_review(self):
        out = run("A-1;10;5\n", "A-1;x;10;1;9\nA-1;x;10;1;8\n")
        self.assertEqual(arts(out, "check"), ["A-1"])
        self.assertEqual(out["new"] + out["price"] + out["stock"] + out["same"], [])

    def test_conflict_inside_catalog_goes_to_review(self):
        out = run("A-1;10;5\nA-1;12;5\n", "A-1;x;10;1;5\n")
        self.assertEqual([(i["article"], i["source"]) for i in out["check"]], [("A-1", "каталог")])
        self.assertIn("в прайсе:", out["check"][0]["other"])
        self.assertEqual(out["new"] + out["price"] + out["stock"] + out["same"], [])


class Review(unittest.TestCase):
    def check_one(self, price_line, reason_part):
        out = run("A-1;10;5\n", price_line + "\n")
        self.assertEqual(arts(out, "check"), ["A-1"], price_line)
        self.assertIn(reason_part, out["check"][0]["reason"])
        self.assertEqual(out["new"] + out["price"] + out["stock"] + out["same"], [])

    def test_empty_price(self):
        self.check_one("A-1;x;;1;3", "пустое поле")

    def test_zero_pack(self):
        self.check_one("A-1;x;300;0;3", "нулевая упаковка")

    def test_zero_price(self):
        self.check_one("A-1;x;0;1;3", "нулевая цена")

    def test_not_a_number(self):
        self.check_one("A-1;x;abc;1;3", "не число")

    def test_negative(self):
        self.check_one("A-1;x;-5;1;3", "отрицательное")

    def test_fractional_packs(self):
        self.check_one("A-1;x;10;1;2,5", "целым")

    def test_wrong_field_count(self):
        self.check_one("A-1;x;10;1", "нужно 5 полей")

    def test_empty_article(self):
        out = run("A-1;10;5\n", ";x;10;1;3\n")
        (item,) = out["check"]
        self.assertTrue(item["article"].startswith("(без артикула"))
        self.assertEqual(item["lines"], [1])


class ZeroStock(unittest.TestCase):
    def test_allowed_but_not_publishable(self):
        out = run("A-1;10;5\n", "A-1;x;10;1;0\n")
        self.assertEqual(arts(out, "check"), [])
        self.assertEqual(arts(out, "unpublishable"), ["A-1"])
        self.assertEqual((out["stock"][0]["old_stock"], out["stock"][0]["stock"]), (5, 0))

    def test_new_item_with_zero_stock(self):
        out = run("", "A-2;x;10;1;0\n")
        self.assertEqual((arts(out, "new"), arts(out, "unpublishable")), (["A-2"], ["A-2"]))

    def test_unchanged_zero_stock_is_still_marked(self):
        out = run("A-1;10;0\n", "A-1;x;10;1;0\n")
        self.assertEqual((arts(out, "same"), arts(out, "unpublishable")), (["A-1"], ["A-1"]))


class Changes(unittest.TestCase):
    def test_price_decrease_is_reported(self):
        out = run("A-1;100;5\n", "A-1;x;90;1;5\n")
        self.assertEqual((arts(out, "price"), out["stock"], out["same"]), (["A-1"], [], []))

    def test_stock_increase_and_decrease_are_reported(self):
        for packs in (3, 7):
            out = run("A-1;10;5\n", f"A-1;x;10;1;{packs}\n")
            self.assertEqual((arts(out, "stock"), out["price"]), (["A-1"], []), packs)

    def test_same_numbers_in_other_notation_are_unchanged(self):
        out = run("A-1;240,00;6\n", "A-1;x;240;1;6\n")
        self.assertEqual(arts(out, "same"), ["A-1"])
        out = run("A-1;240,5;6\n", "A-1;x;2405;10;1\n")           # 2405 / 10 = 240,50
        self.assertEqual((out["price"], arts(out, "stock")), ([], ["A-1"]))

    def test_catalog_item_missing_from_price(self):
        out = run("A-1;10;5\nA-2;20;1\n", "A-1;x;10;1;5\n")
        self.assertEqual(arts(out, "absent"), ["A-2"])


class InputFormats(unittest.TestCase):
    def test_header_is_skipped_only_with_flag(self):
        cat = "Артикул;Цена;Остаток\nA-1;10;5\n"
        price = "Артикул;Название;Цена упаковки;Штук в упаковке;Остаток упаковок\nA-1;x;10;1;5\n"
        out = run(cat, price, skip_header=True)
        self.assertEqual((arts(out, "same"), out["check"]), (["A-1"], []))
        self.assertEqual(out["same"][0]["lines"], [2])            # номера строк считаются вместе с заголовком
        self.assertEqual(len(run(cat, price)["check"]), 2)        # без флага заголовок не прячется, а уходит на проверку

    def test_decimal_comma_thousands_space_and_nbsp(self):
        out = run("A-1;1 250,50;12\n", "A-1;x;2\u00a0501,00;2;6\n")
        self.assertEqual(arts(out, "same"), ["A-1"])

    def test_tab_and_comma_delimiters(self):
        out = run("A-1\t10\t5\n", "A-1\tx\t10\t1\t5\n", delimiter="\t")
        self.assertEqual(arts(out, "same"), ["A-1"])
        out = run("A-1,10,5\n", 'A-1,"Цепь, 2 шт",10,1,5\n', delimiter=",")       # запятая внутри кавычек
        self.assertEqual(out["same"][0]["name"], "Цепь, 2 шт")

    def test_cp1251_file(self):
        out = run("A-1;10;5\n", "A-1;Свеча;10;1;5\n", write_enc="cp1251", read_enc="cp1251")
        self.assertEqual(out["same"][0]["name"], "Свеча")

    def test_blank_lines_are_skipped_but_counted(self):
        out = run("A-1;10;5\n", "\nA-1;x;10;1;5\n\n;;;;\n")
        self.assertEqual(out["same"][0]["lines"], [2])
        self.assertEqual(out["check"], [])


class CommandLine(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-X", "utf8", "-I", SCRIPT, *args],
                              capture_output=True, encoding="utf-8")

    def test_end_to_end_with_json(self):
        with tempfile.TemporaryDirectory() as d:
            cp, pp, jp = (os.path.join(d, n) for n in ("c.csv", "p.csv", "r.json"))
            write(cp, CATALOG)
            write(pp, PRICE)
            r = self.cli(cp, pp, "--json", jp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("PBM-810", r.stdout)
            with open(jp, encoding="utf-8") as f:
                data = json.load(f)
        self.assertEqual(arts(data, "new"), ["PBM-810"])
        self.assertEqual(data["stats"]["price_lines"], 10)

    def test_bom_and_windows_line_endings_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            cp, pp = os.path.join(d, "c.csv"), os.path.join(d, "p.csv")
            write(cp, "\ufeffA-1;10;5\r\n")      # BOM как у файла из Excel - только в одном файле,
            write(pp, "A-1;x;10;1;5\r\n")        # иначе одинаковый "мусор" в обоих артикулах совпал бы сам с собой
            r = self.cli(cp, pp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("== Без изменений: 1", r.stdout)

    def test_missing_file_gives_message_not_traceback(self):
        r = self.cli("нет_такого.csv", "и_такого.csv")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Ошибка чтения файла", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_wrong_encoding_gives_hint(self):
        with tempfile.TemporaryDirectory() as d:
            cp, pp = os.path.join(d, "c.csv"), os.path.join(d, "p.csv")
            write(cp, "A-1;10;5\n")
            write(pp, "A-1;Свеча;10;1;5\n", "cp1251")
            r = self.cli(cp, pp)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cp1251", r.stderr)


if __name__ == "__main__":
    unittest.main()
