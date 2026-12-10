"""Conti del pannello Valuebet sul magazzino analitico (tabelle valuebet_*).

Regole che valgono ovunque (decise dal titolare il 10/12/2026):
- giocate vere e carta (ordini simulati del backtest) mai insieme;
- live/prematch × singole/multiple mai insieme: ogni conto è di UN gruppo;
- unità: 1 unità = l'importo della giocata (profitto / importo).
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as tz
from zoneinfo import ZoneInfo

from .models import Giocata, Ordine, Segnale, Strategia, Tentativo

ROMA = ZoneInfo('Europe/Rome')
GRUPPI = {
    'lv-s': ('LV', 'singola', 'Live · singole'),
    'lv-m': ('LV', 'multipla', 'Live · multiple'),
    'pm-s': ('PM', 'singola', 'Prematch · singole'),
    'pm-m': ('PM', 'multipla', 'Prematch · multiple'),
}
GRUPPO_BASE = 'pm-s'
PERIODI = {'oggi': 'Oggi', 'ieri': 'Ieri', '7': '7 giorni', '30': '30 giorni', 'mese': 'Questo mese', 'tutto': 'Tutto'}
SPORT = {'CAL': 'Calcio', 'BAS': 'Basket', 'TEN': 'Tennis', 'VOL': 'Pallavolo', 'HOC': 'Hockey', 'FTA': 'Football americano'}
MERCATI = {'OU': 'Under/Over', 'F': 'Handicap', 'ML': 'Testa a testa', '1X2': '1X2', 'DC': 'Doppia chance',
           'DNB': 'Draw no bet', 'EH': 'Handicap europeo', 'GG': 'Gol/No gol'}
ESITI = {'W': 'vinta', 'L': 'persa', 'P': 'rimborsata', 'HW': 'mezza vinta', 'HL': 'mezza persa'}
VINTE, PERSE = {'W', 'HW'}, {'L', 'HL'}
CAMPIONE_GIOCATE, CAMPIONE_PARTITE = 300, 60
FASCE_QUOTA = [(0, 1.6, '<1,6'), (1.6, 2.0, '1,6–2'), (2.0, 3.0, '2–3'), (3.0, 1e9, '>3')]


def nome_sport(s):
    return SPORT.get(s or '', s or '—')


def nome_mercato(m):
    if not m:
        return '—'
    testa = m.split('-')[0]
    return MERCATI.get(testa, testa)


def fascia_quota(q):
    for lo, hi, nome in FASCE_QUOTA:
        if q is not None and lo <= q < hi:
            return nome
    return '—'


def gruppo(chiave: str | None) -> str:
    return chiave if chiave in GRUPPI else GRUPPO_BASE


# ---------------------------------------------------------------- periodo
@dataclass
class Periodo:
    chiave: str
    etichetta: str
    dal_ms: int | None
    al_ms: int | None
    da: str = ''
    a: str = ''


def _ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def periodo(get, base='30', adesso: datetime | None = None) -> Periodo:
    adesso = (adesso or datetime.now(tz.utc)).astimezone(ROMA)
    oggi = adesso.replace(hour=0, minute=0, second=0, microsecond=0)
    da, a = (get.get('da') or '').strip(), (get.get('a') or '').strip()
    if da or a:
        try:
            d0 = datetime.strptime(da, '%Y-%m-%d').replace(tzinfo=ROMA) if da else None
            d1 = datetime.strptime(a, '%Y-%m-%d').replace(tzinfo=ROMA) + timedelta(days=1) if a else None
            et = f"{d0.strftime('%d/%m') if d0 else '…'} – {(d1 - timedelta(days=1)).strftime('%d/%m') if d1 else 'oggi'}"
            return Periodo('date', et, _ms(d0) if d0 else None, _ms(d1) if d1 else None, da, a)
        except ValueError:
            pass
    k = get.get('p') or base
    if k not in PERIODI:
        k = base
    if k == 'oggi':
        return Periodo(k, PERIODI[k], _ms(oggi), None)
    if k == 'ieri':
        return Periodo(k, PERIODI[k], _ms(oggi - timedelta(days=1)), _ms(oggi))
    if k in ('7', '30'):
        return Periodo(k, PERIODI[k], _ms(oggi - timedelta(days=int(k) - 1)), None)
    if k == 'mese':
        return Periodo(k, PERIODI[k], _ms(oggi.replace(day=1)), None)
    return Periodo('tutto', PERIODI['tutto'], None, None)


def _dentro(ms, p: Periodo) -> bool:
    return (p.dal_ms is None or ms >= p.dal_ms) and (p.al_ms is None or ms < p.al_ms)


def giorno(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, ROMA).strftime('%d/%m')


def quando(ms: int | None) -> str:
    return datetime.fromtimestamp(ms / 1000, ROMA).strftime('%d/%m %H:%M') if ms else '—'


# ---------------------------------------------------------------- giocate vere
CAMPI_G = ('giocata', 'ordine', 'chiave', 'servizio', 'tipo', 'modo', 'strategia', 'quota', 'importo', 'piazzata_ms',
           'esito', 'profitto', 'unita')


def giocate(g: str, p: Periodo, filtri: dict | None = None) -> list[dict]:
    """Le giocate vere del gruppo nel periodo, con partita, sport, mercato (dal segnale) e CLV di chiusura (dall'ordine).
    Ordinate dalla più vecchia."""
    modo, tipo, _ = GRUPPI[g]
    qs = Giocata.objects.filter(modo=modo, tipo=tipo)
    if p.dal_ms is not None:
        qs = qs.filter(piazzata_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        qs = qs.filter(piazzata_ms__lt=p.al_ms)
    righe = [dict(zip(CAMPI_G, r)) for r in qs.order_by('piazzata_ms').values_list(*CAMPI_G)]
    seg = {s[0]: s[1:] for s in Segnale.objects.filter(chiave__in={r['chiave'] for r in righe})
           .values_list('chiave', 'evento', 'sport', 'mercato', 'lega', 'sharp', 'pin_limite')}
    ordn = {o[0]: o[1:] for o in Ordine.objects.filter(ordine__in={r['ordine'] for r in righe})
            .values_list('ordine', 'clv_chiusura', 'nvp_chiusura', 'limite_chiusura')}
    for r in righe:
        ev, sp, me, lega, sharp, lim = seg.get(r['chiave'], ('', '', '', '', '', None))
        clv, nvp, limc = ordn.get(r['ordine'], (None, None, None))
        r.update(evento=ev or r['chiave'], sport=sp, mercato=me, lega=lega, sharp=sharp, limite=lim,
                 clv=clv, nvp=nvp, limite_chiusura=limc, chiusa=r['unita'] is not None and bool(r['esito']))
    f = filtri or {}
    if f.get('servizio'):
        righe = [r for r in righe if r['servizio'] == f['servizio']]
    if f.get('strategia'):
        righe = [r for r in righe if r['strategia'] == f['strategia']]
    if f.get('sport'):
        righe = [r for r in righe if r['sport'] == f['sport']]
    if f.get('esito'):
        e = f['esito']
        righe = [r for r in righe if (e == 'attesa' and not r['chiusa']) or r['esito'] == e]
    if f.get('cerca'):
        c = f['cerca'].lower()
        righe = [r for r in righe if c in (r['evento'] or '').lower()]
    return righe


def calo_massimo(valori) -> float:
    picco = tot = calo = 0.0
    for v in valori:
        tot += v
        picco = max(picco, tot)
        calo = min(calo, tot - picco)
    return calo


def riepilogo(righe: list[dict]) -> dict:
    chiuse = [r for r in righe if r['chiusa']]
    u = sum(r['unita'] for r in chiuse)
    clv = [r['clv'] for r in chiuse if r['clv'] is not None]
    return {
        'giocate': len(righe), 'chiuse': len(chiuse),
        'vinte': sum(r['esito'] in VINTE for r in chiuse), 'perse': sum(r['esito'] in PERSE for r in chiuse),
        'rimborsate': sum(r['esito'] == 'P' for r in chiuse), 'attesa': len(righe) - len(chiuse),
        'unita': u, 'resa': (u / len(chiuse) * 100) if chiuse else None,
        'clv': (statistics.fmean(clv) * 100) if clv else None, 'clv_n': len(clv),
        'calo': calo_massimo(r['unita'] for r in chiuse),
        'quota_media': statistics.fmean(r['quota'] for r in chiuse if r['quota']) if chiuse else None,
    }


def per_chiave(righe, chiave) -> list[dict]:
    gruppi = defaultdict(list)
    for r in righe:
        gruppi[r[chiave] or ''].append(r)
    out = [dict(riepilogo(v), nome=k) for k, v in gruppi.items()]
    return sorted(out, key=lambda x: -x['chiuse'])


def curve_per_servizio(righe) -> tuple[list[str], dict]:
    """Unità sommate giorno per giorno per servizio (ultimo valore del giorno, portato avanti)."""
    chiuse = [r for r in righe if r['chiusa']]
    giorni, per = [], defaultdict(dict)
    cum = defaultdict(float)
    for r in chiuse:
        d = giorno(r['piazzata_ms'])
        if not giorni or giorni[-1] != d:
            giorni.append(d)
        cum[r['servizio']] += r['unita']
        per[r['servizio']][d] = round(cum[r['servizio']], 2)
    serie = {}
    for s, valori in per.items():
        ultimo, vals, iniziato = None, [], False
        for d in giorni:
            if d in valori:
                ultimo, iniziato = valori[d], True
            vals.append(ultimo if iniziato else None)
        serie[s] = vals
    return giorni, serie


def calo_per_giorno(giorni, serie) -> list[float]:
    picco, out = 0.0, []
    for i in range(len(giorni)):
        t = sum((v[i] or 0) for v in serie.values())
        picco = max(picco, t)
        out.append(round(t - picco, 2))
    return out


# ---------------------------------------------------------------- strategie
def strategie_del_gruppo(righe) -> list[dict]:
    out = []
    for x in per_chiave(righe, 'strategia'):
        st = trova_strategia(x['nome'])
        out.append(dict(x, titolo=(st.titolo if st else '') or '', autorizzata=bool(st and st.autorizzata_ms),
                        stato=st.stato if st else '', registro=st.nome if st else ''))
    return out


def trova_strategia(nome: str):
    """La riga di `ipotesi` di una strategia scritta sulla giocata: per nome, o per titolo (i servizi scrivono
    «EV Alpha», «Cali Pinnacle», «Ascolto Pinnacle»: in registro «EV Alpha · tutto», «Cali Pinnacle Terminal · tutto»)."""
    st = Strategia.objects.filter(nome=nome).first()
    if st or not nome:
        return st
    for x in Strategia.objects.filter(nome__startswith='ag-servizio-'):
        testa = (x.titolo or '').split(' · ')[0]
        if testa and (testa == nome or testa.startswith(nome) or nome.startswith(testa.split(' ')[0] + ' ') and testa.split(' ')[0] == nome.split(' ')[0]):
            return x
    return None


def fascia_fortuna(righe) -> dict:
    """Unità vere contro quanto ci si aspetta dal CLV medio, con la fascia ±2σ calcolata con le quote vere."""
    chiuse = [r for r in righe if r['chiusa']]
    clv = [r['clv'] for r in chiuse if r['clv'] is not None]
    m = statistics.fmean(clv) if clv else 0.0
    cur, att, su, giu = [], [], [], []
    tot = var = 0.0
    for i, r in enumerate(chiuse):
        tot += r['unita']
        var += max((r['quota'] or 2) - 1, 0.05)
        cur.append(round(tot, 2))
        e = m * (i + 1)
        att.append(round(e, 2))
        su.append(round(e + 2 * math.sqrt(var), 2))
        giu.append(round(e - 2 * math.sqrt(var), 2))
    dentro = bool(cur) and giu[-1] <= cur[-1] <= su[-1]
    return {'cur': cur, 'att': att, 'su': su, 'giu': giu, 'clv_medio': m * 100 if clv else None, 'dentro': dentro}


def calibrazione(righe) -> list[tuple]:
    """Vinte contro attese per fascia di probabilità della NVP di chiusura (solo giocate misurate, 10 punti per fascia)."""
    fasce = defaultdict(lambda: [0, 0.0, 0.0])
    for r in righe:
        if r['chiusa'] and r['nvp'] and r['esito'] in VINTE | PERSE:
            p = 1 / r['nvp']
            k = min(int(p * 10), 9)
            f = fasce[k]
            f[0] += 1
            f[1] += p
            f[2] += r['esito'] in VINTE
    return [(f[1] / f[0] * 100, f[2] / f[0] * 100, f[0]) for _, f in sorted(fasce.items()) if f[0] >= 5]


def imbuto(nome: str, righe) -> list[tuple]:
    ordini = Ordine.objects.filter(strategia_autorizzata=nome, modalita='reale').count()
    tentati = Tentativo.objects.filter(strategia=nome).exclude(cliente__endswith='a-secco').values('ordine').distinct().count()
    accettate = len(righe)
    base = max(ordini, tentati, accettate, 1)
    passi = [('Ordini veri', ordini), ('Tentati', tentati), ('Accettati', accettate)]
    return [(n, v, v / base) for n, v in passi if v or n == 'Accettati']


def mappa_mercati(righe) -> dict:
    celle = defaultdict(lambda: [0, 0.0])
    for r in righe:
        if r['chiusa']:
            c = celle[(r['sport'], fascia_quota(r['quota']))]
            c[0] += 1
            c[1] += r['unita']
    sport = sorted({s for s, _ in celle}, key=lambda s: -sum(v[0] for (x, _), v in celle.items() if x == s))
    fasce = [f[2] for f in FASCE_QUOTA]
    righe_out = []
    for s in sport:
        cs = []
        for f in fasce:
            n, u = celle.get((s, f), (0, 0.0))
            cs.append({'n': n, 'resa': (u / n * 100) if n else None})
        righe_out.append({'sport': nome_sport(s), 'celle': cs})
    return {'fasce': fasce, 'righe': righe_out}


def campione(righe) -> dict:
    chiuse = [r for r in righe if r['chiusa']]
    partite = len({r['evento'] for r in chiuse})
    clv = sum(r['clv'] is not None for r in chiuse)
    return {'giocate': len(chiuse), 'partite': partite, 'con_clv': clv,
            'g_pct': min(len(chiuse) / CAMPIONE_GIOCATE, 1) * 100, 'p_pct': min(partite / CAMPIONE_PARTITE, 1) * 100,
            'clv_pct': (clv / len(chiuse) * 100) if chiuse else 0}


# ---------------------------------------------------------------- carta (backtest)
CAMPI_O = ('ordine', 'chiave', 'creato_ms', 'importo', 'esito_carta', 'profitto_carta', 'quota_chiesta', 'clv_chiusura')
CAMPI_S = ('chiave', 'modo', 'tipo', 'servizio', 'sport', 'mercato', 'sharp', 'quota_gb', 'pct_surebet', 'edge')


def carta(g: str, p: Periodo, f: dict) -> list[dict]:
    """Ordini simulati regolati del gruppo (solo carta, mai le giocate vere), con i filtri noti al segnale."""
    modo, tipo, _ = GRUPPI[g]
    qs = Ordine.objects.filter(modalita='simulazione', profitto_carta__isnull=False, esito_carta__in=['W', 'L', 'P', 'HW', 'HL'])
    if p.dal_ms is not None:
        qs = qs.filter(creato_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        qs = qs.filter(creato_ms__lt=p.al_ms)
    ordini = [dict(zip(CAMPI_O, r)) for r in qs.order_by('creato_ms').values_list(*CAMPI_O)]
    sq = Segnale.objects.filter(modo=modo)
    seg = {r[0]: dict(zip(CAMPI_S, r)) for r in sq.values_list(*CAMPI_S)}
    out = []
    qmin, qmax = f.get('qmin'), f.get('qmax')
    for o in ordini:
        s = seg.get(o['chiave'])
        if not s or (s['tipo'] or ('multipla' if o['chiave'].startswith('PM|PTM') else 'singola')) != tipo:
            continue
        if f.get('servizio') and s['servizio'] != f['servizio']:
            continue
        if f.get('sport') and s['sport'] != f['sport']:
            continue
        if f.get('mercato') and nome_mercato(s['mercato']) != f['mercato']:
            continue
        if f.get('sharp') and s['sharp'] != f['sharp']:
            continue
        q = o['quota_chiesta'] or s['quota_gb']
        if qmin is not None and (q is None or q < qmin):
            continue
        if qmax is not None and (q is None or q > qmax):
            continue
        t = datetime.fromtimestamp(o['creato_ms'] / 1000, ROMA)
        if f.get('ora_da') is not None and t.hour < f['ora_da']:
            continue
        if f.get('ora_a') is not None and t.hour > f['ora_a']:
            continue
        if f.get('giorni') and t.weekday() not in f['giorni']:
            continue
        o.update(s, quota=q, unita=o['profitto_carta'] / (o['importo'] or 1))
        out.append(o)
    return out


def conti_carta(ordini: list[dict]) -> dict:
    n = len(ordini)
    u = sum(o['unita'] for o in ordini)
    meta = n // 2
    def resa(xs): return (sum(o['unita'] for o in xs) / len(xs) * 100) if xs else None
    giorni, cum, curva = [], 0.0, []
    for o in ordini:
        cum += o['unita']
        d = giorno(o['creato_ms'])
        if giorni and giorni[-1] == d:
            curva[-1] = round(cum, 2)
        else:
            giorni.append(d)
            curva.append(round(cum, 2))
    per_sport = defaultdict(list)
    per_mercato = defaultdict(list)
    for o in ordini:
        per_sport[o['sport']].append(o)
        per_mercato[nome_mercato(o['mercato'])].append(o)
    def tabella(d): return sorted(({'nome': k, 'n': len(v), 'unita': sum(x['unita'] for x in v), 'resa': resa(v)} for k, v in d.items()), key=lambda x: -x['n'])
    return {'n': n, 'unita': u, 'resa': resa(ordini), 'prima': resa(ordini[:meta]), 'seconda': resa(ordini[meta:]),
            'giorni': giorni, 'curva': curva, 'calo': calo_massimo(o['unita'] for o in ordini),
            'sport': [dict(x, nome=nome_sport(x['nome'])) for x in tabella(per_sport)], 'mercati': tabella(per_mercato)[:8]}


def scelte_carta(g: str) -> dict:
    modo = GRUPPI[g][0]
    qs = Segnale.objects.filter(modo=modo)
    def distinti(campo): return sorted(x for x in qs.values_list(campo, flat=True).distinct() if x)
    return {'servizi': distinti('servizio'), 'sport': distinti('sport'), 'sharp': distinti('sharp'),
            'mercati': sorted({nome_mercato(m) for m in distinti('mercato')})}
