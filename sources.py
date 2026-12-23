"""Additional sources for read-only trials; no Telegram or production state writes."""
import re
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from photos import card_photo

CDC = ('https://www.cdc-habitat.fr/Recherche/show/cdTypage=Location&order=nb_loyer_total'
       '&pagerGo=&newSearch=true&lbLieu=Paris%3B&cdTypeBien%5B%5D=Appartement'
       '&cdTypeBien%5B%5D=Maison&nbLoyerMin=&nbLoyerMax=&nbSurfaceMin=&nbSurfaceMax=&')
IMMOPOLIS = 'https://www.immopolis.fr/annonces/locations-status/'
PARIS = r'\b(?:750(?:0[1-9]|1\d|20)|75116)\b|\bParis\s+(?:[1-9]|1\d|20)(?:er|e|ème|eme)\b'


def fetch(url):
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    return BeautifulSoup(response.text, 'html.parser')


def money(text):
    match = re.search(r'(\d[\d\s\u202f]*(?:[,.]\d{1,2})?)\s*€', text)
    if not match:
        raise ValueError('Unrecognized monthly rent')
    return str(Decimal(re.sub(r'\s', '', match[1]).replace(',', '.')))


def listing(provider, url, details, rent):
    return dict(id=f'{provider}:{urlsplit(url).path.rstrip("/").split("/")[-1]}',
                provider=provider, url=url, details=f'{provider} · {details}', rent=rent)


def cdc():
    soup = fetch(CDC)
    cards = soup.select('article.residenceCard')
    if not cards:
        raise RuntimeError('CDC: no result cards; cannot distinguish empty results from site change')
    if soup.select('.pagination a'):
        raise RuntimeError('CDC: pagination requires adaptation; refusing partial coverage')
    rows = {}
    for card in cards:
        kind = card.select_one('.type')
        if not kind or kind.get_text(strip=True).lower() != 'appartement':
            continue
        address = card.select_one('.location')
        title = card.select_one('h3')
        link = card.select_one('.description a[href]')
        price = card.select_one('.price')
        if not all((address, title, link, price)):
            raise RuntimeError('CDC: card structure changed')
        location = address.get_text(' ', strip=True)
        if not re.search(PARIS, location, re.I):
            continue
        rent = money(price.get_text(' ', strip=True))
        # Only enrich budget candidates, and verify CC on the individual detail page.
        if Decimal(rent) >= 1300:
            continue
        url = urljoin(CDC, link['href'])
        if urlsplit(url).hostname != 'www.cdc-habitat.fr':
            raise RuntimeError('CDC: unexpected detail host')
        detail = fetch(url)
        modal = detail.select_one('#aProposPrixModal')
        verified = None
        if modal:
            for block in modal.select('.flex'):
                if 'Loyer charges comprises' in block.get_text(' ', strip=True):
                    verified = money(block.get_text(' ', strip=True))
                    break
        if verified is None:
            raise RuntimeError('CDC: cannot verify charges-inclusive rent')
        row = listing('CDC Habitat', url, f'{location} · {title.get_text(" ", strip=True)}', verified)
        row['image_url'] = card_photo(card, url)
        rows[row['id']] = row
    return rows


def immopolis():
    rows, visited = {}, set()
    url = IMMOPOLIS
    while url:
        if url in visited or len(visited) >= 20:
            raise RuntimeError('Immopolis: pagination loop or safety limit')
        visited.add(url)
        soup = fetch(url)
        cards = soup.select('.list_annonce_single')
        if not cards:
            raise RuntimeError('Immopolis: no cards; results need manual verification')
        for card in cards:
            desc = card.select_one('.list-annonce-desc')
            price = card.select_one('.list-annonce-prix')
            link = card.select_one('a[href*="/annonce/"]')
            if not all((desc, price, link)):
                raise RuntimeError('Immopolis: card structure changed')
            text = desc.get_text(' ', strip=True)
            if not re.search(r'Location\s+Appartement', text, re.I):
                continue
            if re.search(r'colocation|chambre\s+chez|bail\s+commercial', text, re.I):
                continue
            if not re.search(PARIS, text, re.I):
                continue
            raw = price.get_text(' ', strip=True)
            if not re.search(r'C\.?\s*C\.?|charges\s+comprises', raw, re.I):
                raise RuntimeError('Immopolis: charges-inclusive rent not confirmed')
            detail_url = urljoin(url, link['href'])
            if urlsplit(detail_url).hostname != 'www.immopolis.fr':
                raise RuntimeError('Immopolis: unexpected listing host')
            row = listing('Immopolis', detail_url, text, money(raw))
            row['image_url'] = card_photo(card, detail_url)
            rows[row['id']] = row
        next_link = soup.select_one('a.next.page-numbers, a[rel="next"]')
        url = urljoin(url, next_link['href']) if next_link else None
        if url and urlsplit(url).hostname != 'www.immopolis.fr':
            raise RuntimeError('Immopolis: unexpected pagination host')
    return rows


# Paused: retain adapters so they can be restored without losing their code.
AVAILABLE_SOURCES = {'cdc': cdc, 'immopolis': immopolis}
SOURCES = {}
