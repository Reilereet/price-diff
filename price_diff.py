#!/usr/bin/env python3
"""Сверка каталога с прайсом поставщика. Только стандартная библиотека (проверено на Python 3.11-3.13).

  python price_diff.py catalog.csv price.csv [--skip-header] [--delimiter ;]
                       [--encoding utf-8-sig] [--json result.json]

  catalog.csv: артикул;цена за штуку;остаток в штуках
  price.csv:   артикул;название;цена упаковки;штук в упаковке;остаток упаковок

Правила:
  * артикул приводится к виду PBM-101 (регистр, пробелы, тире, кириллические двойники латиницы);
  * цена прайса пересчитывается в цену за штуку (цена упаковки / штук в упаковке, до копеек),
    остаток - в штуки (упаковки * штук в упаковке);
  * одинаковые дубли считаются один раз, разные - уходят на проверку;
  * на проверку уходят также пустая или нулевая цена, нулевая упаковка, не-числа,
    отрицательные и дробные значения, строки без артикула;
  * нулевой остаток допустим, но позиция помечается как недоступная для публикации.
"""
import argparse
import csv
import json
import re
import sys
from decimal import ROUND_HALF_UP, Decimal

DASHES = {ord(c): "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"}  # разные тире и минус -> "-"
# кириллические А В Е К М Н О Р С Т Х -> латинские A B E K M H O P C T X (на глаз не отличить)
LOOKALIKES = str.maketrans("\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0425", "ABEKMHOPCTX")
INVISIBLE = "\u200b\ufeff"  # невидимые символы: пробел нулевой ширины и BOM


class RowError(Exception):
    """Строку нельзя разобрать: она не сравнивается, а уходит на проверку."""


def norm_article(raw):
    """' pbm-101 ', 'PBM 101', 'pbm–101', 'РВМ101' (кириллица) -> 'PBM-101'."""
    s = re.sub(r"[\s" + INVISIBLE + "]+", "", raw.translate(DASHES)).upper().translate(LOOKALIKES)
    m = re.fullmatch(r"([^\W\d_]+)[-_]?(\d+)", s)
    return f"{m.group(1)}-{m.group(2)}" if m else s


def num(raw, what, integer=False):
    """'1 100,50' -> Decimal('1100.50'). Пусто, не число, отрицательное, дробное (для штук) -> RowError."""
    s = re.sub(r"\s", "", raw).replace(",", ".")
    if not s:
        raise RowError(f"пустое поле «{what}»")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s):
        raise RowError(f"«{what}» не число: {raw.strip()!r}")
    v = Decimal(s)
    if v < 0:
        raise RowError(f"«{what}» отрицательное: {raw.strip()!r}")
    if integer:
        if v != v.to_integral_value():
            raise RowError(f"«{what}» должно быть целым: {raw.strip()!r}")
        return int(v)
    return v


def parse_catalog(r):
    if len(r) != 3:
        raise RowError(f"нужно 3 поля, найдено {len(r)}")
    return {"name": "", "price": num(r[1], "цена за штуку"), "stock": num(r[2], "остаток", True)}


def parse_price(r):
    if len(r) != 5:
        raise RowError(f"нужно 5 полей, найдено {len(r)}")
    pack_price = num(r[2], "цена упаковки")
    per_pack = num(r[3], "штук в упаковке", True)
    packs = num(r[4], "остаток упаковок", True)
    if per_pack == 0:
        raise RowError("нулевая упаковка (штук в упаковке = 0)")
    if pack_price == 0:
        raise RowError("нулевая цена упаковки")
    return {"name": r[1].strip(),
            "price": (pack_price / per_pack).quantize(Decimal("0.01"), ROUND_HALF_UP),  # цена за штуку
            "stock": packs * per_pack}                                                  # остаток в штуках


def load(path, parse, delimiter, encoding, skip_header):
    """Файл -> {артикул: [(номер строки, запись или None, ошибка или None), ...]}."""
    groups = {}
    with open(path, encoding=encoding, newline="") as f:
        reader = csv.reader(f, delimiter=delimiter)
        for i, row in enumerate(reader):
            n = reader.line_num
            if (skip_header and i == 0) or not any(c.strip() for c in row):
                continue
            art = norm_article(row[0])
            if not art:
                groups.setdefault(f"(без артикула, строка {n})", []).append((n, None, "пустой артикул"))
                continue
            try:
                groups.setdefault(art, []).append((n, parse(row), None))
            except RowError as e:
                groups.setdefault(art, []).append((n, None, str(e)))
    return groups


def money(v):
    v = Decimal(v)
    return str(int(v)) if v == v.to_integral_value() else f"{v:.2f}"


def describe(rec):
    return f"{money(rec['price'])} ₽/шт, {rec['stock']} шт"


def resolve(groups):
    """Одинаковые дубли -> одна запись, разные дубли и строки с ошибками -> на проверку."""
    good, check = {}, {}
    for art, rows in groups.items():
        lines = [n for n, _, _ in rows]
        errors = [f"строка {n}: {e}" for n, _, e in rows if e]
        if errors:
            check[art] = {"lines": lines, "reason": "ошибка: " + "; ".join(errors)}
            continue
        variants = {(p["name"].casefold(), p["price"], p["stock"]) for _, p, _ in rows}
        if len(variants) > 1:
            vals = "; ".join(f"строка {n}: {p['name'] or art}, {describe(p)}" for n, p, _ in rows)
            check[art] = {"lines": lines, "reason": "конфликт дублей: " + vals}
        else:
            good[art] = {**rows[0][1], "lines": lines, "dup": len(rows) > 1}
    return good, check


