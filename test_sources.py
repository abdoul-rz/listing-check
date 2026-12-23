import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
from sources import cdc, immopolis, money


class SourceTests(unittest.TestCase):
    def test_french_money(self):
        self.assertEqual(money('1 299,50 €/mois C.C.'), '1299.50')

    def test_cdc_refuses_unhandled_pagination(self):
        soup = BeautifulSoup('<article class="residenceCard"></article>'
                             '<div class="pagination"><a href="#">2</a></div>', 'html.parser')
        with patch('sources.fetch', return_value=soup):
            with self.assertRaisesRegex(RuntimeError, 'pagination'):
                cdc()

    def test_immopolis_requires_cc(self):
        soup = BeautifulSoup('''<div class="list_annonce_single">
            <a href="/annonce/1/">Voir</a>
            <div class="list-annonce-desc">Location Appartement Paris 18ème 25 m2</div>
            <div class="list-annonce-prix">900 € HC</div></div>''', 'html.parser')
        with patch('sources.fetch', return_value=soup):
            with self.assertRaisesRegex(RuntimeError, 'charges-inclusive'):
                immopolis()

    def test_immopolis_accepts_cc(self):
        soup = BeautifulSoup('''<div class="list_annonce_single">
            <a href="/annonce/1/">Voir</a>
            <div class="list-annonce-desc">Location Appartement Paris 18ème 25 m2</div>
            <div class="list-annonce-prix">900 €/mois C.C.</div></div>''', 'html.parser')
        with patch('sources.fetch', return_value=soup):
            rows = immopolis()
        self.assertEqual(rows['Immopolis:1']['rent'], '900')


if __name__ == '__main__':
    unittest.main()
