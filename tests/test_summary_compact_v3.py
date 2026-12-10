"""Регрессионные тесты компактного Summary."""
from __future__ import annotations

import random
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import _shims  # noqa: F401

from services.summary_generator import SummaryContext, SummaryGenerator
from test_core import make_report, make_user


class SummaryCompactV3Tests(unittest.TestCase):
    def test_summary_does_not_add_chatty_or_optional_clothing_text(self):
        now = datetime(2026, 12, 10, 7, 30, tzinfo=ZoneInfo("Europe/Moscow"))
        report = make_report(now.date(), temp=-7, feels=-12, swing=3, code=73, prob=70, snow=0.4)
        generator = SummaryGenerator(rng=random.Random(3))
        text = generator.generate(SummaryContext(make_user(), {}, now, report))

        self.assertNotIn("нарядил уже елку", text.lower())
        self.assertNotIn("новогоднее настроение", text.lower())
        self.assertNotIn("можно добавить:", text.lower())
        self.assertNotIn("на всякий случай взять", text.lower())
        self.assertIn("Надеть:", text)
        self.assertIn("Расписание на", text)


if __name__ == "__main__":
    unittest.main()
