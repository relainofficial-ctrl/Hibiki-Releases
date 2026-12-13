import unittest

from bot.moderation.rules import AUDIT, Activity, Detector, Hit, decide, defaults


class Detection(unittest.TestCase):
    def setUp(self):
        self.cfg = defaults()
        self.cfg["words"] = ["違反", "spam"]
        self.detector = Detector()

    def feed(self, content, count=1):
        for i in range(count):
            hits = self.detector.message(self.cfg, 42, i, i / 2, content)
        return {h.key: h for h in hits}

    def test_message_rules_and_switches(self):
        cases = {"flood": ("", 8), "repeat": ("同じ文章", 4),
                 "mentions": (" ".join(f"<@{i}>" for i in range(8)), 1),
                 "invite": ("https://discord.gg/abc", 1), "words": ("ＳＰＡＭ", 1),
                 "emoji": ("👍🏽" * 20 + "<:custom:123>" * 5, 1), "lines": ("\n" * 15, 1)}
        for key, args in cases.items():
            with self.subTest(rule=key):
                self.detector = Detector()
                self.assertTrue(self.feed(*args)[key].certain)
                self.cfg["rules"][key][0] = False
                self.detector = Detector()
                self.assertNotIn(key, self.feed(*args))
                self.cfg["rules"][key][0] = True

    def test_bursts(self):
        for key in AUDIT | {"join"}:
            with self.subTest(rule=key):
                setting = self.cfg["rules"][key]
                for n in range(setting[1] - 1):
                    self.assertIsNone(self.detector.burst(self.cfg, key, 1, n, 0))
                self.assertIsNone(self.detector.burst(self.cfg, key, 2, 100, 0))
                self.assertFalse(self.detector.burst(self.cfg, key, 1, 100, 1).certain)
                self.assertIsNone(self.detector.burst(self.cfg, key, 1, 100, 1))
                self.assertIsNone(self.detector.burst(self.cfg, key, 1, 101, 500))
                setting[0] = False
                for i in range(15):
                    self.assertIsNone(self.detector.burst(self.cfg, key, 1, i, 501))

    def test_low_confidence(self):
        for i in range(4):
            hits = self.detector.message(self.cfg, 42, i, i, f"繰り返される長いメッセージ{i}")
        self.assertFalse(hits[0].certain)
        self.assertEqual(decide(self.cfg, hits[0], 30), "log")
        self.assertFalse(Activity(1, 42, 3, hits).valid)
        self.assertTrue(Activity(1, 42, 4, ()).valid)

    def test_allowlist_boundaries(self):
        self.cfg["allowed"] = ["OK"]
        self.assertFalse(self.feed("discord.com/invite/OK"))
        self.assertTrue(self.feed("discord.gg/OKbad"))
        self.assertFalse(self.feed("notdiscord.gg/abc"))
        self.assertFalse(self.feed("<@123>" * 10))
        self.assertFalse(self.feed("👨‍👩‍👧‍👦" * 10))

    def test_stages(self):
        hit = Hit("words", 1, 1, "")
        self.assertEqual([decide(self.cfg, hit, i) for i in range(4)],
                         ["warn", "delete", "timeout", "timeout"])
        self.assertEqual(decide(self.cfg, Hit("mentions", 8, 2, ""), 0), "delete")
        self.cfg["severe"] = "ban"
        self.assertEqual(decide(self.cfg, Hit("words", 1, 3, ""), 0), "ban")
        self.assertEqual(decide(self.cfg, Hit("ban", 5, 3, "", False), 0), "log")
