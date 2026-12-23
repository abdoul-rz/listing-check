import argparse
import json
import os
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from criteria import qualifies
from photos import card_photo, first_photo

URL = 'https://www.inli.fr/locations/offres/paris-departement_d:75'
STATE = Path('state.json')
# Some listing sources include an arrondissement slug before the postal code.
PARIS_SLUG = r'paris-(?:\d{1,2}(?:er|eme|e)-)?(750(?:0[1-9]|1\d|20))'


def scrape(html):
    soup = BeautifulSoup(html, 'html.parser')
    heading = soup.select_one('.sf-results-head h5')
    count = re.search(r'([\d\s\u202f]+)\s+logements?', heading.get_text() if heading else '')
    if not count:
        raise RuntimeError('Cannot verify results count; refusing incomplete snapshot')
    expected = int(re.sub(r'\s', '', count[1]))
    cards = soup.select('.ads-results .featured-item')
    # Fail closed if pagination is introduced instead of silently missing listings.
    if len(cards) != expected:
        raise RuntimeError(f'Expected {expected} listings, got {len(cards)}; check pagination')
    rows = {}
    for card in cards:
        link = card.select_one('a[href]')
        details = card.select_one('.featured-details')
        price = card.select_one('.featured-price')
        if not link or not details or not price:
            raise RuntimeError('Listing structure changed')
        href = link['href']
        # A room rental is not a whole T2+ apartment, even when its description
        # mentions the room count of the shared dwelling. Count its card above,
        # but exclude it before parsing apartment-specific fields.
        if re.fullmatch(rf'/location-chambre-{PARIS_SLUG}/[^/]+/?', href):
            print('Excluded room rental (not a whole apartment)')
            continue
        postal = re.fullmatch(rf'/location-appartement-{PARIS_SLUG}/[^/]+/?', href)
        text = details.get_text(' ', strip=True)
        rooms = re.search(r'(\d+)\s*pièces?', text, re.I)
        if not rooms and re.search(r'\bstudio\b', text, re.I):
            rooms_count = 1
        elif rooms:
            rooms_count = int(rooms[1])
        else:
            raise RuntimeError(f'Unknown room count: {text}')
        rent = re.search(r'([\d\s\u202f]+(?:[,.]\d+)?)\s*€\s*cc\b', price.get_text(' ', strip=True), re.I)
        if not rent or not postal:
            raise RuntimeError(f'Unverified rent or Paris location: {href}')
        amount = Decimal(re.sub(r'\s', '', rent[1]).replace(',', '.'))
        listing_id = href.rstrip('/').split('/')[-1]
        if listing_id in rows:
            raise RuntimeError('Duplicate listing ID')
        rows[listing_id] = dict(id=listing_id, details=text, rooms=rooms_count,
                                rent=str(amount), url=urljoin(URL, href),
                                image_url=card_photo(card, URL))
    return rows



def send(rows):
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '').strip()
    chat_id = os.environ.get('TELEGRAM_CHAT_ID', '').strip()
    if not token:
        raise RuntimeError('TELEGRAM_BOT_TOKEN is empty or unavailable to this workflow')
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
        raise RuntimeError('TELEGRAM_BOT_TOKEN has unexpected formatting; use only the raw BotFather token')
    if not re.fullmatch(r'-?\d+', chat_id):
        raise RuntimeError('TELEGRAM_CHAT_ID must contain only the numeric chat ID')
    try:
        check = requests.get(f'https://api.telegram.org/bot{token}/getMe', timeout=30)
        verified = check.json()
    except (requests.RequestException, ValueError):
        raise RuntimeError('Could not verify Telegram bot; connectivity error') from None
    if not check.ok or not verified.get('ok'):
        raise RuntimeError(
            f'Telegram bot verification failed (HTTP {check.status_code}). '
            'The configured token was not accepted; chat ID has not been used yet.'
        )
    print('Telegram bot authentication verified')
    for row in rows:
        provider = row.get('provider', 'in’li')
        text = (f"🏠 Nouveau logement — {provider}\n\n{row['details']}\n"
                f"💶 {row['rent']} € / mois charges comprises\n{row['url']}")
        if row.get('notice'):
            text += f"\n\n⚠️ {row['notice']}"
        photo = first_photo([row.get('image_url')])
        # Telegram captions have a smaller limit than text messages. Keep the
        # complete alert by using text-only when it does not fit in a caption.
        if photo and len(text.encode('utf-16-le')) // 2 <= 1024:
            try:
                photo_response = requests.post(
                    f'https://api.telegram.org/bot{token}/sendPhoto',
                    json={
                        'chat_id': chat_id, 'photo': photo, 'caption': text,
                        'reply_markup': {'inline_keyboard': [[
                            {'text': '🔗 Voir l’annonce', 'url': row['url']}
                        ]]},
                    }, timeout=30,
                )
                photo_result = photo_response.json()
                if photo_response.ok and isinstance(photo_result, dict) and photo_result.get('ok'):
                    continue
            except (requests.RequestException, ValueError):
                pass
            print('Photo unavailable or rejected; falling back to text alert')
        # Avoid raising HTTP exceptions that could expose the token-bearing URL.
        try:
            response = requests.post(
                f'https://api.telegram.org/bot{token}/sendMessage',
                json={
                    'chat_id': chat_id, 'text': text,
                    'link_preview_options': {'is_disabled': True},
                    'reply_markup': {'inline_keyboard': [[
                        {'text': '🔗 Voir l’annonce', 'url': row['url']}
                    ]]},
                }, timeout=30,
            )
            result = response.json()
            success = response.ok and result.get('ok')
        except (requests.RequestException, ValueError):
            raise RuntimeError('Telegram delivery failed; check connectivity and secrets') from None
        if not success:
            description = str(result.get('description', 'Unknown error')).replace(token, '[REDACTED]')
            raise RuntimeError(f'Telegram rejected message ({response.status_code}): {description}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    response = requests.get(URL, timeout=45)
    response.raise_for_status()
    current = scrape(response.text)
    seen = set(json.loads(STATE.read_text())['ever_seen']) if STATE.exists() else set()
    matches = [r for key, r in current.items() if key not in seen
               and qualifies(r)]
    print(f'{len(current)} listings verified; {len(matches)} new matches')
    if args.dry_run:
        print(json.dumps(matches, ensure_ascii=False, indent=2))
        return
    if matches:
        send(matches)
    temporary = STATE.with_suffix('.tmp')
    temporary.write_text(json.dumps({'ever_seen': sorted(seen | current.keys())}, indent=2) + '\n')
    temporary.replace(STATE)


if __name__ == '__main__':
    main()
