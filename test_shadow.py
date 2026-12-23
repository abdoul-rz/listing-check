import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shadow import assess, main, notification, qualifies, source_health


def row(rent='1299.99', rooms=2):
    return dict(id='test-1', rent=rent, rooms=rooms,
                details='2 pièces · 42 m² Paris 15ème',
                url='https://www.inli.fr/location-appartement-paris-75015/test-1')


class ShadowTests(unittest.TestCase):
    def test_strict_budget_without_minimum_rooms(self):
        self.assertTrue(qualifies(row()))
        self.assertTrue(qualifies(row(rooms=3)))
        self.assertFalse(qualifies(row(rent='1300')))
        self.assertTrue(qualifies(row(rooms=1)))
        self.assertFalse(qualifies(row(rent='1300.01', rooms=1)))

    def test_rich_message_has_button(self):
        message = notification(row())
        self.assertIn('1 299,99', message['text'])
        self.assertEqual(message['reply_markup']['inline_keyboard'][0][0]['url'], row()['url'])

    def test_old_matches_are_reviewed_not_treated_as_new(self):
        report = assess({'test-1': row()}, {'test-1'})
        self.assertEqual(report['new_matches'], [])
        self.assertEqual(len(report['previously_seen_matches_for_review']), 1)

    def test_failure_writes_health_report_without_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shadow-report.json'
            with patch('shadow.STATE', Path(directory) / 'absent.json'), \
                 patch('shadow.requests.get', side_effect=RuntimeError('test failure')), \
                 patch('shadow.requests.post') as post, \
                 patch('shadow.SOURCES', {}), \
                 patch('shadow.collect_trials', return_value={}), \
                 patch('shadow.Path', return_value=path), \
                 patch('builtins.print'):
                with self.assertRaises(SystemExit):
                    main()
            self.assertEqual(json.loads(path.read_text())['sources']['inli']['status'], 'error')
            post.assert_not_called()


class SourceHealthTests(unittest.TestCase):
    def test_partial_outage_is_degraded_not_failed(self):
        health = source_health({'cdc': {'status': 'error'}, 'pichet': {'status': 'trial'}})
        self.assertEqual(health['status'], 'degraded')
        self.assertEqual(health['sources_with_errors'], ['cdc'])
        self.assertEqual(health['usable_sources'], 1)

    def test_total_outage_still_fails(self):
        health = source_health({'cdc': {'status': 'error'}, 'gtf': {'status': 'error'}})
        self.assertEqual(health['status'], 'failed')

    def test_empty_unverified_sources_do_not_count_as_healthy(self):
        self.assertEqual(source_health({'ca': {'status': 'needs_review'}})['status'], 'failed')

    def test_successful_empty_results_are_not_an_outage(self):
        self.assertEqual(source_health({'inli': {'status': 'ok'}})['status'], 'ok')

    def test_main_keeps_partial_results_without_exiting(self):
        from types import SimpleNamespace
        from test_monitor import page
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'shadow-report.json'
            with patch('shadow.STATE', Path(directory) / 'absent.json'), \
                 patch('shadow.requests.get', return_value=SimpleNamespace(
                     text=page(), raise_for_status=lambda: None)), \
                 patch('shadow.SOURCES', {'cdc': MockSourceFailure()}), \
                 patch('shadow.collect_trials', return_value={
                     'pichet': {'status': 'trial', 'candidates': []}}), \
                 patch('shadow.Path', return_value=path), \
                 patch('shadow.os.environ', {}), \
                 patch('builtins.print'):
                main()
            report = json.loads(path.read_text())
            self.assertEqual(report['health']['status'], 'degraded')
            self.assertIn('pichet', report['sources'])


class MockSourceFailure:
    def __call__(self):
        raise TimeoutError('CDC connection timed out')


if __name__ == '__main__':
    unittest.main()
