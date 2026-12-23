import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shadow import assess, main, notification, qualifies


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


if __name__ == '__main__':
    unittest.main()
