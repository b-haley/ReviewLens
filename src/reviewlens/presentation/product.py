"""Shared product identifiers and storefront links."""
import re


def display_sku(card):
    sku = getattr(card, 'product_sku', None)
    if isinstance(sku, int) and sku > 0:
        return str(sku)
    value = str(getattr(card.result, 'external_card_id', '') or '')
    match = re.fullmatch(r'(?:dom:pool:wb:|live:sku:)?([0-9]+)', value)
    return match.group(1) if match else ''


def product_link(market, sku):
    if market == 'wb' and sku and sku.isascii() and sku.isdecimal():
        return f'https://www.wildberries.ru/catalog/{sku}/detail.aspx'
    return ''
