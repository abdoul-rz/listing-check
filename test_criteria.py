import unittest
from criteria import qualifies, surface_m2


class CriteriaTests(unittest.TestCase):
    def test_strict_surface_threshold(self):
        for area, expected in (('29.99', False), ('30', False), ('30.01', True)):
            with self.subTest(area=area):
                self.assertEqual(qualifies({'rent': '1000', 'surface_m2': area}), expected)

    def test_surface_from_source_descriptions(self):
        for text in ('Studio 31 m² Paris', 'Appartement 31m2', '31,5 m²'):
            with self.subTest(text=text):
                self.assertTrue(qualifies({'rent': '1000', 'details': text}))

    def test_unknown_or_invalid_surface_is_rejected(self):
        for area in (None, '', 'NaN', 'Infinity', '-1'):
            with self.subTest(area=area):
                self.assertFalse(qualifies({'rent': '1000', 'surface_m2': area}))

    def test_budget_and_room_count(self):
        self.assertTrue(qualifies({'rent': '1299.99', 'surface_m2': '31', 'rooms': 1}))
        self.assertFalse(qualifies({'rent': '1300', 'surface_m2': '31'}))

    def test_does_not_confuse_rent_and_surface(self):
        self.assertIsNone(surface_m2({'details': 'Paris 12e · 1000 €'}))


if __name__ == '__main__':
    unittest.main()
