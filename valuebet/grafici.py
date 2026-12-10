"""Grafici SVG disegnati dal server (niente librerie nella pagina: si vedono uguali sul telefono e sul computer).

Una sola scala per grafico. Colori fissi per servizio, linee sottili, griglia scura. Solo numeri ed etichette
corte passano nel disegno, e le etichette sono sempre ripulite con escape().
"""
import math
from html import escape

BLU, ARA, VER, GIA, ROS, GRI = '#338ced', '#e76624', '#00a888', '#d28e05', '#eb6263', '#878787'
SERVIZI = {
    'betburger': ('BetBurger', BLU, ''),
    'ev_alpha': ('EV Alpha', ARA, '6 4'),
    'cali': ('Cali', VER, '2 3'),
    'ascolto': ('Ascolto', GIA, '9 3 2 3'),
    'pinnacle': ('Pinnacle Terminal', GRI, '1 3'),
}


def servizio(nome: str) -> tuple:
    return SERVIZI.get(nome or '', (nome or '—', GRI, ''))


def _passo(lo: float, hi: float) -> float:
    passo = 10 ** math.floor(math.log10((hi - lo) / 3 or 1))
    for m in (1, 2, 5, 10):
        if (hi - lo) / (passo * m) <= 4:
            return passo * m
    return passo * 10


