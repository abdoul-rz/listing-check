import unittest
from monitor import scrape


def card(href, details='2 pièces · 42 m² Paris 15ème', price='1 007 € cc'):
    return (f'<div class="featured-item"><a href="{href}">'
            f'<div class="featured-details">{details}</div>'
            f'<div class="featured-price">{price}</div></a></div>')


def page(*cards, count=None):
    count = len(cards) if count is None else count
    return (f'<div class="ads-results"><div class="sf-results-head">'
            f'<h5>{count} logements</h5></div>{"".join(cards)}</div>')


class ScrapeTests(unittest.TestCase):
    def test_room_does_not_block_apartment(self):
        rows = scrape(page(
            card('/location-chambre-paris-75015/PRV-341517'),
            card('/location-appartement-paris-75013/PRV-341440'),
        ))
        self.assertEqual(list(rows), ['PRV-341440'])
        self.assertEqual(rows['PRV-341440']['rooms'], 2)
        self.assertEqual(rows['PRV-341440']['rent'], '1007')

    def test_room_without_apartment_fields_is_excluded(self):
        self.assertEqual(scrape(page(card(
            '/location-chambre-paris-75015/PRV-341517',
            details='Chambre en colocation', price='Nous consulter',
        ))), {})

    def test_apartment_arrondissement_url_variants(self):
        for slug in ('paris-75018', 'paris-18eme-75018', 'paris-1er-75001',
                     'paris-2e-75002', 'paris-20eme-75020'):
            with self.subTest(slug=slug):
                rows = scrape(page(card(f'/location-appartement-{slug}/441-3122-9844')))
                self.assertEqual(list(rows), ['441-3122-9844'])

    def test_room_with_arrondissement_is_excluded(self):
        self.assertEqual(scrape(page(card(
            '/location-chambre-paris-15eme-75015/PRV-341517',
            details='Chambre en colocation', price='Nous consulter',
        ))), {})

    def test_invalid_paris_postal_codes_still_fail(self):
        for postal in ('75000', '75021', '75118', '69001'):
            with self.subTest(postal=postal):
                with self.assertRaisesRegex(RuntimeError, 'Unverified rent or Paris location'):
                    scrape(page(card(f'/location-appartement-paris-18eme-{postal}/PRV-1')))

    def test_incomplete_results_still_fail(self):
        with self.assertRaisesRegex(RuntimeError, 'Expected 2 listings'):
            scrape(page(card('/location-chambre-paris-75015/PRV-341517'), count=2))

    def test_unknown_apartment_location_still_fails(self):
        with self.assertRaisesRegex(RuntimeError, 'Unverified rent or Paris location'):
            scrape(page(card('/location-appartement-lyon-69001/PRV-1')))

    def test_unknown_apartment_rent_still_fails(self):
        with self.assertRaisesRegex(RuntimeError, 'Unverified rent or Paris location'):
            scrape(page(card('/location-appartement-paris-75013/PRV-1', price='Nous consulter')))


if __name__ == '__main__':
    unittest.main()
