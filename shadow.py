"""Read-only trial: no Telegram calls and no changes to production state.

Only in’li, Oralia, Paris Gestion Immobilier and Pichet are active.
Additional adapters remain provisional. This collector never sends messages;
a separate workflow job delivers candidates.
"""
import json
import os
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests

from monitor import STATE, URL, qualifies, scrape
from sources import SOURCES
from upstream_trial import EXTRA_SLUGS, collect_trials


def notification(row, previously_seen=False):
    amount = f"{Decimal(row['rent']):,.2f}".replace(',', ' ').replace('.', ',')
    title = '🏠 Logement correspondant à vos critères'
    if previously_seen:
        title += ' — déjà observé'
    return {
        'text': (f"{title}\n\n📍 {row['details']}\n"
                 f"💶 {amount} €/mois charges comprises\n"
                 '✅ Paris · plus de 30 m² · tous nombres de pièces · moins de 1 300 €\n'
                 f"Référence : {row['id']}"),
        'reply_markup': {'inline_keyboard': [[
            {'text': '🔗 Voir l’annonce', 'url': row['url']}
        ]]},
    }


def assess(rows, seen):
    # Production ever_seen cannot distinguish notified from previously rejected.
    # Show old matches for review; do not silently migrate them to a new history.
    return {
        'eligible': sum(qualifies(r) for r in rows.values()),
        'new_matches': [notification(r) for key, r in rows.items()
                        if qualifies(r) and key not in seen],
        'previously_seen_matches_for_review': [
            notification(r, previously_seen=True) for key, r in rows.items()
            if qualifies(r) and key in seen
        ],
    }


def source_health(sources):
    errors = sorted(name for name, result in sources.items() if result['status'] == 'error')
    review = sorted(name for name, result in sources.items() if result['status'] == 'needs_review')
    usable = sum(result['status'] in ('ok', 'trial') for result in sources.values())
    status = 'failed' if not usable else 'degraded' if errors or review else 'ok'
    return {'status': status, 'sources_with_errors': errors,
            'sources_needing_review': review, 'usable_sources': usable}


def main():
    started = time.monotonic()
    report = {'mode': 'collection-only', 'delivery_job': 'notify-extra',
              'checked_at': datetime.now(timezone.utc).isoformat(), 'sources': {}}
    try:
        seen = set(json.loads(STATE.read_text())['ever_seen']) if STATE.exists() else set()
        response = requests.get(URL, timeout=45)
        response.raise_for_status()
        rows = scrape(response.text)
        report['sources']['inli'] = {
            'status': 'ok', 'apartments_parsed': len(rows), **assess(rows, seen),
        }
        if not rows:
            report['sources']['inli']['review_warning'] = (
                'No apartments parsed; may be legitimate. Compare with prior runs before alerting.'
            )
    except Exception as exc:
        report['sources']['inli'] = {
            'status': 'error', 'error': f'{type(exc).__name__}: {exc}',
            'proposed_health_message': '⚠️ Vérification in’li en panne : consulter GitHub Actions.',
        }
    # Each source is isolated: a failure does not hide another source's results.
    for name, scraper in SOURCES.items():
        try:
            rows = scraper()
            report['sources'][name] = {
                'status': 'ok', 'apartments_parsed': len(rows), **assess(rows, set()),
                'candidates': [row for row in rows.values() if qualifies(row)],
                'note': 'Delivery and deduplication are handled by the separate notification job.',
            }
        except Exception as exc:
            report['sources'][name] = {
                'status': 'error', 'error': f'{type(exc).__name__}: {exc}',
                'proposed_health_message': f'⚠️ Vérification {name} en panne.',
            }
    try:
        extra_reports = collect_trials()
        for source in extra_reports.values():
            source['notification_previews'] = [notification(row) for row in source.get('candidates', [])]
        report['sources'].update(extra_reports)
    except Exception as exc:
        for slug in EXTRA_SLUGS:
            report['sources'][slug] = {
                'status': 'error', 'error': f'Trial setup failed: {type(exc).__name__}: {exc}',
            }
    report['health'] = source_health(report['sources'])
    report['duration_seconds'] = round(time.monotonic() - started, 2)
    Path('shadow-report.json').write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    health = report['health']
    if health['sources_with_errors']:
        names = ', '.join(health['sources_with_errors'])
        print(f'::warning title=Source outages::Unavailable sources: {names}. Other sources continue; retry next run.')
    if health['sources_needing_review']:
        names = ', '.join(health['sources_needing_review'])
        print(f'::warning title=Sources need review::Empty or unverified output: {names}.')
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary_path:
        lines = ['## Source collection', f"Health: **{health['status']}**", '',
                 '| Source | Status | Candidates |', '|---|---|---:|']
        for name, source in report['sources'].items():
            lines.append(f"| {name} | {source['status']} | {len(source.get('candidates', []))} |")
        lines += ['', 'Telegram delivery runs separately in **Telegram alerts for additional sources**.',
                  'Candidate counts include previously notified listings; the delivery job deduplicates them.']
        with open(summary_path, 'a', encoding='utf-8') as summary:
            summary.write('\n'.join(lines) + '\n')
    if health['status'] == 'failed':
        raise SystemExit(1)


if __name__ == '__main__':
    main()
