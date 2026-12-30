"""Conti del pannello Valuebet sul magazzino analitico (tabelle valuebet_*).

Regole che valgono ovunque (decise dal titolare il 10/12/2026):
- giocate vere e carta (ordini simulati del backtest) mai insieme;
- live/prematch × singole/multiple mai insieme: ogni conto è di UN gruppo;
- unità: 1 unità = l'importo della giocata (profitto / importo).
"""
from __future__ import annotations

import re

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as tz
from zoneinfo import ZoneInfo

from django.db import models

from .models import Giocata, Istantanea, Ordine, Segnale, Strategia, StrategiaOrdine, Tentativo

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
           'DNB': 'Draw no bet', 'EH': 'Handicap europeo', 'GG': 'Gol/No gol', 'SET_F': 'Handicap set',
           'SET_OU': 'Set totali U/O', '134': 'Set totali U/O', 'multipla': 'Multipla'}
# i servizi di Pinnacle Terminal scrivono il mercato a parole («Total · Over 2.5»): l'ordine conta (il più lungo prima)
MERCATI_TESTO = [('under/over angoli', 'Angoli U/O'), ('1x2 + under/over', '1X2 + U/O'), ('handicap a tre esiti', 'Handicap europeo'),
                 ('esito finale', '1X2'), ('team total', 'Totale squadra'), ('under/over', 'Under/Over'), ('totals', 'Under/Over'),
                 ('total', 'Under/Over'), ('moneyline', 'Testa a testa'), ('spread', 'Handicap'), ('handicap', 'Handicap'),
                 ('doppia chance', 'Doppia chance'), ('draw no bet', 'Draw no bet'), ('gg/ng', 'Gol/No gol')]
ESITI = {'W': 'vinta', 'L': 'persa', 'P': 'rimborsata', 'HW': 'mezza vinta', 'HL': 'mezza persa'}
VINTE, PERSE = {'W', 'HW'}, {'L', 'HL'}
CAMPIONE_GIOCATE, CAMPIONE_PARTITE = 300, 60
FASCE_QUOTA = [(0, 1.5, '<1,5'), (1.5, 1.8, '1,5–1,8'), (1.8, 2.1, '1,8–2,1'), (2.1, 2.6, '2,1–2,6'), (2.6, 3.5, '2,6–3,5'),
               (3.5, 1e9, '≥3,5')]


def nome_sport(s):
    return SPORT.get(s or '', s or '—')


def nome_mercato(m):
    if not m:
        return '—'
    if '\u00b7' in m:
        testa = m.split('\u00b7')[0].strip()
        basso = testa.lower()
        for k, v in MERCATI_TESTO:
            if basso.startswith(k):
                return v + (' 1° tempo' if basso.endswith(' 1t') else '')
        return testa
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
           .values_list('chiave', 'evento', 'sport', 'mercato', 'lega', 'sharp', 'pin_limite', 'pct_surebet',
                        'periodo', 'concessionario', 'quota_sharp', 'pin_nvp', 'calo')}
    ordn = {o[0]: o[1:] for o in Ordine.objects.filter(ordine__in={r['ordine'] for r in righe})
            .values_list('ordine', 'clv_chiusura', 'nvp_chiusura', 'limite_chiusura')}
    for r in righe:
        ev, sp, me, lega, sharp, lim, sb, per, conc, qs_, pnvp, calo = seg.get(r['chiave'], ('', '', '', '', '', None, None, None, '', None, None, None))
        clv, nvp, limc = ordn.get(r['ordine'], (None, None, None))
        r.update(evento=ev or r['chiave'], sport=sp, mercato=me, lega=lega, sharp=sharp, limite=lim, pct_surebet=sb, t_ms=r['piazzata_ms'],
                 periodo=per, concessionario=conc, quota_sharp=qs_, calo=chiave_calo(calo),
                 valore_pin=(r['quota'] / pnvp - 1) * 100 if r['quota'] and pnvp else None,
                 clv=clv, nvp=nvp, limite_chiusura=limc, chiusa=r['unita'] is not None and bool(r['esito']))
    f = filtri or {}
    def scelto(campo, valore):
        sc = f.get(campo)
        if not sc:
            return True
        return valore in sc if isinstance(sc, (list, tuple, set)) else valore == sc
    righe = [r for r in righe if scelto('servizio', r['servizio']) and scelto('strategia', r['strategia'])
             and scelto('sport', r['sport']) and scelto('sharp', r['sharp']) and scelto('lega', r['lega'])
             and scelto('periodo', chiave_periodo(r['periodo'])) and scelto('concessionario', r['concessionario'])
             and scelto('calo', r['calo'])
             and _dentro_n(r['pct_surebet'], f.get('sb_min'), f.get('sb_max'))
             and _dentro_n(r['quota_sharp'], f.get('qs_min'), f.get('qs_max'))
             and _dentro_n(r['valore_pin'], f.get('vp_min'), f.get('vp_max'))
             and _dentro_n(r['limite'], f.get('lim_min'), None)
             and _dentro_n(r['clv'] * 100 if r['clv'] is not None else None, f.get('clv_min'), f.get('clv_max'))]
    if f.get('esito'):
        e = f['esito']
        righe = [r for r in righe if (e == 'attesa' and not r['chiusa']) or r['esito'] == e]
    if f.get('mercato'):
        righe = [r for r in righe if scelto('mercato', nome_mercato(r['mercato']))]
    if f.get('qmin') is not None:
        righe = [r for r in righe if r['quota'] is not None and r['quota'] >= f['qmin']]
    if f.get('qmax') is not None:
        righe = [r for r in righe if r['quota'] is not None and r['quota'] <= f['qmax']]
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