def linee(serie, w=720, h=230, zero=True, area=False, etichette=None, fascia=None) -> str:
    """serie: lista di (valori, colore, tratteggio); None = buco. fascia: (sopra, sotto), stessa lunghezza."""
    tutti = [v for s in serie for v in s[0] if v is not None]
    if fascia:
        tutti += [v for v in fascia[0] + fascia[1] if v is not None]
    if not tutti:
        return f'<svg class="graf" viewBox="0 0 {w} {h}"><text x="{w/2}" y="{h/2}" fill="#878787" font-size="12" text-anchor="middle">nessun dato</text></svg>'
    lo, hi = min(tutti + ([0] if zero else [])), max(tutti + ([0] if zero else []))
    pad = (hi - lo) * 0.08 or 1
    lo, hi = lo - pad, hi + pad
    n = max(len(s[0]) for s in serie)
    L, R, T, B = 38, 8, 8, 20
    def X(i): return L + (w - L - R) * i / max(n - 1, 1)
    def Y(v): return T + (h - T - B) * (hi - v) / (hi - lo)
    out = [f'<svg class="graf" viewBox="0 0 {w} {h}" role="img">']
    passo = _passo(lo, hi)
    v = math.ceil(lo / passo) * passo
    while v <= hi:
        y = Y(v)
        out.append(f'<line x1="{L}" x2="{w-R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{"#4a4a4a" if abs(v) < 1e-9 else "#2a2a2a"}"/>')
        txt = f'{v:g}'.replace('-', '−').replace('.', ',')
        out.append(f'<text x="{L-6}" y="{y+3.5:.1f}" fill="#878787" font-size="10" text-anchor="end">{txt}</text>')
        v += passo
    if fascia:
        su, giu = fascia
        p = ' '.join(f'{X(i):.1f},{Y(x):.1f}' for i, x in enumerate(su)) + ' ' + ' '.join(
            f'{X(i):.1f},{Y(x):.1f}' for i, x in reversed(list(enumerate(giu))))
        out.append(f'<polygon points="{p}" fill="#878787" fill-opacity="0.16"/>')
    for vals, col, dash in serie:
        tratti, cur = [], []
        for i, x in enumerate(vals):
            if x is None:
                if cur:
                    tratti.append(cur)
                cur = []
            else:
                cur.append((X(i), Y(x)))
        if cur:
            tratti.append(cur)
        for t in tratti:
            pts = ' '.join(f'{a:.1f},{b:.1f}' for a, b in t)
            if area:
                out.append(f'<polygon points="{t[0][0]:.1f},{Y(0):.1f} {pts} {t[-1][0]:.1f},{Y(0):.1f}" fill="{col}" fill-opacity="0.15"/>')
            d = f' stroke-dasharray="{dash}"' if dash else ''
            out.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round" '
                       f'stroke-linecap="round" vector-effect="non-scaling-stroke"{d}/>')
            if len(t) == 1:
                out.append(f'<circle cx="{t[0][0]:.1f}" cy="{t[0][1]:.1f}" r="3" fill="{col}"/>')
    if etichette and n:
        for i in sorted({0, n // 2, n - 1}):
            anchor = 'start' if i == 0 else 'end' if i == n - 1 else 'middle'
            out.append(f'<text x="{X(i):.1f}" y="{h-5}" fill="#878787" font-size="10" text-anchor="{anchor}">{escape(str(etichette[i]))}</text>')
    out.append('</svg>')
    return ''.join(out)


def calibrazione(punti, w=300, h=200) -> str:
    """punti: (attese %, vinte %, quante). Diagonale = calibrato."""
    L, B, T, R = 30, 24, 8, 8
    if not punti:
        return f'<svg class="graf" viewBox="0 0 {w} {h}"><text x="{w/2}" y="{h/2}" fill="#878787" font-size="12" text-anchor="middle">poche misure</text></svg>'
    lo = max(0, min(min(a, v) for a, v, _ in punti) - 10)
    hi = min(100, max(max(a, v) for a, v, _ in punti) + 10)
    def X(a): return L + (w - L - R) * (a - lo) / (hi - lo or 1)
    def Y(v): return T + (h - T - B) * (hi - v) / (hi - lo or 1)
    out = [f'<svg class="graf" viewBox="0 0 {w} {h}" role="img">',
           f'<line x1="{X(lo):.0f}" y1="{Y(lo):.0f}" x2="{X(hi):.0f}" y2="{Y(hi):.0f}" stroke="#555" stroke-dasharray="4 4"/>']
    for a, v, k in punti:
        r = 4 + min(k, 60) / 12
        out.append(f'<circle cx="{X(a):.1f}" cy="{Y(v):.1f}" r="{r:.1f}" fill="{BLU}" stroke="#1a1a1a" stroke-width="2"><title>{a:.0f}% attese · {v:.0f}% vinte · {k}</title></circle>')
    out.append(f'<text x="{(L + w - R) / 2:.0f}" y="{h-6}" fill="#878787" font-size="10" text-anchor="middle">attese % (dalla NVP)</text>')
    out.append(f'<text x="10" y="{h/2:.0f}" fill="#878787" font-size="10" text-anchor="middle" transform="rotate(-90 10 {h/2:.0f})">vinte %</text></svg>')
    return ''.join(out)


_CLIP = [0]


def unita(valori, giorni=None, w=720, h=250) -> str:
    """Somma delle unità giocata dopo giocata, come il grafico di /unita su Telegram: linea verde sopra lo zero, rossa
    sotto; sull'asse orizzontale il numero della giocata (e il giorno, se dato); segnati il punto più alto e il più basso."""
    if not valori:
        return linee([([], VER, '')], w=w, h=h)
    _CLIP[0] += 1
    k = _CLIP[0]
    serie = [0.0] + list(valori)
    n = len(serie)
    lo, hi = min(serie), max(serie)
    pad = (hi - lo) * 0.1 or 1
    lo, hi = lo - pad, hi + pad
    L, R, T, B = 40, 10, 22, 34
    def X(i): return L + (w - L - R) * i / max(n - 1, 1)
    def Y(v): return T + (h - T - B) * (hi - v) / (hi - lo)
    y0 = Y(0)
    out = [f'<svg class="graf" viewBox="0 0 {w} {h}" role="img">',
           f'<clipPath id="su{k}"><rect x="0" y="0" width="{w}" height="{y0:.1f}"/></clipPath>',
           f'<clipPath id="giu{k}"><rect x="0" y="{y0:.1f}" width="{w}" height="{h}"/></clipPath>']
    passo = _passo(lo, hi)
    v = math.ceil(lo / passo) * passo
    while v <= hi:
        y = Y(v)
        out.append(f'<line x1="{L}" x2="{w-R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{"#5a5a5a" if abs(v) < 1e-9 else "#2a2a2a"}"/>')
        out.append(f'<text x="{L-6}" y="{y+3.5:.1f}" fill="#878787" font-size="10" text-anchor="end">{f"{v:g}".replace("-", "−").replace(".", ",")}</text>')
        v += passo
    pts = ' '.join(f'{X(i):.1f},{Y(x):.1f}' for i, x in enumerate(serie))
    area = f'{X(0):.1f},{y0:.1f} {pts} {X(n-1):.1f},{y0:.1f}'
    for clip, col in ((f'su{k}', '#4cd07d'), (f'giu{k}', '#ff7b7b')):
        out.append(f'<g clip-path="url(#{clip})"><polygon points="{area}" fill="{col}" fill-opacity="0.12"/>'
                   f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round" vector-effect="non-scaling-stroke"/></g>')
    for i, col in ((max(range(n), key=lambda j: serie[j]), '#4cd07d'), (min(range(n), key=lambda j: serie[j]), '#ff7b7b')):
        if i:
            out.append(f'<circle cx="{X(i):.1f}" cy="{Y(serie[i]):.1f}" r="3.5" fill="{col}"/>')
            t = f'{serie[i]:+.1f}'.replace('-', '−').replace('.', ',')
            out.append(f'<text x="{X(i):.1f}" y="{Y(serie[i]) + (-7 if col == "#4cd07d" else 14):.1f}" fill="{col}" font-size="10" '
                       f'text-anchor="{"end" if i > n * 0.85 else "middle"}">{t} (n. {i})</text>')
    passi = sorted({round((n - 1) * f) for f in (0, .25, .5, .75, 1)})
    for i in passi:
        anchor = 'start' if i == 0 else 'end' if i == n - 1 else 'middle'
        out.append(f'<text x="{X(i):.1f}" y="{h-19}" fill="#9c9c9c" font-size="10" text-anchor="{anchor}">{i}</text>')
        if giorni and i:
            out.append(f'<text x="{X(i):.1f}" y="{h-6}" fill="#666" font-size="9" text-anchor="{anchor}">{escape(str(giorni[i-1]))}</text>')
    out.append('</svg>')
    return ''.join(out)
