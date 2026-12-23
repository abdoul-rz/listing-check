import unittest
from unittest.mock import Mock, patch

import requests
from bs4 import BeautifulSoup

from monitor import scrape, send
from photos import card_photo, first_photo
from test_monitor import card, page

TOKEN = '123456:example_token'
ENV = {'TELEGRAM_BOT_TOKEN': TOKEN, 'TELEGRAM_CHAT_ID': '12345'}


def response(ok=True, result=None):
    return Mock(ok=ok, status_code=200 if ok else 400,
                json=Mock(return_value=result or {'ok': ok}))


def listing():
    return dict(id='test', details='Paris 12e · 42 m²', rent='1000',
                url='https://example.org/listing/1',
                image_url='https://example.org/photo.jpg')


class PhotoTests(unittest.TestCase):
    def test_extract_https_photo_and_skip_data_placeholder(self):
        soup = BeautifulSoup('<img src="data:image/png;base64,abc" data-src="/photo.jpg">', 'html.parser')
        self.assertEqual(card_photo(soup, 'https://example.org/listings'), 'https://example.org/photo.jpg')
        self.assertIsNone(first_photo(['javascript:alert(1)', 'http://example.org/photo.jpg']))

    def test_inli_card_retains_photo(self):
        html = card('/location-appartement-paris-75012/test').replace(
            '</a>', '<img src="https://example.org/photo.jpg"></a>')
        self.assertEqual(scrape(page(html))['test']['image_url'], 'https://example.org/photo.jpg')

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', return_value=response())
    def test_photo_with_caption_and_button(self, post, get):
        send([listing()])
        self.assertEqual(post.call_count, 1)
        self.assertTrue(post.call_args.args[0].endswith('/sendPhoto'))
        payload = post.call_args.kwargs['json']
        self.assertIn('42 m²', payload['caption'])
        self.assertIn('reply_markup', payload)

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', side_effect=[response(False), response()])
    def test_rejected_photo_falls_back_to_text(self, post, get):
        send([listing()])
        self.assertEqual(post.call_count, 2)
        self.assertTrue(post.call_args.args[0].endswith('/sendMessage'))

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', side_effect=[requests.Timeout('timeout'), response()])
    def test_photo_timeout_falls_back_to_text(self, post, get):
        send([listing()])
        self.assertTrue(post.call_args.args[0].endswith('/sendMessage'))

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', return_value=response())
    def test_missing_photo_sends_text(self, post, get):
        row = listing()
        row.pop('image_url')
        send([row])
        self.assertEqual(post.call_count, 1)
        self.assertTrue(post.call_args.args[0].endswith('/sendMessage'))

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', return_value=response())
    def test_long_caption_keeps_full_text_without_photo(self, post, get):
        row = listing()
        row['details'] = '🏠' * 600
        send([row])
        self.assertTrue(post.call_args.args[0].endswith('/sendMessage'))
        self.assertIn(row['details'], post.call_args.kwargs['json']['text'])

    @patch.dict('os.environ', ENV)
    @patch('monitor.requests.get', return_value=response())
    @patch('monitor.requests.post', side_effect=[response(False), response(False)])
    def test_photo_and_text_failure_raise(self, post, get):
        with self.assertRaises(RuntimeError):
            send([listing()])


if __name__ == '__main__':
    unittest.main()