def imbuto(ordini: list[dict], righe) -> list[tuple]:
    """Ordini della strategia → tentati sul conto (anche gli ordini simulati che l'esecutore ha giocato perché la
    strategia era autorizzata) → accettati da Goldbet."""
    tentati = sum(bool(o['tentativi']) or o['giocata'] for o in ordini)
    accettate = max(sum(o['giocata'] for o in ordini), 0)
    base = max(len(ordini), 1)
    return [('Ordini', len(ordini), len(ordini) / base), ('Tentati', tentati, tentati / base),
            ('Accettati', accettate, accettate / base)]


# ---------------------------------------------------------------- matrici (giocate vere e carta, mai insieme)
GIORNI_SETT = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']
FASCE_ORA = ['00–06', '06–12', '12–18', '18–24']
FASCE_CLV = ['< −5%', '−5% / 0', '0 / +5%', '≥ +5%', 'senza CLV']
FASCE_SUREBET = ['< 0,5%', '0,5–1%', '1–2%', '2–4%', '≥ 4%', '—']


def _fascia(v, soglie, nomi):
    if v is None:
        return nomi[-1]
    for s_, n in zip(soglie, nomi):
        if v < s_:
            return n
    return nomi[len(soglie)]


def _servizio(r):
    from .grafici import servizio
    return servizio(r.get('servizio') or '')[0]


def _ms_roma(r):
    return datetime.fromtimestamp((r.get('t_ms') or 0) / 1000, ROMA)


