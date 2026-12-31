"""Carta corretta con l'accettazione di Goldbet, per Strategie e Backtest (30/12/2026, il titolare: «aggiusta i dati di
backtest presenti online e delle strategie sempre online con i dati dell'accettazione che abbiamo definito»).

Il PC di casa stima per ogni ordine dell'Ascolto Pinnacle la probabilità che Goldbet lo accetti e una volta all'ora manda
la fotografia `accettazione`: probabilità per ordine, strategie in cui l'ordine rientrava alla nascita, giudizi e importi
di ogni strategia (gli stessi delle schede Telegram). Qui si rifanno gli stessi conti con i filtri della pagina: ogni
ordine pesa quanto quella probabilità, una selezione conta una volta, l'errore è per partita. Le formule sono quelle di
`vb/valutazione/accettazione.py` nel progetto Valuebet: se cambiano là vanno cambiate qui.

Vale solo per il prematch a singole dell'Ascolto, dal 23/12/2026: altrove non c'è una stima e la carta resta intera.
"""
from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict

from .models import Istantanea, Ordine, Segnale

GRUPPO = 'pm-s'
GIORNO = 86_400_000
PREVISTE_MINIME = 20
VECCHIA_MS = 6 * 3_600_000
NOMI = ('CONFERMATA', 'IN CORSO', 'NON CONFERMATA', 'SFAVOREVOLE')
STILI = ('ok', 'blu', 'of', 'ko')
_ultima: dict = {}


def foto() -> dict | None:
    """L'ultima fotografia arrivata da casa, o None. Si apre una volta sola finché non ne arriva una nuova."""
    chiave = Istantanea.objects.filter(nome='accettazione').values_list('creata_ms', 'ricevuta').first()
    if chiave is None:
        return None
    if _ultima.get('chiave') != chiave:
        try:
            d = json.loads(gzip.decompress(bytes(Istantanea.objects.get(nome='accettazione').dati)))
            d = d if d.get('strategie') and 'ordini' in d and 'soglie' in d else None
        except (OSError, ValueError, AttributeError):
            d = None
        _ultima.update(chiave=chiave, dati=d)
    return _ultima['dati']


def stima(righe) -> dict | None:
    """Media pesata con errore per partita. `righe`: (partita, valore, peso)."""
    righe = [(e, v, p) for e, v, p in righe if v is not None and p > 0]
    peso = sum(p for _, _, p in righe)
    if not peso:
        return None
    media = sum(v * p for _, v, p in righe) / peso
    scarti = defaultdict(float)
    for e, v, p in righe:
        scarti[e] += p * (v - media)
    k = len(scarti)
    errore = math.sqrt(sum(x * x for x in scarti.values()) * k / (k - 1)) / peso if k > 1 else None
    return {'media': media, 'errore': errore, 'z': media / errore if errore else None, 'n': len(righe), 'partite': k}


def una_per_selezione(ordini) -> list[dict]:
    """Una selezione conta una volta: il primo ordine tentato, o il primo; se uno è stato accettato, quello."""
    per: dict = {}
    for o in sorted(ordini, key=lambda o: o['creato_ms']):
        c = per.get(o['chiave'])
        if c is None or (o['tentata'] == 'accettata' and c['tentata'] != 'accettata') or (o['tentata'] and not c['tentata']):
            per[o['chiave']] = o
    return sorted(per.values(), key=lambda o: o['creato_ms'])


