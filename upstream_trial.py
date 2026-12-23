"""Read-only trial of pinned House-Alert scrapers, with no DB or delivery imports.

These adapters have not been validated for complete pagination or current site
markup. Empty output is a review condition, never proof of zero availability.
"""
import asyncio
import math
import re
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from criteria import surface_m2
from photos import first_photo

VENDOR = Path(__file__).parent / 'vendor' / 'house_alert'
AVAILABLE_EXTRA_SLUGS = {
    'gestia', 'pichet', 'citya', 'ca', 'oralia', 'etoile', 'pgi',
    'cattalanjohnson', 'concordia', 'gtf', 'brews', 'dupleix',
    'wizi', 'laforet', 'century21',
}
# Only these additional agencies are active; in’li runs in monitor.py.
EXTRA_SLUGS = {'oralia', 'pgi', 'pichet'}
DETAIL_LIMIT = 10
SOURCE_TIMEOUT = 45


def load_scrapers():
    path = str(VENDOR)
    if path not in sys.path:
        sys.path.insert(0, path)
    # Set constants BEFORE importing agencies that build search URLs at import time.
    from utils import utils as config
    config.MIN_SIZE = 30
    config.MAX_SIZE = None
    config.MAX_PRICE = 1300
    config.MAX_PRICE_PER_SQM = math.inf
    config.EXCLUDED_ARRONDISSEMENTS = set()
    config.MIN_ROOMS = None
    config.MAX_ROOMS = None
    # Trials need metadata, not photo downloads or image-size HEAD probes.
    from utils import http as upstream_http

    async def no_image_downloads(*args, **kwargs):
        return []

    upstream_http.download_images = no_image_downloads
    from agencies import ALL_SCRAPERS
    from agencies import concordia, oralia

    async def unchanged_photo_url(client, url):
        return url

    concordia._resolve_concordia_photo = unchanged_photo_url
    oralia.download_images = no_image_downloads
    return [scraper for scraper in ALL_SCRAPERS if scraper.slug in EXTRA_SLUGS]


def candidate(item, slug):
    """Return a conservative preview and reason. Never makes a delivery decision."""
    try:
        rent = Decimal(str(item.price_eur))
    except Exception:
        return None, 'unknown_rent'
    if not rent.is_finite() or rent <= 0:
        return None, 'unknown_rent'
    if rent >= 1300:
        return None, 'over_budget'
    area = surface_m2({'surface_m2': getattr(item, 'size_m2', None), 'details': item.size})
    if area is None or area <= 30:
        return None, 'surface_not_greater_than_30'
    if item.charges_included is not True:
        return None, 'charges_not_confirmed'
    # Require explicit Paris evidence, not the model's default address="Paris".
    if not (item.arrondissement is not None and 1 <= item.arrondissement <= 20):
        return None, 'paris_location_not_confirmed'
    text = item.raw_text or ''
    if re.search(r'colocation|\bcoloc\b|chambre\s+chez|(?:location|louer)\s+(?:une\s+)?chambre\b', text, re.I):
        return None, 'room_or_shared_housing'
    if not re.search(r'\b(?:appartement|studio|duplex|triplex|loft|maison|[TF][1-9])\b', text, re.I):
        return None, 'whole_dwelling_not_confirmed'
    parsed = urlsplit(item.url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username:
        return None, 'invalid_listing_url'
    return {
        'id': f'{slug}:{item.item_id}', 'provider': item.provider,
        'url': item.url, 'rent': str(rent), 'surface_m2': str(area),
        'details': f'{item.provider} · {item.address} · {item.size}',
        'image_url': first_photo(getattr(item, 'images', []), item.url),
    }, None


async def inspect_source(scraper, client, semaphore):
    async with semaphore:
        started = time.monotonic()
        report = {
            'provider': scraper.provider, 'status': 'trial',
            'coverage_verified': False, 'sends_messages_in_this_job': False,
            'delivery_handled_by': 'notify-extra',
            'warnings': ['Provisional extraction: pagination and listing details still require verification.'],
        }
        try:
            async with asyncio.timeout(SOURCE_TIMEOUT):
                items = await scraper.scrape(client)
                report['listings_found'] = len(items)
                rows, rejected = [], Counter()
                details = 0
                for item in items:
                    try:
                        if item.price_eur and Decimal(str(item.price_eur)) >= 1300:
                            rejected['over_budget'] += 1
                            continue
                        if details >= DETAIL_LIMIT:
                            rejected['detail_safety_limit'] += 1
                            continue
                        details += 1
                        fallback_images = list(getattr(item, 'images', []))
                        enriched = await scraper.enrich(client, item)
                        if enriched is None:
                            rejected['detail_unavailable'] += 1
                            continue
                        if not getattr(enriched, 'images', None):
                            enriched.images = fallback_images
                        row, reason = candidate(enriched, scraper.slug)
                        if row:
                            rows.append(row)
                        else:
                            rejected[reason] += 1
                    except Exception as exc:
                        rejected[f'candidate_error:{type(exc).__name__}'] += 1
                report.update(candidates=rows, rejection_counts=dict(rejected),
                              detail_candidates_attempted=details)
                if not items:
                    report['status'] = 'needs_review'
                    report['warnings'].append('Empty output: may be no stock, changed markup, or blocking.')
                if rejected['detail_safety_limit']:
                    report['warnings'].append('Detail safety limit reached; candidate review is partial.')
        except Exception as exc:
            report.update(status='error', error=f'{type(exc).__name__}: {exc}')
        report['duration_seconds'] = round(time.monotonic() - started, 2)
        return scraper.slug, report


async def run_trials(scrapers=None):
    if scrapers is None:
        scrapers = load_scrapers()
    from utils.http import create_async_client
    semaphore = asyncio.Semaphore(3)
    async with create_async_client(timeout=12) as client:
        pairs = await asyncio.gather(*(
            inspect_source(scraper, client, semaphore) for scraper in scrapers
        ))
    return dict(pairs)


def collect_trials():
    load_scrapers()
    return asyncio.run(run_trials())
