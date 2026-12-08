"""Starter catalogue and demo vendors (fictional). Runs once on an empty database."""
from __future__ import annotations

from .db import dumps, now

# key, name, plural (for image prompts), aliases (English, Hindi/Urdu, Arabic), approved conversions to kg
PRODUCTS = [
    ("tomato", "Tomato", "tomatoes", ["tamatar", "طماطم", "طماطة", "بندورة"], {"crate": 20}),
    ("carrot", "Carrot", "carrots", ["gajar", "جزر"], {"crate": 20}),
    ("cabbage", "Cabbage", "cabbages", ["patta gobhi", "band gobhi", "ملفوف", "لهانة"], {"crate": 15}),
    ("cauliflower", "Cauliflower", "cauliflowers", ["phool gobhi", "gobi", "قرنابيط", "قرنبيط"], {"crate": 12}),
    ("cucumber", "Cucumber", "cucumbers", ["kheera", "khira", "خيار"], {"crate": 15}),
    ("bell pepper", "Bell pepper", "bell peppers", ["capsicum", "shimla mirch", "pepper", "فلفل حلو", "فليفلة"], {"crate": 10}),
    ("onion", "Onion", "onions", ["pyaz", "pyaaz", "kanda", "بصل"], {"sack": 25}),
    ("potato", "Potato", "potatoes", ["aloo", "alu", "بطاطا", "بطاطس"], {"sack": 25}),
    ("eggplant", "Eggplant", "eggplants", ["brinjal", "baingan", "aubergine", "باذنجان"], {"crate": 15}),
    ("okra", "Okra", "okra", ["bhindi", "lady finger", "ladies finger", "بامية"], {}),
    ("green chilli", "Green chilli", "green chillies", ["hari mirch", "chili", "chilli", "فلفل حار"], {}),
    ("broccoli", "Broccoli", "broccoli", ["بروكلي"], {}),
    ("spinach", "Spinach", "spinach", ["palak", "سبانخ"], {}),
    ("coriander", "Coriander", "coriander leaves", ["dhania", "cilantro", "كزبرة"], {}),
    ("lemon", "Lemon", "lemons", ["nimbu", "lime", "ليمون"], {}),
    ("garlic", "Garlic", "garlic bulbs", ["lahsun", "ثوم"], {}),
    ("ginger", "Ginger", "ginger roots", ["adrak", "زنجبيل"], {}),
    ("beetroot", "Beetroot", "beetroots", ["chukandar", "شمندر"], {}),
    ("radish", "Radish", "radishes", ["mooli", "فجل"], {}),
    ("pumpkin", "Pumpkin", "pumpkins", ["kaddu", "قرع"], {}),
    ("zucchini", "Zucchini", "zucchini", ["courgette", "كوسا"], {}),
    ("lettuce", "Lettuce", "lettuce", ["خس"], {}),
]

VENDORS = [
    ("Green Valley Produce", "GV", "Demo vendor (fictional)"),
    ("Sunrise Farm Fresh", "SF", "Demo vendor (fictional)"),
    ("Al-Safa Vegetables", "AS", "Demo vendor (fictional). Arabic receipts."),
    ("Abu Ali Wholesale", "AA", "Demo vendor (fictional). Handwritten-style Arabic receipts."),
]


def seed(conn) -> None:
    if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        for key, name, plural, aliases, conv in PRODUCTS:
            conn.execute("INSERT INTO products (key, name, unit, aliases, conversions) VALUES (?,?,?,?,?)",
                         (key, name, "kg", dumps([plural, *aliases]), dumps(conv)))
    if conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] == 0:
        for name, code, notes in VENDORS:
            conn.execute("INSERT INTO vendors (name, code, notes, created, demo) VALUES (?,?,?,?,1)", (name, code, notes, now()))
