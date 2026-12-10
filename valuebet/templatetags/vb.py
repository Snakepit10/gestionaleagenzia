"""Numeri all'italiana per il pannello: virgola, segno meno vero, migliaia col punto."""
from django import template

register = template.Library()


@register.filter
def num(x, d=1):
    if x is None or x == '':
        return '—'
    s = f'{float(x):+,.{int(d)}f}'
    return s.replace(',', '§').replace('.', ',').replace('§', '.').replace('-', '−')


@register.filter
def num0(x, d=2):
    """Senza segno (quote, importi)."""
    if x is None or x == '':
        return '—'
    s = f'{float(x):,.{int(d)}f}'
    return s.replace(',', '§').replace('.', ',').replace('§', '.')


@register.filter
def intero(x):
    if x is None:
        return '—'
    return f'{int(x):,}'.replace(',', '.')


@register.filter
def pct(x, d=1):
    return '—' if x is None else num(x, d) + '%'


@register.filter
def segno(x):
    """Classe CSS per il colore: pos / neg / vuota."""
    if x is None:
        return ''
    return 'pos' if x > 0 else 'neg' if x < 0 else ''


@register.filter
def larghezza(x):
    try:
        return f'{max(0.0, min(float(x), 1.0)) * 100:.0f}'
    except (TypeError, ValueError):
        return '0'


@register.filter
def pct100(x, d=1):
    """Frazione → percentuale (0,042 → +4,2%)."""
    return '—' if x is None else pct(float(x) * 100, d)
