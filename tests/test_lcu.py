import unittest
from unittest.mock import Mock

from aram_picker.lcu import ChampionNameMapper


class ChampionNameTests(unittest.TestCase):
    def test_invalid_names_fall_back_to_id(self):
        cache = Mock()
        cache.read_text.return_value = '{"1": 123, "2": null, "3": "A", "4": " ", "x": "B"}'
        mapper = ChampionNameMapper(cache)
        self.assertTrue(mapper._load_cache())
        self.assertEqual(mapper.get_name(3), "A")
        for champion_id in (1, 2, 4):
            self.assertEqual(mapper.get_name(champion_id), f"英雄#{champion_id}")