# chiave -> (nome, funzione, ordine fisso o None)
DIMENSIONI = {
    'sport': ('Sport', lambda r: nome_sport(r.get('sport')), None),
    'mercato': ('Mercato', lambda r: nome_mercato(r.get('mercato')), None),
    'quota': ('Fascia di quota', lambda r: fascia_quota(r.get('quota')), [f[2] for f in FASCE_QUOTA] + ['—']),
    'servizio': ('Servizio', _servizio, None),
    'strategia': ('Strategia', lambda r: r.get('strategia') or '—', None),
    'lega': ('Lega', lambda r: r.get('lega') or '—', None),
    'sharp': ('Sharp', lambda r: r.get('sharp') or '—', None),
    'surebet': ('Value al segnale % (BetBurger: surebet)', lambda r: _fascia(r.get('pct_surebet'), [0.5, 1, 2, 4], FASCE_SUREBET), FASCE_SUREBET),
    'clv': ('CLV alla chiusura', lambda r: _fascia(None if r.get('clv') is None else r['clv'] * 100, [-5, 0, 5], FASCE_CLV), FASCE_CLV),
    'ora': ('Ora del giorno', lambda r: FASCE_ORA[_ms_roma(r).hour // 6], FASCE_ORA),
    'giorno': ('Giorno della settimana', lambda r: GIORNI_SETT[_ms_roma(r).weekday()], GIORNI_SETT),
}
DIM_GIOCATE = ['sport', 'mercato', 'quota', 'servizio', 'strategia', 'lega', 'sharp', 'surebet', 'clv']
DIM_CARTA = ['sport', 'mercato', 'quota', 'servizio', 'lega', 'sharp', 'surebet', 'clv']


def dimensione(chiave, ammesse, base):
    return chiave if chiave in ammesse else base


def _cella(v):
    n, u, u2 = v
    return {'n': n, 'unita': u, 'resa': (u / n * 100) if n else None, 'z': (u / math.sqrt(u2)) if u2 > 0 else None}


def _ordina(dim, conta):
    fisso = DIMENSIONI[dim][2]
    if fisso:
        return [k for k in fisso if k in conta]
    return sorted(conta, key=lambda k: -conta[k][0])


def matrice(righe, dr: str, dc: str, max_righe=20, max_col=9) -> dict:
    """Resa (unità / giocate) per ogni coppia di valori di due dimensioni, con i totali. Solo righe chiuse.
    z per cella = Σu / √Σu² (le giocate della cella prese come indipendenti: indicazione, non verdetto)."""
    fr, fc = DIMENSIONI[dr][1], DIMENSIONI[dc][1]
    celle, tr, tc = (defaultdict(lambda: [0, 0.0, 0.0]) for _ in range(3))
    tot = [0, 0.0, 0.0]
    for r in righe:
        if not r.get('chiusa') or r.get('unita') is None:
            continue
        a, b, u = fr(r), fc(r), r['unita']
        for x in (celle[(a, b)], tr[a], tc[b], tot):
            x[0] += 1
            x[1] += u
            x[2] += u * u
    rk, ck = _ordina(dr, tr), _ordina(dc, tc)
    return {'dr': dr, 'dc': dc, 'nome_r': DIMENSIONI[dr][0], 'nome_c': DIMENSIONI[dc][0],
            'colonne': ck[:max_col], 'altre_col': max(len(ck) - max_col, 0), 'altre_righe': max(len(rk) - max_righe, 0),
            'righe': [{'nome': a, 'celle': [_cella(celle.get((a, b), (0, 0.0, 0.0))) for b in ck[:max_col]], 'tot': _cella(tr[a])}
                      for a in rk[:max_righe]],
            'tot_col': [_cella(tc[b]) for b in ck[:max_col]], 'tot': _cella(tot)}


def per_dimensione(righe, dim: str, massimo=15) -> list[dict]:
    """Una riga per valore della dimensione, con il riepilogo delle giocate (vinte, unità, resa, CLV)."""
    f = DIMENSIONI[dim][1]
    gruppi = defaultdict(list)
    for r in righe:
        gruppi[f(r)].append(r)
    conta = {k: [sum(x['chiusa'] for x in v)] for k, v in gruppi.items()}
    return [dict(riepilogo(gruppi[k]), nome=k) for k in _ordina(dim, conta)][:massimo]


def mappa_mercati(righe) -> dict:
    return matrice(righe, 'sport', 'quota')


def campione(righe) -> dict:
    chiuse = [r for r in righe if r['chiusa']]
    partite = len({r['evento'] for r in chiuse})
    clv = sum(r['clv'] is not None for r in chiuse)
    return {'giocate': len(chiuse), 'partite': partite, 'con_clv': clv,
            'g_pct': min(len(chiuse) / CAMPIONE_GIOCATE, 1) * 100, 'p_pct': min(partite / CAMPIONE_PARTITE, 1) * 100,
            'clv_pct': (clv / len(chiuse) * 100) if chiuse else 0}


# ---------------------------------------------------------------- carta (backtest)
CAMPI_O = ('ordine', 'chiave', 'creato_ms', 'importo', 'esito_carta', 'profitto_carta', 'quota_chiesta', 'clv_chiusura')
CAMPI_S = ('chiave', 'modo', 'tipo', 'servizio', 'sport', 'mercato', 'sharp', 'quota_gb', 'pct_surebet', 'edge', 'lega', 'evento',
           'periodo', 'quota_sharp', 'concessionario', 'pin_nvp', 'pin_limite', 'calo', 'calo_pct')


# 12/12/2026, il titolare: «sì, aggiungila» — filtro «dopo un calo di Pinnacle»: '1' sì, '0' partita ferma dell'ascolto
CALO_NOMI = {'1': 'sì, dopo un calo', '0': 'no, partita ferma (ascolto)'}


def chiave_calo(v) -> str:
    return '' if v in (None, '') else str(int(v))


def chiave_periodo(v) -> str:
    """I periodi da 100 in su sono singoli game del tennis (set·game): si scelgono tutti insieme."""
    if v in (None, ''):
        return ''
    return 'game' if int(v) >= 100 else str(int(v))


def nome_periodo(v) -> str:
    """Periodo di BetBurger: 0 partita nei tempi regolamentari, −1/−2 con supplementari, 1-9 tempo/set/quarto."""
    if v in (None, ''):
        return '—'
    if v == 'game':
        return 'singoli game del tennis'
    v = int(v)
    if v == 0:
        return 'partita, tempi regolamentari'
    if v in (-1, -2):
        return 'partita, con supplementari' + (' e rigori' if v == -2 else '')
    if 1 <= v <= 9:
        return f'{v}° periodo (tempo, set o quarto)'
    return f'codice {v}'


def _dentro_n(v, lo, hi) -> bool:
    if lo is None and hi is None:
        return True
    return v is not None and (lo is None or v >= lo) and (hi is None or v <= hi)


def passa_filtri(s: dict, q, clv, f: dict) -> bool:
    """Un ordine (segnale `s`, quota chiesta `q`, CLV di chiusura) rientra nei filtri del pannello? Scelte multiple
    (vuoto = tutti) e intervalli; comune a Backtest e Strategie."""
    def scelto(campo, valore):
        sc = f.get(campo)
        return not sc or valore in sc
    if not (scelto('servizio', s['servizio']) and scelto('sport', s['sport']) and scelto('sharp', s['sharp'])
            and scelto('lega', s['lega']) and scelto('mercato', nome_mercato(s['mercato']))
            and scelto('periodo', chiave_periodo(s['periodo'])) and scelto('concessionario', s['concessionario'])
            and scelto('calo', chiave_calo(s.get('calo'))) and _dentro_n(s.get('calo_pct'), f.get('cp_min'), f.get('cp_max'))):
        return False
    valore = (q / s['pin_nvp'] - 1) * 100 if q and s['pin_nvp'] else None
    clv = clv * 100 if clv is not None else None
    return (_dentro_n(q, f.get('qmin'), f.get('qmax')) and _dentro_n(s['pct_surebet'], f.get('sb_min'), f.get('sb_max'))
            and _dentro_n(s['quota_sharp'], f.get('qs_min'), f.get('qs_max'))
            and _dentro_n(valore, f.get('vp_min'), f.get('vp_max')) and _dentro_n(s['pin_limite'], f.get('lim_min'), None)
            and _dentro_n(clv, f.get('clv_min'), f.get('clv_max')))


DOPO_IL_SEGNALE = ('vp_min', 'vp_max', 'lim_min', 'clv_min', 'clv_max')
CONDIZIONE_MASSIMA = 400            # come regole.condizione_ammessa sul nodo


def _testo_sql(v) -> str:
    v = str(v)
    if any(c in v for c in "'\\;"):
        raise ValueError(f'valore non ammesso in una strategia: {v}')
    return "'" + v + "'"


def condizione_da_filtri(g: str, f: dict) -> tuple[str | None, str | None]:
    """I filtri noti al segnale del Backtest scritti come condizione di strategia (stesse colonne ammesse dal nodo):
    (condizione, None) oppure (None, motivo). Gruppo sempre dentro: modalità e singola/multipla."""
    modo, tipo, _ = GRUPPI[g]
    dopo = [k for k in DOPO_IL_SEGNALE if f.get(k) is not None]
    if dopo:
        return None, 'i filtri in giallo (valore e limite Pinnacle, CLV) si sanno solo dopo il segnale: toglili per metterla in prova'
    parti = [f"s.modo = '{modo}'", f"s.tipo = '{tipo}'"]
    try:
        # senza servizio scelto il nodo conterebbe solo BetBurger (regola dei servizi): si nominano tutti quelli del gruppo,
        # così la strategia conta gli stessi ordini del Backtest
        if not f.get('servizio'):
            tutti = sorted({x for (x,) in Segnale.objects.filter(modo=modo, tipo=tipo).values_list('servizio').distinct() if x})
            if tutti:
                parti.append(f"s.servizio IN ({', '.join(_testo_sql(v) for v in tutti)})")
        for campo in ('servizio', 'sport', 'sharp', 'lega', 'concessionario'):
            if f.get(campo):
                parti.append(f"s.{campo} IN ({', '.join(_testo_sql(v) for v in sorted(set(f[campo])))})")
        if f.get('calo'):
            parti.append(f"s.calo IN ({', '.join(str(int(v)) for v in sorted(set(f['calo'])))})")
        if f.get('mercato'):
            voluti, pezzi = set(f['mercato']), set()
            for (m,) in Segnale.objects.filter(modo=modo).values_list('mercato').distinct():
                if m and nome_mercato(m) in voluti:
                    if '\u00b7' in m:
                        pezzi.add(('LIKE', m.split('\u00b7')[0] + '\u00b7%'))
                    elif '-' in m:
                        pezzi.add(('LIKE', m.split('-')[0] + '-%'))
                    else:
                        pezzi.add(('=', m))
            if not pezzi:
                return None, 'nessun mercato del registro corrisponde alla scelta'
            parti.append('(' + ' OR '.join(f"s.mercato {op} {_testo_sql(v)}" for op, v in sorted(pezzi)) + ')')
        if f.get('periodo'):
            pp = [f"s.periodo >= 100" if v == 'game' else f"s.periodo = {int(v)}" for v in sorted(set(f['periodo']))]
            parti.append('(' + ' OR '.join(pp) + ')')
    except ValueError as e:
        return None, str(e)
    for col, lo, hi in (('o.quota_chiesta', 'qmin', 'qmax'), ('s.pct_surebet', 'sb_min', 'sb_max'), ('s.quota_sharp', 'qs_min', 'qs_max'),
                        ('s.calo_pct', 'cp_min', 'cp_max')):
        if f.get(lo) is not None:
            parti.append(f"{col} >= {f[lo]:g}")
        if f.get(hi) is not None:
            parti.append(f"{col} <= {f[hi]:g}")
    testo = ' AND '.join(parti)
    if len(testo) > CONDIZIONE_MASSIMA:
        return None, f'condizione troppo lunga ({len(testo)} caratteri su {CONDIZIONE_MASSIMA}): scegli meno leghe o mercati'
    return testo, None


def filtrato(f: dict) -> bool:
    return any(bool(v) if isinstance(v, list) else v not in (None, '') for v in f.values())


def ordini_ammessi(g: str, p: Periodo, f: dict) -> set | None:
    """Gli ordini del gruppo e periodo che rientrano nei filtri (None = nessun filtro, valgono tutti)."""
    if not filtrato(f):
        return None
    modo = GRUPPI[g][0]
    qs = Ordine.objects.all()
    if p.dal_ms is not None:
        qs = qs.filter(creato_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        qs = qs.filter(creato_ms__lt=p.al_ms)
    seg = {r[0]: dict(zip(CAMPI_S, r)) for r in Segnale.objects.filter(modo=modo).values_list(*CAMPI_S)}
    fuori = set()
    for o, k, q, clv in qs.values_list('ordine', 'chiave', 'quota_chiesta', 'clv_chiusura'):
        s = seg.get(k)
        if s and passa_filtri(s, q or s['quota_gb'], clv, f):
            fuori.add(str(o))
    return fuori


def direzione(mercato) -> str:
    """Mercato e verso senza la linea: OU-TO (Over) e OU-TU (Under) restano diversi, la linea di BetBurger sta a parte
    (`parametro`); nei mercati scritti a parole («Total · Over 164.5», «Handicap · Roma -1.5») si toglie il numero."""
    m = mercato or ''
    if '·' in m:
        m = re.sub(r'\s*[-+]?\d+(?:[.,]\d+)?(?=\s|$)', '', m).strip()
    return m


def chiave_mercato(evento, mercato, periodo, chiave='') -> tuple:
    """Partita + mercato nello stesso verso (Over 164,5 e Over 165,5 insieme; l'Under è un'altra cosa) + periodo.
    Senza il nome della partita non si unisce niente (la chiave del segnale fa da partita)."""
    return (evento or ('?', chiave), direzione(mercato), chiave_periodo(periodo))


def solo_primi(righe, chiave, quando) -> tuple[list, int]:
    """Un solo ordine per partita, mercato e verso: il primo in ordine di tempo. Gli altri nella stessa direzione su
    linee diverse (Over 164,5, Over 165,5, …) vincono e perdono insieme al primo e gonfierebbero campione e z (il
    titolare, 10/12/2026: «togli le puntate sulle stesse direzioni delle linee 164.5, 165.5»; il lato opposto resta). Ritorna (tenuti, tolti),
    nello stesso ordine in cui sono arrivati."""
    visti, tenuti = set(), set()
    for i, r in sorted(enumerate(righe), key=lambda x: (quando(x[1]) or 0, x[0])):
        k = chiave(r)
        if k not in visti:
            visti.add(k)
            tenuti.add(i)
    return [r for i, r in enumerate(righe) if i in tenuti], len(righe) - len(tenuti)


def carta(g: str, p: Periodo, f: dict, ordini_di: set | None = None, ripetuti=False, tolti: list | None = None) -> list[dict]:
    """Ordini regolati sulla carta del gruppo (simulati e veri, tutti alla quota chiesta e a puntata fissa: mai le giocate
    vere), con i filtri noti al segnale.
    `ordini_di`: solo questi ordini (quelli di una strategia)."""
    modo, tipo, _ = GRUPPI[g]
    qs = Ordine.objects.filter(profitto_carta__isnull=False, esito_carta__in=['W', 'L', 'P', 'HW', 'HL'])
    if ordini_di is not None:
        qs = qs.filter(ordine__in=ordini_di)
    if p.dal_ms is not None:
        qs = qs.filter(creato_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        qs = qs.filter(creato_ms__lt=p.al_ms)
    ordini = [dict(zip(CAMPI_O, r)) for r in qs.order_by('creato_ms').values_list(*CAMPI_O)]
    sq = Segnale.objects.filter(modo=modo)
    seg = {r[0]: dict(zip(CAMPI_S, r)) for r in sq.values_list(*CAMPI_S)}
    out = []
    for o in ordini:
        s = seg.get(o['chiave'])
        if not s or (s['tipo'] or ('multipla' if o['chiave'].startswith('PM|PTM') else 'singola')) != tipo:
            continue
        q = o['quota_chiesta'] or s['quota_gb']
        if not passa_filtri(s, q, o['clv_chiusura'], f):
            continue
        o.update(s, quota=q, unita=o['profitto_carta'] / (o['importo'] or 1), t_ms=o['creato_ms'], chiusa=True, clv=o['clv_chiusura'])
        out.append(o)
    if not ripetuti:
        out, n = solo_primi(out, lambda o: chiave_mercato(o['evento'], o['mercato'], o['periodo'], o['chiave']), lambda o: o['creato_ms'])
        if tolti is not None:
            tolti.append(n)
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
    periodi = sorted({chiave_periodo(x) for x in qs.values_list('periodo', flat=True).distinct() if x is not None},
                     key=lambda v: (2, 0) if v == 'game' else (int(v) > 0, abs(int(v))))
    leghe = [x['lega'] for x in qs.exclude(lega='').values('lega').annotate(n=models.Count('id')).order_by('-n')]
    return {'servizi': distinti('servizio'), 'sport': distinti('sport'), 'sharp': distinti('sharp'),
            'mercati': sorted({nome_mercato(m) for m in distinti('mercato')}), 'leghe': leghe,
            'periodi': [(v, nome_periodo(v)) for v in periodi], 'concessionari': distinti('concessionario'),
            'cali': sorted({chiave_calo(x) for x in qs.values_list('calo', flat=True).distinct() if x is not None}, reverse=True)}


# ---------------------------------------------------------------- tutte le strategie (vere, carta, conto del PC)
def valutazione_pc() -> dict:
    """I numeri delle strategie calcolati dal PC (stima realistica dopo lo scudo, z, verdetto), dall'ultimo stato mandato
    dal pannello di casa. Vuoto se non c'è."""
    import gzip
    import json
    i = Istantanea.objects.filter(nome='stato').first()
    if i is None:
        return {}
    try:
        d = json.loads(gzip.decompress(bytes(i.dati)))
    except (OSError, ValueError):
        return {}
    return {x.get('regola'): x for x in d.get('valutazione') or [] if x.get('regola')}


def alias_strategie(nomi) -> dict:
    """Nome scritto sulla giocata o sul tentativo -> nome nel registro («EV Alpha» -> ag-servizio-ev-alpha)."""
    fuori = {}
    for n in set(nomi):
        st = trova_strategia(n) if n else None
        fuori[n] = st.nome if st else n
    return fuori


def ordini_del_gruppo(g: str, p: Periodo, nomi=None, ripetuti=False, prova=True) -> dict:
    """strategia -> elenco degli ordini (veri e sulla carta) del gruppo e periodo che rientrano nella sua condizione.
    `prova` False: gli ordini di prima della registrazione (backtest)."""
    modo, tipo, _ = GRUPPI[g]
    qs = StrategiaOrdine.objects.filter(prova=prova)
    if nomi is not None:
        qs = qs.filter(strategia__in=nomi)
    per = defaultdict(set)
    for s_, o in qs.values_list('strategia', 'ordine'):
        per[s_].add(o)
    tutti = set().union(*per.values()) if per else set()
    oq = Ordine.objects.filter(ordine__in=tutti)
    if p.dal_ms is not None:
        oq = oq.filter(creato_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        oq = oq.filter(creato_ms__lt=p.al_ms)
    info, nato = {}, {}
    for o in oq.values_list('ordine', 'chiave', 'modalita', 'esito_carta', 'profitto_carta', 'importo', 'creato_ms'):
        info[o[0]], nato[o[0]] = o[:6], o[6]
    seg = {x[0]: x[1:] for x in Segnale.objects.filter(chiave__in={x[1] for x in info.values()})
           .values_list('chiave', 'modo', 'evento', 'mercato', 'periodo')}
    def nel_gruppo(o):
        x = info.get(o)
        if not x or (seg.get(x[1]) or ('',))[0] != modo:
            return False
        return ('multipla' if x[1].startswith('PM|PTM') else 'singola') == tipo
    fuori = {k: [info[o] for o in v if nel_gruppo(o)] for k, v in per.items()}
    if not ripetuti:
        fuori = {k: solo_primi(v, lambda x: chiave_mercato(*seg[x[1]][1:], x[1]), lambda x: nato[x[0]])[0] for k, v in fuori.items()}
    return fuori


def nel_gruppo(g: str, alias: dict | None = None) -> set:
    """Le strategie che appartengono al gruppo (live/prematch × singole/multiple): la condizione non nomina un'altra
    modalità e, su tutto lo storico, hanno almeno un ordine o una giocata vera del gruppo."""
    import re
    modo, tipo, _ = GRUPPI[g]
    tutto = Periodo('tutto', PERIODI['tutto'], None, None)
    con = {k for k, v in ordini_del_gruppo(g, tutto).items() if v} | {k for k, v in ordini_del_gruppo(g, tutto, prova=False).items() if v}
    vere = Giocata.objects.filter(modo=modo, tipo=tipo).values_list('strategia', flat=True).distinct()
    alias = alias if alias is not None else alias_strategie(vere)
    con |= {alias.get(x, x) for x in vere if x}
    # una strategia appena nata non ha ancora ordini da nessuna parte (11/12/2026, il titolare: "l'ultima strategia che
    # hai creato non è visibile"): si mostra in ogni gruppo con la sua modalità, finché i suoi ordini non la collocano
    con_ordini = set(StrategiaOrdine.objects.values_list('strategia', flat=True).distinct())
    con |= set(Strategia.objects.exclude(nome__in=con_ordini | {alias.get(x, x) for x in vere if x})
               .exclude(stato='ritirata').values_list('nome', flat=True))
    fuori = set()
    for nome, cond in Strategia.objects.filter(nome__in=con).values_list('nome', 'condizione'):
        modi = set(re.findall(r"s\.modo\s*=\s*'(LV|PM)'", cond or ''))
        if not modi or modo in modi:
            fuori.add(nome)
    return fuori


def elenco_strategie(g: str, p: Periodo, righe: list[dict], anche_ritirate=False, ammessi: set | None = None,
                     ripetuti=False) -> list[dict]:
    """Tutte le strategie del registro (le ritirate solo se chieste), ognuna con i conti veri del gruppo, i conti sulla
    carta dei suoi ordini e il giudizio del PC. Prima le autorizzate, poi per numero di ordini."""
    qs = Strategia.objects.all() if anche_ritirate else Strategia.objects.exclude(stato='ritirata')
    alias = alias_strategie(r['strategia'] for r in righe)
    vere = defaultdict(list)
    for r in righe:
        vere[alias.get(r['strategia'], r['strategia'])].append(r)
    ordini = ordini_del_gruppo(g, p, ripetuti=ripetuti)
    prima = ordini_del_gruppo(g, p, ripetuti=ripetuti, prova=False)
    dentro = nel_gruppo(g, alias)
    if ammessi is not None:
        ordini = {k: [o for o in v if str(o[0]) in ammessi] for k, v in ordini.items()}
        prima = {k: [o for o in v if str(o[0]) in ammessi] for k, v in prima.items()}
    pc = valutazione_pc()
    fuori = []
    for st in qs:
        if st.nome not in dentro:
            continue
        oo = ordini.get(st.nome, [])
        regolati = [o for o in oo if o[4] is not None and o[3] in ('W', 'L', 'P', 'HW', 'HL')]
        u = sum(o[4] / (o[5] or 1) for o in regolati)
        bt = [o for o in prima.get(st.nome, []) if o[4] is not None and o[3] in ('W', 'L', 'P', 'HW', 'HL')]
        ub = sum(o[4] / (o[5] or 1) for o in bt)
        v = pc.get(st.nome) or {}
        fuori.append({'nome': st.nome, 'titolo': st.titolo or st.nome, 'stato': st.stato, 'autorizzata': bool(st.autorizzata_ms),
                      'importo': st.importo_eur,
                      'condizione': st.condizione, 'genitore': st.genitore, 'registrata': quando(st.registrata_ms),
                      'r': riepilogo(vere.get(st.nome, [])), 'ordini': len(oo), 'veri': sum(o[2] == 'reale' for o in oo),
                      'carta_n': len(regolati), 'carta_u': u, 'carta_resa': (u / len(regolati) * 100) if regolati else None,
                      'bt_n': len(bt), 'bt_u': ub, 'bt_resa': (ub / len(bt) * 100) if bt else None,
                      'pc': v})
    fuori.sort(key=lambda x: (not x['autorizzata'], x['stato'] == 'ritirata', -(x['ordini'] + x['r']['giocate'])))
    return fuori


def ordini_strategia(nome: str, g: str, p: Periodo, ammessi: set | None = None, ripetuti=False, tolti: list | None = None,
                     prova=True, ids: set | None = None) -> list[dict]:
    """Gli ordini (veri e sulla carta) di una strategia nel gruppo e periodo, con partita, mercato, esito sulla carta,
    tentativi e giocata. Dal più recente. `ids`: proprio questi ordini, già scelti."""
    modo, tipo, _ = GRUPPI[g]
    ids = ids if ids is not None else set(StrategiaOrdine.objects.filter(strategia=nome, prova=prova).values_list('ordine', flat=True))
    if ammessi is not None:
        ids &= ammessi
    qs = Ordine.objects.filter(ordine__in=ids)
    if p.dal_ms is not None:
        qs = qs.filter(creato_ms__gte=p.dal_ms)
    if p.al_ms is not None:
        qs = qs.filter(creato_ms__lt=p.al_ms)
    campi = ('ordine', 'chiave', 'modalita', 'stato', 'motivo_chiusura', 'quota_chiesta', 'importo', 'creato_ms', 'esito_carta',
             'profitto_carta', 'clv_chiusura')
    righe = [dict(zip(campi, r)) for r in qs.order_by('-creato_ms').values_list(*campi)]
    seg = {s_[0]: s_[1:] for s_ in Segnale.objects.filter(chiave__in={r['chiave'] for r in righe})
           .values_list('chiave', 'modo', 'evento', 'sport', 'mercato', 'servizio', 'lega', 'sharp', 'pct_surebet', 'periodo')}
    tentati = defaultdict(list)
    ids_o = [r['ordine'] for r in righe]
    for o, e in Tentativo.objects.filter(ordine__in=ids_o).exclude(cliente__endswith='a-secco').values_list('ordine', 'esito'):
        tentati[str(o)].append(e)
    giocate = {str(x) for x in Giocata.objects.filter(ordine__in=ids_o).values_list('ordine', flat=True)}
    fuori = []
    for r in righe:
        s_ = seg.get(r['chiave'])
        if not s_ or s_[0] != modo or ('multipla' if r['chiave'].startswith('PM|PTM') else 'singola') != tipo:
            continue
        _, ev, sp, me, serv, lega, sharp, sb, per = s_
        chiusa = r['profitto_carta'] is not None and r['esito_carta'] in ('W', 'L', 'P', 'HW', 'HL')
        r.update(evento=ev or r['chiave'], sport=sp, mercato=me, servizio=serv, lega=lega, sharp=sharp, pct_surebet=sb,
                 quota=r['quota_chiesta'], t_ms=r['creato_ms'], chiusa=chiusa, clv=r['clv_chiusura'],
                 unita=(r['profitto_carta'] / (r['importo'] or 1)) if chiusa else None,
                 tentativi=tentati.get(str(r['ordine']), []), giocata=str(r['ordine']) in giocate, periodo=per)
        fuori.append(r)
    if not ripetuti:
        fuori, n = solo_primi(fuori, lambda r: chiave_mercato(None if r['evento'] == r['chiave'] else r['evento'], r['mercato'],
                                                              r['periodo'], r['chiave']), lambda r: r['creato_ms'])
        if tolti is not None:
            tolti.append(n)
    return fuori


# ---------------------------------------------------------------- dalla condizione scritta ai filtri (13/12/2026)
# Il titolare: «quando clicco su una strategia devi dirmi quali filtri ci sono impostati; vedo le condizioni scritte a
# caratteri, rendiamolo più user friendly». È il contrario di `condizione_da_filtri`: ciò che non è un filtro del pannello
# resta come «condizione in più», scritta a parole, e passa intatta alla versione nuova.
NOMI_COLONNE = {
    's.limite_pin': 'limite Pinnacle al segnale', 's.min_al_via': 'minuti al via', 's.pin_limite': 'limite Pinnacle (sito)', 'o.caldo': 'momento caldo',
    's.quota_gb': 'quota Goldbet', 'o.quota_chiesta': 'quota', 's.pct_surebet': 'value al segnale %', 's.calo_pct': 'calo Pinnacle (punti)',
    's.quota_sharp': 'quota sharp', 's.calo_prob': 'calo Pinnacle (punti)', 'o.dall_punto_ms': 'ms dall\'ultimo punto',
    'o.punteggio_ml': 'punteggio ML', 'o.punteggio_valore': 'punteggio valore', 'o.punteggio_scende': 'punteggio «scende»',
    'o.var_sharp': 'movimento dello sharp', 'o.caso': 'numero a caso', 's.edge': 'edge', 's.modo': 'modalità', 's.tipo': 'tipo',
    's.servizio': 'servizio', 's.sport': 'sport', 's.sharp': 'sharp', 's.lega': 'lega', 's.mercato': 'mercato', 's.periodo': 'periodo',
}
_INTERVALLI = {'o.quota_chiesta': ('qmin', 'qmax'), 's.quota_gb': ('qmin', 'qmax'), 's.pct_surebet': ('sb_min', 'sb_max'),
               's.quota_sharp': ('qs_min', 'qs_max'), 's.calo_pct': ('cp_min', 'cp_max'), 's.calo_prob': ('cp_min', 'cp_max')}


def _parti_and(cond: str) -> list[str]:
    """La condizione divisa sugli AND di primo livello (fuori da parentesi e virgolette)."""
    parti, prof, dentro, inizio, i, su = [], 0, False, 0, 0, cond.upper()
    while i < len(cond):
        c = cond[i]
        if c == "'":
            dentro = not dentro
        elif not dentro and c == '(':
            prof += 1
        elif not dentro and c == ')':
            prof -= 1
        elif not dentro and prof == 0 and su.startswith(' AND ', i):
            parti.append(cond[inizio:i].strip())
            inizio = i = i + 5
            continue
        i += 1
    parti.append(cond[inizio:].strip())
    return [p for p in parti if p]


def _valori(testo: str) -> list[str]:
    import re
    return re.findall(r"'([^']*)'", testo) or [x.strip() for x in testo.strip('() ').split(',') if x.strip()]


def condizione_a_parole(testo: str) -> str:
    import re
    out = testo
    for col, nome in sorted(NOMI_COLONNE.items(), key=lambda x: -len(x[0])):
        out = out.replace(col, nome)
    out = re.sub(r'\bAND\b', 'e', re.sub(r'\bOR\b', 'oppure', out))
    return out.replace('>=', '≥').replace('<=', '≤').replace("'", '')


def filtri_da_condizione(cond: str | None) -> dict:
    """{'f': filtri del pannello, 'modo', 'tipo', 'resto': [condizioni non traducibili], 'servizio_implicito': bool,
    'stretti': [filtri con < o > invece di ≤ ≥]}."""
    import re
    f = {k: [] for k in ('servizio', 'sport', 'mercato', 'sharp', 'lega', 'periodo', 'concessionario', 'calo')}
    fuori = {'f': f, 'modo': None, 'tipo': None, 'resto': [], 'servizio_implicito': False, 'stretti': []}
    for p in _parti_and(cond or ''):
        m = re.fullmatch(r"s\.(modo|tipo)\s*=\s*'(\w+)'", p)
        if m:
            fuori[m.group(1)] = m.group(2)
            continue
        m = re.fullmatch(r"s\.(servizio|sport|sharp|lega|concessionario|calo)\s*(=|IN)\s*(.+)", p, re.I)
        if m:
            f[m.group(1)] += [str(int(float(v))) if m.group(1) == 'calo' else v for v in _valori(m.group(3))]
            continue
        m = re.fullmatch(r"([so]\.\w+)\s*(>=|<=|>|<)\s*(-?[\d.]+)", p)
        if m and m.group(1) in _INTERVALLI:
            lo, hi = _INTERVALLI[m.group(1)]
            k = lo if m.group(2).startswith('>') else hi
            if f.get(k) is None:
                f[k] = float(m.group(3))
                if len(m.group(2)) == 1:
                    fuori['stretti'].append(k)
                continue
        pezzi = re.findall(r"s\.mercato\s+(=|LIKE)\s+'([^']+)'", p)
        if pezzi and re.fullmatch(r"\(?\s*s\.mercato\s+(=|LIKE)\s+'[^']+'(\s+OR\s+s\.mercato\s+(=|LIKE)\s+'[^']+')*\s*\)?", p, re.I):
            f['mercato'] += sorted({nome_mercato(v.rstrip('%').rstrip('-').rstrip('·') + ('-x' if v.endswith('-%') else '')
                                                 if not v.endswith('·%') else v.rstrip('%')) for _, v in pezzi})
            continue
        per = re.findall(r"s\.periodo\s*(=|>=)\s*(-?\d+)", p)
        if per and re.fullmatch(r"\(?\s*s\.periodo\s*(=|>=)\s*-?\d+(\s+OR\s+s\.periodo\s*(=|>=)\s*-?\d+)*\s*\)?", p, re.I):
            f['periodo'] += ['game' if op == '>=' else str(int(v)) for op, v in per]
            continue
        fuori['resto'].append(p)
    for k in ('qmin', 'qmax', 'sb_min', 'sb_max', 'qs_min', 'qs_max', 'cp_min', 'cp_max'):
        f.setdefault(k, None)
    if not f['servizio']:           # regola del nodo: una strategia che non nomina un servizio conta solo BetBurger
        f['servizio'] = ['betburger']
        fuori['servizio_implicito'] = True
    return fuori


def gruppo_di(modo: str | None, tipo: str | None, base: str) -> str:
    """Il gruppo del pannello per modalità e tipo della condizione; quello che manca si prende dal gruppo aperto."""
    bm, bt, _ = GRUPPI[base]
    for k, (m, t, _) in GRUPPI.items():
        if m == (modo or bm) and t == (tipo or bt):
            return k
    return base
