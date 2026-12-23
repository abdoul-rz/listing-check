import asyncio
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from upstream_trial import AVAILABLE_EXTRA_SLUGS, EXTRA_SLUGS, candidate, inspect_source, load_scrapers


def item(**changes):
    fields = dict(price_eur=900, charges_included=True, arrondissement=12,
                  raw_text='Location appartement studio', provider='Test',
                  item_id='1', url='https://example.org/listing/1',
                  address='Paris 12e', size='42 m²')
    fields.update(changes)
    return SimpleNamespace(**fields)


class CandidateTests(unittest.TestCase):
    def test_surface_must_be_strictly_greater_than_30(self):
        for size in ('9 m²', '30 m²', 'unknown'):
            with self.subTest(size=size):
                self.assertEqual(candidate(item(size=size), 'test')[1], 'surface_not_greater_than_30')
        row, reason = candidate(item(size='30,1 m²'), 'test')
        self.assertIsNone(reason)
        self.assertEqual(row['surface_m2'], '30.1')

    def test_excludes_unknown_charges(self):
        self.assertEqual(candidate(item(charges_included=None), 'test')[1], 'charges_not_confirmed')

    def test_budget_strictly_less_than_1300(self):
        self.assertEqual(candidate(item(price_eur=1300), 'test')[1], 'over_budget')

    def test_rejects_nonfinite_price(self):
        self.assertEqual(candidate(item(price_eur=float('nan')), 'test')[1], 'unknown_rent')

    def test_excludes_shared_housing(self):
        self.assertEqual(candidate(item(raw_text='Appartement en colocation'), 'test')[1], 'room_or_shared_housing')

    def test_does_not_trust_default_paris_address(self):
        self.assertEqual(candidate(item(arrondissement=None, address='Paris'), 'test')[1], 'paris_location_not_confirmed')

    def test_requires_residential_evidence(self):
        self.assertEqual(candidate(item(raw_text='Parking à louer'), 'test')[1], 'whole_dwelling_not_confirmed')

    def test_only_selected_agencies_active_with_no_db_or_delivery_modules(self):
        scrapers = load_scrapers()
        self.assertEqual({s.slug for s in scrapers}, EXTRA_SLUGS)
        self.assertEqual({s.slug for s in scrapers}, {'oralia', 'pgi', 'pichet'})
        self.assertEqual(len(scrapers), 3)
        self.assertEqual(len(AVAILABLE_EXTRA_SLUGS), 15)
        from sources import SOURCES, AVAILABLE_SOURCES
        self.assertEqual(SOURCES, {})
        self.assertEqual(set(AVAILABLE_SOURCES), {'cdc', 'immopolis'})
        self.assertNotIn('utils.db', sys.modules)
        self.assertNotIn('utils.notify', sys.modules)
        from utils import utils as config
        self.assertEqual(config.MIN_SIZE, 30)
        self.assertEqual(config.EXCLUDED_ARRONDISSEMENTS, set())


class IsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_error_does_not_escape(self):
        scraper = SimpleNamespace(provider='Test', slug='test',
                                  scrape=AsyncMock(side_effect=RuntimeError('test failure')))
        slug, report = await inspect_source(scraper, None, asyncio.Semaphore(1))
        self.assertEqual(slug, 'test')
        self.assertEqual(report['status'], 'error')

    async def test_empty_output_is_not_confirmed_empty_stock(self):
        scraper = SimpleNamespace(provider='Test', slug='test', scrape=AsyncMock(return_value=[]))
        _, report = await inspect_source(scraper, None, asyncio.Semaphore(1))
        self.assertEqual(report['status'], 'needs_review')
        self.assertFalse(report['coverage_verified'])
        self.assertFalse(report['sends_messages_in_this_job'])
        self.assertEqual(report['delivery_handled_by'], 'notify-extra')

    async def test_safety_limit_is_explicit(self):
        scraper = SimpleNamespace(provider='Test', slug='test',
                                  scrape=AsyncMock(return_value=[item(), item()]),
                                  enrich=AsyncMock(return_value=item()))
        with patch('upstream_trial.DETAIL_LIMIT', 1):
            _, report = await inspect_source(scraper, None, asyncio.Semaphore(1))
        self.assertEqual(report['rejection_counts']['detail_safety_limit'], 1)
        self.assertEqual(scraper.enrich.await_count, 1)

    async def test_source_timeout_is_caught(self):
        async def slow(client):
            await asyncio.sleep(1)
        scraper = SimpleNamespace(provider='Test', slug='test', scrape=slow)
        with patch('upstream_trial.SOURCE_TIMEOUT', 0.01):
            _, report = await inspect_source(scraper, None, asyncio.Semaphore(1))
        self.assertEqual(report['status'], 'error')


if __name__ == '__main__':
    unittest.main()