def compare(cat, new, cat_check, new_check):
    out = {k: [] for k in ("new", "price", "stock", "same", "unpublishable", "check", "absent")}
    status = {}  # артикул прайса -> new | changed | same | check (каждый артикул ровно в одной группе)
    for art, why in sorted(new_check.items()):
        status[art] = "check"
        other = f"в каталоге: {describe(cat[art])}" if art in cat else ""
        out["check"].append({"article": art, "source": "прайс", "other": other, **why})
    for art, why in sorted(cat_check.items()):
        other = f"в прайсе: {describe(new[art])}" if art in new else ""
        out["check"].append({"article": art, "source": "каталог", "other": other, **why})
    for art, n in sorted(new.items()):
        if art in cat_check:
            status[art] = "check"
            continue
        item = {"article": art, "name": n["name"], "lines": n["lines"], "dup": n["dup"],
                "price": str(n["price"]), "stock": n["stock"]}
        c = cat.get(art)
        if c is None:
            out["new"].append(item)
            status[art] = "new"
        else:
            item.update(old_price=str(c["price"]), old_stock=c["stock"])
            if n["price"] != c["price"]:
                out["price"].append(item)
            if n["stock"] != c["stock"]:
                out["stock"].append(item)
            if n["price"] == c["price"] and n["stock"] == c["stock"]:
                out["same"].append(item)
                status[art] = "same"
            else:
                status[art] = "changed"
        if n["stock"] == 0:
            out["unpublishable"].append(item)
    for art, c in sorted(cat.items()):
        if art not in new and art not in new_check:
            out["absent"].append({"article": art, "lines": c["lines"], "price": str(c["price"]), "stock": c["stock"]})
    counts = {k: sum(1 for s in status.values() if s == k) for k in ("new", "changed", "same", "check")}
    assert sum(counts.values()) == len(new) + len(new_check), "артикул прайса потерян при сравнении"
    out["stats"] = {"price_articles": len(new) + len(new_check), **counts}
    return out


def lines_text(lines):
    return ("строки " if len(lines) > 1 else "строка ") + ", ".join(map(str, lines))


def src(i):
    return "прайс, " + lines_text(i["lines"]) + (" - одинаковые дубли учтены один раз" if i["dup"] else "")


def label(i):
    return f"{i['article']} {i['name']}".strip()


def report(out):
    def head(title, key):
        print(f"\n== {title}: {len(out[key])}")
        return out[key]

    st = out["stats"]
    print(f"Прайс: {st['price_lines']} строк, {st['price_articles']} артикулов = новых {st['new']} + "
          f"с изменениями {st['changed']} + без изменений {st['same']} + на проверку {st['check']}")
    for i in head("Новые позиции", "new"):
        print(f"  {label(i)}: {money(i['price'])} ₽/шт, {i['stock']} шт [{src(i)}]")
    for i in head("Изменения цены (за штуку)", "price"):
        old, cur = Decimal(i["old_price"]), Decimal(i["price"])
        d = cur - old
        pct = f"{(d / old * 100).quantize(Decimal('0.1'), ROUND_HALF_UP):+f}%" if old else "-"
        sign = "+" if d > 0 else "-"
        print(f"  {label(i)}: {money(old)} -> {money(cur)} ₽/шт ({sign}{money(abs(d))} ₽, {pct}) [{src(i)}]")
    for i in head("Изменения наличия (в штуках)", "stock"):
        print(f"  {label(i)}: {i['old_stock']} -> {i['stock']} шт [{src(i)}]")
    for i in head("Без изменений", "same"):
        print(f"  {label(i)}: {money(i['price'])} ₽/шт, {i['stock']} шт [{src(i)}]")
    for i in head("Недоступны для публикации (остаток 0)", "unpublishable"):
        print(f"  {label(i)} [{src(i)}]")
    for i in head("На проверку (ошибки и конфликты)", "check"):
        extra = f" ({i['other']})" if i["other"] else ""
        print(f"  {i['article']} [{i['source']}, {lines_text(i['lines'])}]: {i['reason']}{extra}")
    for i in head("Есть в каталоге, но нет в прайсе", "absent"):
        print(f"  {i['article']}: {money(i['price'])} ₽/шт, {i['stock']} шт [каталог, {lines_text(i['lines'])}]")
    print("\nЕсли у позиции изменились и цена, и остаток, она показана в обоих разделах изменений.")


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # вывод всегда в UTF-8, даже при перенаправлении в файл
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("catalog", help="файл каталога")
    ap.add_argument("price", help="файл прайса поставщика")
    ap.add_argument("--delimiter", default=";", help="разделитель полей, по умолчанию ; (табуляция: tab)")
    ap.add_argument("--encoding", default="utf-8-sig", help="кодировка, по умолчанию utf-8-sig (из Excel часто cp1251)")
    ap.add_argument("--skip-header", action="store_true", help="первая строка обоих файлов - заголовок")
    ap.add_argument("--json", metavar="ФАЙЛ", help="сохранить результат ещё и в JSON")
    a = ap.parse_args(argv)
    delimiter = "\t" if a.delimiter in ("tab", "\\t") else a.delimiter
    if len(delimiter) != 1:
        ap.error("--delimiter должен быть одним символом")
    try:
        cat, cat_check = resolve(load(a.catalog, parse_catalog, delimiter, a.encoding, a.skip_header))
        price_groups = load(a.price, parse_price, delimiter, a.encoding, a.skip_header)
    except (OSError, ValueError, LookupError, csv.Error) as e:
        hint = " (попробуйте --encoding cp1251)" if isinstance(e, UnicodeDecodeError) else ""
        sys.exit(f"Ошибка чтения файла: {e}{hint}")
    new, new_check = resolve(price_groups)
    out = compare(cat, new, cat_check, new_check)
    out["stats"]["price_lines"] = sum(len(v) for v in price_groups.values())
    report(out)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