def conto(ordini, dal_ms: int, al_ms: int) -> dict:
    """I numeri di un gruppo di ordini nel tratto dal-al. Ogni riga scelta prende `peso` (probabilità × tenuta) e
    `unita_c` (risultato sulla carta per il peso), per curve e tabelle."""
    s = una_per_selezione(ordini)
    giorni = max(1.0, (al_ms - dal_ms) / GIORNO)
    prima = [o for o in s if o['tentata'] and o['p_prima'] is not None]
    previste = sum(o['p_prima'] for o in prima)
    prese = sum(o['tentata'] == 'accettata' for o in prima)
    tenuta = min(1.0, prese / previste) if previste >= PREVISTE_MINIME else 1.0
    for o in s:
        o['peso'] = o['p'] * tenuta
        o['unita_c'] = o['unita'] * o['peso'] if o['chiusa'] else None
    pesata = lambda x: stima((o['partita'], o['clv'], o['p']) for o in x)
    misurati = [o for o in s if o['clv'] is not None]
    meta = misurati[len(misurati) // 2]['creato_ms'] if misurati else 0
    regolati = [o for o in s if o['chiusa']]
    attese, tentate = sum(o['peso'] for o in s), [o for o in s if o['tentata']]
    c, peso = pesata(s), sum(o['peso'] for o in regolati)
    unita = sum(o['unita_c'] for o in regolati) if regolati else None
    mese = None
    if c and c['errore'] and c['partite'] >= 20:              # sotto le 20 partite è troppo presto
        k = 30 * attese / giorni
        mese = {'u': k * c['media'], 'da': k * (c['media'] - 2 * c['errore']), 'a': k * (c['media'] + 2 * c['errore'])}
    return {'righe': s, 'ordini': len(s), 'giorni': giorni, 'tenuta': tenuta, 'attese': attese, 'attese_g': attese / giorni,
            'carta': stima((o['partita'], o['clv'], 1.0) for o in s), 'c': c, 'errore2': 2 * c['errore'] if c and c['errore'] else None,
            'meta1': pesata([o for o in s if o['creato_ms'] < meta]), 'meta2': pesata([o for o in s if o['creato_ms'] >= meta]),
            'regolati': len(regolati), 'unita': unita, 'resa': unita / peso * 100 if peso else None,
            'unita_carta': sum(o['unita'] for o in regolati) if regolati else None,
            'tentate': len(tentate), 'accettate': sum(o['tentata'] == 'accettata' for o in tentate), 'mese': mese}


def verdetto(c: dict, soglie: dict) -> dict:
    """Le soglie del giudizio applicate a un gruppo qualunque (nel Backtest è un'indicazione, non un giudizio)."""
    x = c['c']
    n, p, z = (x['n'], x['partite'], x['z']) if x else (0, 0, None)
    if z is None or n < soglie['ordini'] or p < soglie['partite']:
        # campione dinamico (31/12/2026): prima dei 300 ordini basta un'affidabilità più alta
        ridotto = (z is not None and 'ordini_min' in soglie and soglie['ordini_min'] <= n < soglie['ordini'] and p >= soglie['partite_min'])
        i = 0 if ridotto and z >= soglie['z'] * (soglie['ordini'] / n) ** 0.5 else 1
    else:
        i = 0 if z >= soglie['z'] else 3 if z <= -soglie['z'] else 2
    return {'nome': NOMI[i], 'stile': STILI[i], 'n_pct': min(n / soglie['ordini'], 1) * 100, 'p_pct': min(p / soglie['partite'], 1) * 100,
            'n': n, 'partite': p, 'z': z}


def tratto(f: dict, p, dal_ms: int | None = None, al_ms: int | None = None) -> tuple[int, int]:
    """Il tratto di tempo davvero coperto: tra il periodo scelto, l'inizio delle stime (o la registrazione) e il conto."""
    dal = max(x for x in (f['dal_ms'], dal_ms, p.dal_ms) if x is not None)
    return dal, max(dal, min(x for x in (f['t'], al_ms, p.al_ms) if x is not None))


def ordini(f: dict, p, filtri: dict) -> list[dict]:
    """Gli ordini con una stima, nel periodo e nei filtri, con value e calo di quando l'ordine è nato (il segnale tiene
    quelli dell'ultima rinascita). Servono anche quelli non ancora regolati: la CLV si sa al via."""
    from . import conti
    qs = Ordine.objects.filter(creato_ms__gte=max(f['dal_ms'], p.dal_ms or 0), chiave__startswith='PM|PT')
    if p.al_ms is not None:
        qs = qs.filter(creato_ms__lt=p.al_ms)
    seg = {r[0]: dict(zip(conti.CAMPI_S, r)) for r in
           Segnale.objects.filter(modo='PM', servizio='ascolto', chiave__startswith='PM|PT').values_list(*conti.CAMPI_S)}
    fuori = []
    for r in qs.order_by('creato_ms').values_list(*conti.CAMPI_O):
        o = dict(zip(conti.CAMPI_O, r))
        x, s = f['ordini'].get(o['ordine']), seg.get(o['chiave'])
        if x is None or s is None:
            continue
        o.update(s, pct_surebet=x[4], calo_pct=x[5], calo=x[6])
        q = o['quota_chiesta'] or s['quota_gb']
        clv, resa = x[7], x[8]                                 # di casa: le tabelle del sito sono indietro di una replica
        if not conti.passa_filtri(o, q, clv, filtri):
            continue
        o.update(quota=q, t_ms=o['creato_ms'], clv=clv, chiusa=resa is not None, partita=o['chiave'].split('|')[1],
                 unita=resa,
                 p=x[0], p_prima=x[1], tentata=x[2], nomi=x[3])
        fuori.append(o)
    return fuori


def curva(righe) -> tuple[list[str], list[float], float]:
    """Unità corrette giorno per giorno e calo massimo."""
    from . import conti
    giorni, cum, vals = [], 0.0, []
    chiuse = [o for o in righe if o['chiusa']]
    for o in chiuse:
        cum += o['unita_c']
        d = conti.giorno(o['creato_ms'])
        if giorni and giorni[-1] == d:
            vals[-1] = round(cum, 2)
        else:
            giorni.append(d)
            vals.append(round(cum, 2))
    return giorni, vals, conti.calo_massimo(o['unita_c'] for o in chiuse)


def _cella(oo) -> dict:
    c = stima((o['partita'], o['clv'], o['p']) for o in oo)
    chiuse = [o for o in oo if o['chiusa']]
    return {'n': c['n'] if c else 0, 'resa': c['media'] * 100 if c else None, 'z': c['z'] if c else None,
            'unita': sum(o['unita_c'] for o in chiuse) if chiuse else None}


def matrice(righe, dr: str, dc: str, max_righe=20, max_col=9) -> dict:
    """Come `conti.matrice`, ma in ogni cella la CLV corretta degli ordini misurati (z per partita)."""
    from . import conti
    fr, fc = conti.DIMENSIONI[dr][1], conti.DIMENSIONI[dc][1]
    celle, tr, tc, tutte = defaultdict(list), defaultdict(list), defaultdict(list), []
    for o in righe:
        if o['clv'] is None:
            continue
        a, b = fr(o), fc(o)
        for x in (celle[(a, b)], tr[a], tc[b], tutte):
            x.append(o)
    ordina = lambda dim, d: conti._ordina(dim, {k: (len(v),) for k, v in d.items()})
    rk, ck = ordina(dr, tr), ordina(dc, tc)
    return {'dr': dr, 'dc': dc, 'nome_r': conti.DIMENSIONI[dr][0], 'nome_c': conti.DIMENSIONI[dc][0], 'corretta': True,
            'colonne': ck[:max_col], 'altre_col': max(len(ck) - max_col, 0), 'altre_righe': max(len(rk) - max_righe, 0),
            'righe': [{'nome': a, 'celle': [_cella(celle.get((a, b), [])) for b in ck[:max_col]], 'tot': _cella(tr[a])}
                      for a in rk[:max_righe]],
            'tot_col': [_cella(tc[b]) for b in ck[:max_col]], 'tot': _cella(tutte)}


def per_dimensione(righe, dim: str, massimo=8) -> list[dict]:
    """Una riga per sport o mercato: accettate attese, CLV corretta e z, unità corrette."""
    from . import conti
    d = defaultdict(list)
    for o in righe:
        d[conti.DIMENSIONI[dim][1](o)].append(o)
    fuori = []
    for k, v in sorted(d.items(), key=lambda x: -len(x[1]))[:massimo]:
        chiuse = [o for o in v if o['chiusa']]
        fuori.append({'nome': k, 'n': len(v), 'attese': sum(o['peso'] for o in v), 'c': stima((o['partita'], o['clv'], o['p']) for o in v),
                      'unita': sum(o['unita_c'] for o in chiuse) if chiuse else None})
    return fuori


def scheda(v: dict | None) -> dict | None:
    """Il giudizio di una strategia (o il riepilogo delle confermate) pronto per la pagina, dai conti fatti a casa."""
    if not v:
        return None
    i, c = v.get('giudizio', 0), v.get('corretta')
    mese = None
    if c and c.get('errore') and c['partite'] >= 20:
        k = 30 * v['attese_al_giorno']
        mese = {'u': k * c['media'], 'da': k * (c['media'] - 2 * c['errore']), 'a': k * (c['media'] + 2 * c['errore'])}
    return {**v, 'nome': NOMI[i], 'stile': STILI[i], 'errore2': 2 * c['errore'] if c and c.get('errore') else None, 'mese': mese}


def intestazione(f: dict, adesso_ms: int) -> dict:
    """Quando è stato fatto il conto, da quando partono le stime, e se è fermo da ore."""
    from . import conti
    return {'quando': conti.quando(f['t']), 'dal': conti.quando(f['dal_ms']), 'ferma': adesso_ms - f['t'] > VECCHIA_MS,
            'tentate': f['modello'].get('tentate'), 'accettate': f['modello'].get('accettate'), 'soglie': f['soglie']}
