import unittest

from runtime.latin_ru import to_cyrillic
from runtime.stress_fix_ru import fix, pre_mark
from runtime.units_ru import expand_units


class TextTests(unittest.TestCase):
    def test_measurements(self):
        for value, expected in (
            ("−3 °C", "минус 3 градуса"),
            ("21°С", "21 градус"),
            ("+11°", "плюс 11 градусов"),
            ("7 м/с", "7 метров в секунду"),
            ("2,5 м/с", "2,5 метра в секунду"),
            ("112 км/ч", "112 километров в час"),
            ("752 мм рт. ст.", "752 миллиметра ртутного столба"),
            ("1013 гПа", "1013 гектопаскалей"),
            ("5 кВт·ч", "5 киловатт-часов"),
        ):
            with self.subTest(value=value):
                self.assertEqual(expand_units(value), expected)

    def test_stress(self):
        for text, raw, expected in (
            ("Все уже дома.", "Все уж+е дом+а.", "Все уж+е д+ома."),
            ("Дома у нас", "Дом+а у нас", "Д+ома у нас"),
            ("Нет сети", "Нет сет+и", "Нет с+ети"),
            ("Закрой двери", "Закр+ой двер+и", "Закр+ой дв+ери"),
            ("На входной двери", "На входн+ой двер+и", "На входн+ой двер+и"),
            ("В среду", "В сред+у", "В ср+еду"),
            (
                "Доллар стоит девяносто рублей",
                "Д+оллар сто+ит девян+осто рубл+ей",
                "Д+оллар ст+оит девян+осто рубл+ей",
            ),
            ("Батарейка села", "Батар+ейка сел+а", "Батар+ейка с+ела"),
            ("Из села", "Из сел+а", "Из сел+а"),
            ("Уже дом+а", "Уж+е дом+а", "Уж+е дом+а"),
        ):
            with self.subTest(text=text):
                self.assertEqual(fix(text, raw), expected)
        self.assertEqual(pre_mark("ни хрена"), "ни хрен+а")

    def test_brands(self):
        self.assertEqual(
            to_cyrillic("Spotify OpenAI Netflix Zigbee USB Imagine Dragons"),
            "спотифай опен эй ай нетфликс зигби ю эс би имэджин драгонс",
        )
