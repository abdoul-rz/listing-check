"""Send extra-source candidates from the current run's report, never in'li duplicates.

History is checkpointed after each accepted Telegram send. The workflow saves it
also on partial failure. Telegram acceptance followed by a failed Git push can
still lead to duplicate delivery on retry (no exactly-once API available).
"""
import json
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from monitor import send
from criteria import qualifies

HISTORY = Path('telegram-history.json')
REPORT = Path('shadow-report.json')


def valid_candidate(row):
    if not isinstance(row, dict):
        return False
    if not all(isinstance(row.get(k), str) and row[k].strip()
               for k in ('id', 'details', 'rent', 'url')):
        return False
    try:
        rent = Decimal(row['rent'])
        url = urlsplit(row['url'])
        return (rent.is_finite() and qualifies(row)
                and url.scheme == 'https' and bool(url.hostname) and not url.username
                and len(row['details']) < 2000 and len(row['url']) < 1000)
    except (InvalidOperation, ValueError):
        return False


def save_history(notified):
    temporary = HISTORY.with_suffix('.tmp')
    temporary.write_text(json.dumps({'notified': sorted(notified)}, indent=2) + '\n')
    temporary.replace(HISTORY)


def deliver(report, notified, sender=send, checkpoint=save_history, pause=time.sleep):
    failures = 0
    sent = 0
    for source, result in report['sources'].items():
        # Production monitor owns in'li and its existing history.
        if source == 'inli' or result.get('status') not in ('ok', 'trial'):
            continue
        for row in result.get('candidates', []):
            if not valid_candidate(row):
                failures += 1
                print(f'{source}: invalid candidate rejected')
                continue
            key = f"{source}:{row['id']}"
            if key in notified:
                continue
            outgoing = dict(row)
            if result.get('coverage_verified') is not True:
                outgoing['notice'] = (
                    'Nouvelle source en validation : vérifier la disponibilité, '
                    'le loyer charges comprises et les conditions sur l’annonce.'
                )
            try:
                sender([outgoing])
            except Exception as exc:
                failures += 1
                # Do not log exception details that might contain credentials.
                print(f'{source}: delivery failed ({type(exc).__name__}); will retry')
            else:
                notified.add(key)
                # A checkpoint failure must stop delivery to avoid losing more history.
                checkpoint(notified)
                sent += 1
                print(f'{source}: Telegram accepted listing alert')
            pause(1.1)  # Stay below Telegram's approximate per-chat message rate.
    return sent, failures


def main():
    report = json.loads(REPORT.read_text())
    checked = datetime.fromisoformat(report['checked_at'])
    age = (datetime.now(timezone.utc) - checked).total_seconds()
    if not 0 <= age <= 3600:
        raise RuntimeError('Refusing to send a stale or future-dated report')
    state = json.loads(HISTORY.read_text()) if HISTORY.exists() else {'notified': []}
    if not isinstance(state.get('notified'), list) or not all(isinstance(k, str) for k in state['notified']):
        raise RuntimeError('Invalid notification history; refusing to reset it')
    notified = set(state['notified'])
    sent, failures = deliver(report, notified)
    save_history(notified)
    print(f'Extra sources: {sent} sent, {failures} failed')
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
