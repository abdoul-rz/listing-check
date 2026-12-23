import unittest
from unittest.mock import Mock

from multi_notify import deliver, valid_candidate


def row(identifier='1', rent='900'):
    return dict(id=identifier, rent=rent, details='Studio · Paris 12e · 42 m²',
                url='https://example.org/listing/' + identifier, provider='Test')


def report(*rows):
    return {'sources': {'test': {'status': 'trial', 'candidates': list(rows)}}}


class DeliveryTests(unittest.TestCase):
    def test_sends_each_new_listing_and_checkpoints(self):
        sender, checkpoint = Mock(), Mock()
        seen = set()
        sent, failed = deliver(report(row('1'), row('2')), seen, sender, checkpoint, Mock())
        self.assertEqual((sent, failed), (2, 0))
        self.assertEqual(sender.call_count, 2)
        self.assertEqual(checkpoint.call_count, 2)
        self.assertEqual(seen, {'test:1', 'test:2'})
        self.assertIn('validation', sender.call_args.args[0][0]['notice'])

    def test_no_repeated_alert(self):
        sender = Mock()
        sent, failed = deliver(report(row()), {'test:1'}, sender, Mock(), Mock())
        self.assertEqual((sent, failed), (0, 0))
        sender.assert_not_called()

    def test_no_duplicate_inli_delivery(self):
        sender = Mock()
        deliver({'sources': {'inli': {'status': 'ok', 'candidates': [row()]}}},
                set(), sender, Mock(), Mock())
        sender.assert_not_called()

    def test_failed_delivery_does_not_consume_listing(self):
        sender = Mock(side_effect=[RuntimeError('test'), None])
        seen = set()
        sent, failed = deliver(report(row('1'), row('2')), seen, sender, Mock(), Mock())
        self.assertEqual((sent, failed), (1, 1))
        self.assertEqual(seen, {'test:2'})

    def test_failed_source_does_not_block_healthy_source(self):
        payload = report(row())
        payload['sources']['broken'] = {'status': 'error', 'candidates': [row('2')]}
        sender = Mock()
        sent, failed = deliver(payload, set(), sender, Mock(), Mock())
        self.assertEqual((sent, failed), (1, 0))

    def test_invalid_budget_excluded(self):
        for rent in ('1300', 'NaN', '-1', '0', 'not a price'):
            with self.subTest(rent=rent):
                self.assertFalse(valid_candidate(row(rent=rent)))

    def test_surface_filter_is_enforced_before_delivery(self):
        for area in ('30', '29.9', 'unknown'):
            with self.subTest(area=area):
                candidate = row()
                candidate['details'] = f'Studio Paris 12e · {area} m²'
                sender = Mock()
                deliver(report(candidate), set(), sender, Mock(), Mock())
                sender.assert_not_called()

    def test_failed_checkpoint_stops_delivery(self):
        sender = Mock()
        with self.assertRaises(OSError):
            deliver(report(row('1'), row('2')), set(), sender,
                    Mock(side_effect=OSError('disk error')), Mock())
        self.assertEqual(sender.call_count, 1)


if __name__ == '__main__':
    unittest.main()
