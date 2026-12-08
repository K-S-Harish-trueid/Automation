"""Voice / typed command parser (qi/voice_commands.py): deterministic, nothing applied here."""
import pytest

from qi import voice_commands as v

CANDS = [
    {"key": "tomato", "name": "Tomato", "aliases": ["tomatoes", "tamatar"]},
    {"key": "onion", "name": "Onion", "aliases": ["onions", "pyaz"]},
    {"key": "potato", "name": "Potato", "aliases": ["potatoes", "aloo", "alu"]},
    {"key": "cucumber", "name": "Cucumber", "aliases": ["cucumbers", "kheera"]},
    {"key": "carrot", "name": "Carrot", "aliases": ["carrots", "gajar"]},
    {"key": "bell pepper", "name": "Bell pepper", "aliases": ["bell peppers", "capsicum"]},
]


def props(text):
    return [(p["action"], p["product_key"], p.get("qty"), p.get("unit")) for p in v.parse(text, CANDS)["proposals"]]


@pytest.mark.parametrize("text,expected", [
    ("Tomato 10 kilograms", [("set_received", "tomato", 10.0, "kg")]),
    ("Onion fifteen point five kilo", [("set_received", "onion", 15.5, "kg")]),
    ("Tomato 10.5 kg. Onion 3 kg", [("set_received", "tomato", 10.5, "kg"), ("set_received", "onion", 3.0, "kg")]),
    ("onion 12,5 kg", [("set_received", "onion", 12.5, "kg")]),
    ("two and a half kilo tomatoes", [("set_received", "tomato", 2.5, "kg")]),
    ("twenty one kg carrots", [("set_received", "carrot", 21.0, "kg")]),
    ("cucumber 750 grams", [("set_received", "cucumber", 0.75, "kg")]),
    ("Change carrot quantity to 8 kg", [("set_received", "carrot", 8.0, "kg")]),
    ("capsicum 4 kg", [("set_received", "bell pepper", 4.0, "kg")]),
])
def test_quantities_decimals_and_number_words(text, expected):
    assert props(text) == expected


def test_indian_english_words():
    assert props("aloo do kilo") == [("set_received", "potato", 2.0, "kg")]
    assert props("pyaz paanch kilo") == [("set_received", "onion", 5.0, "kg")]
    assert props("tamatar das kg") == [("set_received", "tomato", 10.0, "kg")]


def test_english_do_and_a_stay_words():
    # "do" and "a" are numbers only before a unit or half/quarter
    assert props("do the tomatoes 5 kg") == [("set_received", "tomato", 5.0, "kg")]
    assert v.words_to_numbers("a kilo of onions") == "1 kilo of onions"


def test_reject_part_of_a_line():
    assert props("Reject 2 kilograms of potatoes") == [("reject", "potato", 2.0, "kg")]
    assert props("reject 2 kg of potatoes") == [("reject", "potato", 2.0, "kg")]


def test_confirm_one_product():
    out = v.parse("Confirm cucumber", CANDS)
    assert [(p["action"], p["product_key"]) for p in out["proposals"]] == [("confirm", "cucumber")]


@pytest.mark.parametrize("text", ["confirm all", "Confirm everything", "approve the delivery", "confirm the whole order"])
def test_whole_delivery_commands_refused(text):
    out = v.parse(text, CANDS)
    assert out["proposals"] == []
    assert out["refused"], out


def test_reject_all_refused():
    out = v.parse("reject everything", CANDS)
    assert out["proposals"] == [] and out["refused"]


def test_unclear_items_reported():
    out = v.parse("banana 3 kg, tomato", CANDS)
    reasons = [u["reason"] for u in out["unclear"]]
    assert "No product name recognised." in reasons
    assert "No quantity heard for Tomato." in reasons


def test_unit_not_heard_is_flagged():
    p = v.parse("tomato 7", CANDS)["proposals"][0]
    assert p["qty"] == 7.0 and p["unit"] == "kg" and p["unit_heard"] is False


def test_crate_unit_kept_for_conversion():
    p = v.parse("tomato 2 crates", CANDS)["proposals"][0]
    assert (p["qty"], p["unit"]) == (2.0, "crate")
