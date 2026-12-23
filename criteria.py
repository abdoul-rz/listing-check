"""Shared alert criteria, enforced again immediately before extra-source delivery."""
import re
from decimal import Decimal, InvalidOperation


def surface_m2(row):
    value = row.get('surface_m2')
    if value is None:
        match = re.search(r'(\d+(?:[,.]\d+)?)\s*m\s*(?:²|2\b)', row.get('details', ''), re.I)
        value = match[1] if match else None
    if value is None:
        return None
    try:
        area = Decimal(str(value).replace(',', '.'))
        return area if area.is_finite() and area > 0 else None
    except InvalidOperation:
        return None


def qualifies(row):
    try:
        rent = Decimal(str(row['rent']))
        area = surface_m2(row)
        return rent.is_finite() and 0 < rent < 1300 and area is not None and area > 30
    except (KeyError, InvalidOperation):
        return False
