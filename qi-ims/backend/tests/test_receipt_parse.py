"""Rule-based receipt structuring (ai/receipt_parse.py) on Markdown / HTML text as Nuqta returns it. No model runs."""
import pytest

from ai import receipt_parse as rp


@pytest.fixture(autouse=True)
def catalogue():
    rp.set_catalog({"tomato": ["Tomato", "tomatoes", "طماطم"], "onion": ["Onion", "onions", "بصل"],
                    "cucumber": ["Cucumber", "خيار"], "potato": ["Potato", "aloo"]}, restrict=True)


ENGLISH = """# Al-Safa Vegetables
Invoice No: AS-812
Date: 07/12/2026

| Item | Qty | Rate | Amount |
|---|---|---|---|
| Tomato | 20 kg | 750 | 15,000 |
| Onion | 10 kg | 650 | 6,500 |
| Cucumber | 5 kg | 900 | 4,500 |

**Total: 26,000 IQD**"""

ARABIC = """وصل رقم: 1045
التاريخ: 2026-12-05
| المادة | الكمية | السعر | المبلغ |
|---|---|---|---|
| طماطم | ٣ | ١٠٠٠ | ٣٠٠٠ |
| بصل | 2 | 500 | 1000 |
المجموع 4000"""

HTML_ONE_LINE = ("<table><tr><th>Item</th><th>Quantity</th><th>Unit price</th><th>Total</th></tr>"
                 "<tr><td>Potato</td><td>25 kg</td><td>400</td><td>10000</td></tr>"
                 "<tr><td>Mystery leaf</td><td>2</td><td>100</td><td>200</td></tr></table>")


def items(r):
    return [(l["item"], l["quantity"], l["unit"], l["unit_price"], l["line_total"]) for l in r["lines"]]


def test_english_markdown_table():
    r = rp.parse_reading(ENGLISH)
    assert (r["supplier"], r["reference"], r["date"], r["currency"], r["total"]) == \
        ("Al-Safa Vegetables", "AS-812", "2026-12-07", "IQD", 26000.0)
    assert items(r) == [("Tomato", 20.0, "kg", 750.0, 15000.0), ("Onion", 10.0, "kg", 650.0, 6500.0),
                        ("Cucumber", 5.0, "kg", 900.0, 4500.0)]
    assert all(rp.line_warnings(l) == [] for l in r["lines"])


def test_arabic_markdown_table_with_arabic_digits():
    r = rp.parse_reading(ARABIC)
    assert r["reference"] == "1045" and r["date"] == "2026-12-05" and r["total"] == 4000.0
    assert r["supplier"] is None                       # the table header is not a supplier name
    assert items(r) == [("طماطم", 3.0, None, 1000.0, 3000.0), ("بصل", 2.0, None, 500.0, 1000.0)]
    assert rp.match_item("طماطم")["catalogue_item"] == "tomato"
    assert rp.match_item("بصل")["status"] == "matched"
    assert "no unit" in rp.line_warnings(r["lines"][0])


def test_html_table_on_one_line():
    r = rp.parse_reading(HTML_ONE_LINE)
    assert r["total"] is None                          # "Total" column header is not the document total
    assert items(r)[0] == ("Potato", 25.0, "kg", 400.0, 10000.0)
    m = rp.match_item("Mystery leaf")
    assert m["status"] == "review"                     # unknown names go to a person, never auto-matched


def test_row_with_wrong_arithmetic_is_flagged():
    r = rp.parse_reading("| Item | Qty | Rate | Amount |\n|---|---|---|---|\n| Onion | 10 kg | 650 | 7,500 |")
    assert any("not 7,500" in w for w in rp.line_warnings(r["lines"][0]))


def test_ocr_dot_slip_matches_by_skeleton():
    assert rp.match_item("يصل")["catalogue_item"] == "onion"     # بصل with a moved dot
