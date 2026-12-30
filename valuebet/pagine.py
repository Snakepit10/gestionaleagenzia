"""Pannello Valuebet sul sito (intervento 5): Giocate, Strategie, Backtest, Comandi, Sistema.

Legge il magazzino analitico. Ogni pagina sta in UN gruppo (live/prematch × singole/multiple) e in UN mondo
(giocate vere oppure carta del backtest): i numeri non si sommano mai tra gruppi o tra vero e carta.
"""
from urllib.parse import urlencode

import gzip
import json

from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods

from . import accettazione as acc
from . import comandi as cmd
from . import conti, grafici, totp
from . import mappatura as mappa
from .models import Accesso, Comando, Istantanea, Macchina, Ritmo, Saldo, SecondoFattore, Strategia
from .views import BLOCCO, ERRORI_MASSIMI, _indirizzo, protetta

SEZIONI = [('ascolto', 'Ascolto'), ('giocate', 'Giocate'), ('strategie', 'Strategie'), ('backtest', 'Backtest'), ('comandi', 'Comandi'), ('mappatura', 'Mappatura'), ('sistema', 'Sistema')]
TENUTI = ('g', 'p', 'da', 'a')


def _link(request, percorso='', **cambi) -> str:
    q = {k: [v for v in vs if v not in ('', None)] for k, vs in request.GET.lists()}
    q = {k: vs for k, vs in q.items() if vs}
    for k, v in cambi.items():
        if v in (None, ''):
            q.pop(k, None)
        else:
            q[k] = [v]
    return f'{percorso}?{urlencode(q, doseq=True)}' if q else (percorso or '?')


MULTI = ('servizio', 'strategia', 'sport', 'mercato', 'sharp', 'lega', 'periodo', 'concessionario', 'calo')
NUMERI = ('qmin', 'qmax', 'cp_min', 'cp_max', 'sb_min', 'sb_max', 'qs_min', 'qs_max', 'vp_min', 'vp_max', 'lim_min', 'clv_min', 'clv_max')
AVANZATI_N = ('cp_min', 'cp_max', 'sb_min', 'sb_max', 'qs_min', 'qs_max', 'vp_min', 'vp_max', 'lim_min', 'clv_min', 'clv_max')


def _filtri_di(q) -> dict:
    f = {k: [x for x in q.getlist(k) if x.strip()] for k in MULTI}
    return f | {k: _numero(q.get(k)) for k in NUMERI}


def _filtri_segnale(request) -> tuple[dict, int, str]:
    """Filtri a scelta multipla (vuoto = tutti) e avanzati, comuni a Backtest e Analisi: (filtri, quanti avanzati, link pulito)."""
    f = _filtri_di(request.GET)
    avanzati = sum(bool(f[k]) for k in ('lega', 'periodo', 'concessionario')) + sum(f[k] is not None for k in AVANZATI_N)
    return f, avanzati, _link(request, **{k: None for k in MULTI + NUMERI})


NOMI_NUMERI = {'qmin': 'quota da', 'qmax': 'quota fino a', 'cp_min': 'calo Pinnacle da', 'cp_max': 'calo Pinnacle fino a', 'sb_min': 'value al segnale da', 'sb_max': 'value al segnale fino a',
               'qs_min': 'quota sharp da', 'qs_max': 'quota sharp fino a', 'vp_min': 'valore Pinnacle da',
               'vp_max': 'valore Pinnacle fino a', 'lim_min': 'limite Pinnacle da', 'clv_min': 'CLV da', 'clv_max': 'CLV fino a'}
NOMI_MULTI = {'servizio': 'servizio', 'strategia': 'strategia', 'sport': 'sport', 'mercato': 'mercato', 'sharp': 'sharp',
              'lega': 'lega', 'periodo': 'periodo', 'concessionario': 'concessionario', 'calo': 'dopo un calo'}


def _filtri_strategia(info: dict, g: str) -> dict:
    """I filtri di una strategia a parole (etichetta, valori) e il collegamento al Backtest con quei filtri già scelti,
    per cambiarli e salvarli come versione nuova (13/12/2026)."""
    d = conti.filtri_da_condizione(info.get('condizione'))
    f = d['f']
    voci = []
    if d['modo']:
        voci.append(('Modalità', ['Prematch' if d['modo'] == 'PM' else 'Live']))
    if d['tipo']:
        voci.append(('Tipo', ['singole' if d['tipo'] == 'singola' else 'multiple']))
    for k in ('servizio', 'calo', 'sport', 'mercato', 'sharp', 'periodo', 'lega', 'concessionario'):
        if f.get(k):
            nomi = [grafici.servizio(v)[0] if k == 'servizio' else conti.nome_sport(v) if k == 'sport'
                    else conti.nome_periodo(v) if k == 'periodo' else conti.CALO_NOMI.get(v, v) if k == 'calo' else v for v in f[k]]
            if k == 'servizio' and d['servizio_implicito']:
                nomi = [nomi[0] + ' (non nomina un servizio: conta solo BetBurger)']
            voci.append((NOMI_MULTI[k].capitalize(), nomi))
    def numero(v): return f'{v:g}'.replace('.', ',')
    for lo, hi, nome, unita in (('qmin', 'qmax', 'Quota', ''), ('sb_min', 'sb_max', 'Value al segnale', '%'),
                                ('cp_min', 'cp_max', 'Calo di Pinnacle', ' punti'), ('qs_min', 'qs_max', 'Quota sharp', '')):
        a_, b_ = f.get(lo), f.get(hi)
        if a_ is None and b_ is None:
            continue
        pezzi = []
        if a_ is not None:
            pezzi.append(('sopra ' if lo in d['stretti'] else 'da ') + numero(a_) + unita)
        if b_ is not None:
            pezzi.append(('sotto ' if hi in d['stretti'] else 'fino a ') + numero(b_) + unita)
        voci.append((nome, [' '.join(pezzi)]))
    resto = [conti.condizione_a_parole(x) for x in d['resto']]
    q = [('g', conti.gruppo_di(d['modo'], d['tipo'], g)), ('p', 'tutto')]
    q += [(k, v) for k in MULTI for v in (f.get(k) or [])]
    q += [(k, f'{f[k]:g}') for k in NUMERI if f.get(k) is not None]
    q += [('versione_di', info['nome'])] + ([('resto', ' AND '.join(d['resto']))] if d['resto'] else [])
    return {'voci': voci, 'resto': resto, 'link': '/valuebet/backtest/?' + urlencode(q), 'madre': info.get('genitore')}


def _attivi(request, f) -> list[tuple[str, str]]:
    """I filtri accesi, uno per valore, ognuno con il collegamento che toglie SOLO quel valore."""
    def senza(chiave, valore=None):
        q = [(k, v) for k, vs in request.GET.lists() for v in vs
             if v not in ('', None) and not (k == chiave and (valore is None or v == valore))]
        return '?' + urlencode(q)
    fuori = []
    for k in MULTI:
        for v in f.get(k) or []:
            nome = (grafici.servizio(v)[0] if k == 'servizio' else conti.nome_sport(v) if k == 'sport'
                    else conti.nome_periodo(v) if k == 'periodo' else conti.CALO_NOMI.get(v, v) if k == 'calo' else v)
            fuori.append((f'{NOMI_MULTI[k]}: {nome}', senza(k, v)))
    for k in NUMERI:
        if f.get(k) is not None:
            fuori.append((f"{NOMI_NUMERI[k]} {f[k]:g}".replace('.', ','), senza(k)))
    return fuori


def _opzioni(f, sc, strategie=None) -> dict:
    def opz(campo, valori, nome=lambda v: v):
        return [(v, nome(v), v in f[campo]) for v in valori]
    o = {'servizio': opz('servizio', sc['servizi'], lambda v: grafici.servizio(v)[0]),
         'sport': opz('sport', sc['sport'], conti.nome_sport), 'mercato': opz('mercato', sc['mercati']),
         'sharp': opz('sharp', sc['sharp']), 'periodo': [(v, n, v in f['periodo']) for v, n in sc['periodi']],
         'concessionario': opz('concessionario', sc['concessionari']), 'lega': opz('lega', sc['leghe']),
         'calo': opz('calo', sc.get('cali') or [], lambda v: conti.CALO_NOMI.get(v, v))}
    if strategie is not None:
        o['strategia'] = opz('strategia', strategie)
    return o


def _base(request, sezione: str, g: str, p: conti.Periodo, periodi=True, carta=None) -> dict:
    """Barra in cima: gruppo, periodo; collegamenti delle sezioni con gruppo e periodo tenuti."""
    tenuti = {k: request.GET[k] for k in TENUTI if request.GET.get(k)}
    qs = ('?' + urlencode(tenuti)) if tenuti else ''
    return {
        'sezione': sezione,
        'sezioni': [(k, n, f'/valuebet/{"" if k == "giocate" else k + "/"}{qs}') for k, n in SEZIONI],
        'g': g, 'gruppo_nome': conti.GRUPPI[g][2],
        'gruppi': [(k, v[2], _link(request, g=k, s=None), k == g) for k, v in conti.GRUPPI.items()],
        'periodo': p,
        'periodi': [(k, n, _link(request, p=k, da=None, a=None), p.chiave == k) for k, n in conti.PERIODI.items()] if periodi else [],
        'carta': carta,
        'giro': giro_pinnacle(),
    }


def _durata(s) -> str:
    if s is None:
        return '—'
    s = int(s)
    return f'{s // 60}:{s % 60:02d}' if s >= 60 else f'{s} s'


def giro_pinnacle() -> dict | None:
    """Il giro dei campionati di Pinnacle (bot del PC, ogni 20 s): pallino verde se è in corso, l'ultimo giro e la media.
    Senza notizie da più di 90 s il pallino è grigio («nessuna notizia»), qualunque cosa dicesse l'ultimo stato."""
    i = Istantanea.objects.filter(nome='giro').first()
    if i is None:
        return None
    try:
        g = json.loads(gzip.decompress(bytes(i.dati)))
    except (OSError, ValueError):
        return None
    eta = (cmd.adesso_ms() - i.creata_ms) / 1000
    if eta > 90:
        colore, testo = 'grigio', f'nessuna notizia dal PC da {_durata(eta)}'
    elif not g.get('acceso'):
        colore, testo = 'rosso', 'spento'
    elif not g.get('in_corso'):
        colore, testo = 'giallo', 'fermo'
    elif g.get('fase') == 'campionati':
        colore, testo = 'verde', f"in corso · {g.get('fatte', 0)}/{g.get('totale', 0)} campionati da {_durata(g.get('da_s'))}"
    else:
        colore, testo = 'verde', 'in corso · elenchi dei campionati'
    return {'colore': colore, 'testo': testo, 'ultimo': _durata(g.get('ultimo_s')), 'media': _durata(g.get('media_s')),
            'giri': g.get('giri') or 0, 'finito': conti.quando(g.get('finito_ms')) if g.get('finito_ms') else '',
            'dove': 'sugli operai' if g.get('dove') == 'operai' else 'sul PC'}


def _filtri(request) -> dict:
    f = {k: request.GET.get(k, '').strip() for k in ('servizio', 'strategia', 'sport', 'esito', 'cerca', 'mercato')}
    f |= {'qmin': _numero(request.GET.get('qmin')), 'qmax': _numero(request.GET.get('qmax'))}
    return f


def _matrice(request, righe, ammesse, base_r, base_c, pr='r', pc='c', fai=conti.matrice) -> dict:
    """Matrice con righe e colonne scelte dal titolare (parametri `pr`, `pc`), gli altri parametri tenuti."""
    dr = conti.dimensione(request.GET.get(pr), ammesse, base_r)
    dc = conti.dimensione(request.GET.get(pc), ammesse, base_c)
    if dc == dr:
        dc = base_c if base_c != dr else base_r
    m = fai(righe, dr, dc)
    m |= {'pr': pr, 'pc': pc, 'scelte': [(k, conti.DIMENSIONI[k][0]) for k in ammesse],
          'nascosti': [(k, v) for k, vs in request.GET.lists() for v in vs if k not in (pr, pc)]}
    return m


def _accettazione(request, g: str) -> tuple[dict | None, dict]:
    """(la fotografia da usare, le voci per la pagina). Si corregge di base dove la stima c'è; `acc=0` = carta intera."""
    foto = acc.foto() if g == acc.GRUPPO else None
    intera = request.GET.get('acc') == '0'
    voci = {'acc_c_e': foto is not None, 'acc_intera': intera, 'link_acc': _link(request, acc=None if intera else '0'),
            'acc_t': acc.intestazione(foto, cmd.adesso_ms()) if foto else None}
    return (None if intera else foto), voci


def _per_condizione(g: str, f: dict, q) -> dict:
    """I filtri come condizione di strategia: con i numeri corretti gli ordini mostrati sono solo dell'Ascolto, e una
    strategia che nasce da lì deve contare gli stessi."""
    corretti = g == acc.GRUPPO and q.get('acc') != '0' and acc.foto() is not None
    return f | {'servizio': ['ascolto']} if corretti and not f.get('servizio') else f


def _strategie_corrette(foto: dict, elenco: list[dict], righe: list[dict], p, vere: list[dict]) -> None:
    """Su ogni strategia della fotografia: il giudizio di casa (`a`), i conti dalla registrazione (`k`) e quelli di prima
    (`kb`, backtest) con periodo e filtri scelti; le giocate vere (`vere`) sono di ogni strategia in cui il loro ordine
    rientrava dopo la registrazione, perché sulla giocata c'è scritto solo il servizio. In ordine di giudizio, poi di z, come su Telegram."""
    di_casa, posto = {v['regola']: v for v in foto['strategie']}, {n: i for i, n in enumerate(foto['nomi'])}
    for x in elenco:
        v = di_casa.get(x['nome'])
        x['a'] = acc.scheda(v)
        if v is None or x['nome'] not in posto or 'dal_ms' not in v:
            continue
        sue, dal = [o for o in righe if posto[x['nome']] in o['nomi']], v['dal_ms']
        x['k'] = acc.conto([dict(o) for o in sue if o['creato_ms'] >= dal], *acc.tratto(foto, p, dal))
        suoi = {o['ordine'] for o in sue if o['creato_ms'] >= dal}
        x['mie'] = [g for g in vere if g['ordine'] in suoi]
        x['r'] = conti.riepilogo(x['mie'])
        x['kb'] = acc.conto([dict(o) for o in sue if o['creato_ms'] < dal], *acc.tratto(foto, p, al_ms=dal))
    elenco.sort(key=lambda x: (x['a']['giudizio'] if x['a'] else 9, -(((x['a'] or {}).get('corretta') or {}).get('z') or -99)))


def _saldi(p: conti.Periodo) -> list[dict]:
    """Saldo per punto di gioco: ultimo valore e andamento nel periodo. Mai sommati tra punti diversi."""
    fuori = []
    for punto in Saldo.objects.values_list('punto', flat=True).distinct().order_by('punto'):
        qs = Saldo.objects.filter(punto=punto)
        if p.dal_ms is not None:
            qs = qs.filter(letto_ms__gte=p.dal_ms)
        if p.al_ms is not None:
            qs = qs.filter(letto_ms__lt=p.al_ms)
        righe = list(qs.order_by('letto_ms').values_list('letto_ms', 'euro'))
        ultimo = Saldo.objects.filter(punto=punto).order_by('-letto_ms').first()
        fuori.append({'punto': punto, 'euro': ultimo.euro, 'quando': conti.quando(ultimo.letto_ms),
                      'variazione': (righe[-1][1] - righe[0][1]) if len(righe) > 1 else None,
                      'graf': grafici.linee([([e for _, e in righe], grafici.BLU, '')], w=300, h=60, zero=False) if len(righe) > 1 else ''})
    return fuori


@protetta
@require_GET
def giocate(request):
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET)
    righe = conti.giocate(g, p)
    r = conti.riepilogo(righe)
    giorni, serie = conti.curve_per_servizio(righe)
    legenda, linee = [], []
    for s, vals in sorted(serie.items(), key=lambda x: -(x[1][-1] or 0) if x[1] else 0):
        nome, col, dash = grafici.servizio(s)
        legenda.append((nome, col, vals[-1] if vals else None))
        linee.append((vals, col, dash))
    per = []
    for x in conti.per_chiave(righe, 'servizio'):
        nome, col, _ = grafici.servizio(x['nome'])
        per.append(dict(x, etichetta=nome, colore=col))
    ultime = [dict(x, etichetta=grafici.servizio(x['servizio'])[0], colore=grafici.servizio(x['servizio'])[1],
                   quando=conti.quando(x['piazzata_ms']), esito_nome=conti.ESITI.get(x['esito'], 'in attesa'))
              for x in reversed(righe[-12:])]
    ctx = _base(request, 'giocate', g, p) | {
        'r': r, 'legenda': legenda, 'per': per, 'ultime': ultime,
        'graf_unita': grafici.linee(linee, etichette=giorni) if linee else '',
        'graf_calo': grafici.linee([(conti.calo_per_giorno(giorni, serie), grafici.ROS, '')], h=100, area=True, etichette=giorni) if linee else '',
        'link_lista': _link(request, '/valuebet/giocate/'),
        'link_analisi': _link(request, '/valuebet/giocate/analisi/'),
        'saldi': _saldi(p),
    }
    return render(request, 'valuebet/pannello/giocate.html', ctx)


@protetta
@require_GET
def lista(request):
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET, base='7')
    f = _filtri(request)
    tutte = conti.giocate(g, p)
    righe = conti.giocate(g, p, f)
    quante = min(int(request.GET.get('n') or 100), 2000)
    elenco = [dict(x, etichetta=grafici.servizio(x['servizio'])[0], colore=grafici.servizio(x['servizio'])[1],
                   quando=conti.quando(x['piazzata_ms']), esito_nome=conti.ESITI.get(x['esito'], 'in attesa'),
                   sport_nome=conti.nome_sport(x['sport']), mercato_nome=conti.nome_mercato(x['mercato']))
              for x in reversed(righe)][:quante]
    ctx = _base(request, 'giocate', g, p) | {
        'r': conti.riepilogo(righe), 'elenco': elenco, 'filtri': f, 'altre': len(righe) > quante,
        'link_altre': _link(request, n=quante + 200),
        'servizi': sorted({x['servizio'] for x in tutte}), 'nomi_servizi': {k: grafici.servizio(k)[0] for k in {x['servizio'] for x in tutte}},
        'strategie': sorted({x['strategia'] for x in tutte if x['strategia']}),
        'sport': [(s, conti.nome_sport(s)) for s in sorted({x['sport'] for x in tutte if x['sport']})],
        'link_riepilogo': _link(request, '/valuebet/', n=None, servizio=None, strategia=None, sport=None, esito=None, cerca=None),
        'link_analisi': _link(request, '/valuebet/giocate/analisi/', n=None, esito=None, cerca=None),
    }
    return render(request, 'valuebet/pannello/lista.html', ctx)


@protetta
@require_GET
def analisi(request):
    """Analisi delle giocate vere: filtri, matrice a scelta, tabelle per dimensione. Mai la carta."""
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET, base='tutto')
    f, avanzati, link_pulito = _filtri_segnale(request)
    tutte = conti.giocate(g, p)
    righe = conti.giocate(g, p, f)
    chiuse = [x for x in righe if x['chiusa']]
    filtrato = any(bool(f[k]) for k in MULTI) or any(f[k] is not None for k in NUMERI)
    sc = conti.scelte_carta(g)
    cum, curva = 0.0, []
    for x in chiuse:
        cum += x['unita']
        curva.append(round(cum, 3))
    ctx = _base(request, 'giocate', g, p) | {
        'graf_unita': grafici.unita(curva, [conti.giorno(x['piazzata_ms']) for x in chiuse]) if curva else '',
        'graf_unita_tel': grafici.unita(curva, [conti.giorno(x['piazzata_ms']) for x in chiuse], w=380, h=260) if curva else '',
        'u_max': max(curva) if curva else None, 'u_min': min(curva) if curva else None,
        'r': conti.riepilogo(righe), 'c': {'partite': len({x['evento'] for x in chiuse})}, 'filtri': f, 'filtrato': filtrato,
        'm': _matrice(request, righe, conti.DIM_GIOCATE, 'mercato', 'quota'),
        'm2': _matrice(request, righe, conti.DIM_GIOCATE, 'sport', 'quota', pr='r2', pc='c2'),
        'per_mercato': conti.per_dimensione(righe, 'mercato'), 'per_strategia': conti.per_dimensione(righe, 'strategia'),
        'per_servizio': conti.per_dimensione(righe, 'servizio'), 'per_quota': conti.per_dimensione(righe, 'quota'),
        'per_lega': conti.per_dimensione(righe, 'lega'), 'per_clv': conti.per_dimensione(righe, 'clv'),

        'f': f, 'avanzati': avanzati, 'link_pulito': link_pulito, 'attivi': _attivi(request, f),
        'opz': _opzioni(f, sc, sorted({x['strategia'] for x in tutte if x['strategia']})),
        'nascosti': [(k, v) for k, v in request.GET.items() if k in ('g', 'p', 'da', 'a', 'r', 'c', 'r2', 'c2')],
        'link_riepilogo': _link(request, '/valuebet/', **{k: None for k in MULTI + NUMERI + ('r', 'c', 'r2', 'c2')}),
        'link_lista': _link(request, '/valuebet/giocate/', **{k: None for k in MULTI + NUMERI + ('r', 'c', 'r2', 'c2')}),
    }
    return render(request, 'valuebet/pannello/analisi.html', ctx)


@protetta
@require_GET
def strategie(request):
    """Tutte le strategie del registro: conti veri del gruppo, conti sulla carta dei loro ordini, giudizio del PC.
    Nel dettaglio: giocate e ordini della strategia, grafici e matrici."""
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET, base='tutto')
    f, avanzati, link_pulito = _filtri_segnale(request)
    f['strategia'] = []
    righe = conti.giocate(g, p, f)
    ammessi = conti.ordini_ammessi(g, p, f)
    anche_ritirate = request.GET.get('tutte') == '1'
    ripetuti = request.GET.get('rip') == '1'
    elenco = conti.elenco_strategie(g, p, righe, anche_ritirate, ammessi, ripetuti)
    foto, voci_acc = _accettazione(request, g)
    corrette = acc.ordini(foto, p, f) if foto else []
    if foto:
        _strategie_corrette(foto, elenco, corrette, p, righe)
    scelta = request.GET.get('s') or ''
    if scelta and not any(x['nome'] == scelta for x in elenco):
        tutte = conti.elenco_strategie(g, p, righe, True, ammessi, ripetuti)
        if any(x['nome'] == scelta for x in tutte):
            elenco = tutte
            if foto:
                _strategie_corrette(foto, elenco, corrette, p, righe)
    if not any(x['nome'] == scelta for x in elenco):           # strategia di un'altra categoria: la prima di questa
        scelta = elenco[0]['nome'] if elenco else ''
    for x in elenco:
        x['link'] = _link(request, s=x['nome'], n=None)
        x['scelta'] = x['nome'] == scelta
    ctx = _base(request, 'strategie', g, p) | {
        'elenco': elenco, 'scelta': scelta, 'anche_ritirate': anche_ritirate,
        'link_ritirate': _link(request, tutte=None if anche_ritirate else '1'),
        'ritirate': Strategia.objects.filter(stato='ritirata').count(),
        'f': f, 'avanzati': avanzati, 'link_pulito': link_pulito, 'opz': _opzioni(f, conti.scelte_carta(g)), 'attivi': _attivi(request, f),
        'filtrato': conti.filtrato(f), 'ripetuti': ripetuti, 'link_rip': _link(request, rip=None if ripetuti else '1'),
        'nascosti': [(k, v) for k, v in request.GET.items() if k in ('g', 'p', 'da', 'a', 's', 'tutte', 'vista', 'rip', 'acc')],
        'q_attuale': request.GET.urlencode(),
        # comandi sulle strategie mandati e non ancora eseguiti dal nodo: l'interruttore lo dice
        'in_corso': {c.valore.split('|')[0] for c in Comando.objects.filter(
            tipo__in=['autorizza', 'togli', 'strategia_importo'], stato__in=['attesa', 'preso'])},
        # 13/12/2026, il titolare: «ho impostato tutte le strategie a 1 € e avete giocato a 5 €». Una strategia senza
        # importo suo gioca l'importo base delle puntate: va mostrato, non lasciato vuoto
        'importo_base': _importo_base(),
        'riepilogo': acc.scheda(foto.get('confermate')) if foto else None,
    } | voci_acc
    ctx['cond_prova'], ctx['cond_errore'] = conti.condizione_da_filtri(g, _per_condizione(g, f, request.GET))
    if scelta:
        alias = conti.alias_strategie(x['strategia'] for x in righe)
        mie = [x for x in righe if alias.get(x['strategia'], x['strategia']) == scelta]
        tolti = []
        info = next((x for x in elenco if x['nome'] == scelta), None)
        mie = (info or {}).get('mie', mie)
        k = (info or {}).get('k')                # corretta con l'accettazione, se casa l'ha stimata
        if k:
            stime = {o['ordine']: o['p'] for o in k['righe']}
            ordini = conti.ordini_strategia(scelta, g, p, None, True, ids=set(stime))
            for o in ordini:
                o['p'] = stime.get(o['ordine'])
        else:
            ordini = conti.ordini_strategia(scelta, g, p, ammessi, ripetuti, tolti)
        carta = sorted((o for o in ordini if o['chiusa']), key=lambda o: o['creato_ms'])
        cc = conti.conti_carta(carta)
        # backtest: la stessa condizione sugli ordini nati prima della registrazione (13/12/2026)
        prima = conti.ordini_strategia(scelta, g, p, ammessi, ripetuti, prova=False) if not k else []
        bc = conti.conti_carta(sorted((o for o in prima if o['chiusa']), key=lambda o: o['creato_ms']))
        ff = conti.fascia_fortuna(mie)
        n = len(ff['cur'])
        vista = request.GET.get('vista') if request.GET.get('vista') in ('giocate', 'ordini') else ('giocate' if mie else 'ordini')
        quante = min(int(request.GET.get('n') or 100), 3000)
        elenco_g = [dict(x, etichetta=grafici.servizio(x['servizio'])[0], colore=grafici.servizio(x['servizio'])[1],
                         quando=conti.quando(x['piazzata_ms']), esito_nome=conti.ESITI.get(x['esito'], 'in attesa'),
                         sport_nome=conti.nome_sport(x['sport']), mercato_nome=conti.nome_mercato(x['mercato']))
                    for x in reversed(mie)][:quante]
        elenco_o = [dict(o, quando=conti.quando(o['creato_ms']), sport_nome=conti.nome_sport(o['sport']),
                         mercato_nome=conti.nome_mercato(o['mercato']), etichetta=grafici.servizio(o['servizio'])[0],
                         colore=grafici.servizio(o['servizio'])[1], esito_nome=conti.ESITI.get(o['esito_carta'], 'in attesa'))
                    for o in ordini][:quante]
        if info and info.get('condizione'):
            info['filtri'] = _filtri_strategia(info, g)
        # l'ultimo comando su questa strategia, se non è andato a buon fine: deve vedersi, con il motivo
        ultimo = next((k for k in Comando.objects.filter(tipo__in=['autorizza', 'togli', 'strategia_importo'],
                                                         valore__startswith=scelta)[:20]
                       if k.valore.split('|')[0] == scelta), None)
        ctx['comando_fallito'] = ultimo if ultimo and ultimo.stato in ('rifiutato', 'scaduto') else None
        ctx |= {
            'r': conti.riepilogo(mie), 'ff': ff, 'campione': conti.campione(mie), 'cc': cc, 'info': info,
            'graf_fortuna': grafici.linee([(ff['att'], grafici.GRI, '5 4'), (ff['cur'], grafici.ARA, '')], h=220,
                                          fascia=(ff['su'], ff['giu']), etichette=[str(i + 1) for i in range(n)]) if n else '',
            'graf_carta': grafici.linee([(cc['curva'], grafici.GIA, '')], h=220, etichette=cc['giorni']) if cc['curva'] else '',
            'bc': bc, 'n_prima': len(prima),
            'graf_bt': grafici.linee([(bc['curva'], grafici.GRI, '')], h=200, etichette=bc['giorni']) if bc['curva'] else '',
            'graf_calib': grafici.calibrazione(conti.calibrazione(mie)),
            'imbuto': conti.imbuto(ordini, mie),
            'tolti': tolti[0] if tolti else 0,
            'm_vere': _matrice(request, mie, conti.DIM_GIOCATE, 'sport', 'quota', pr='rv', pc='cv'),
            'm_carta': _matrice(request, k['righe'], conti.DIM_CARTA, 'mercato', 'quota', pr='rc', pc='cc', fai=acc.matrice) if k
            else _matrice(request, carta, conti.DIM_CARTA, 'mercato', 'quota', pr='rc', pc='cc'),
            'vista': vista, 'elenco_g': elenco_g, 'elenco_o': elenco_o, 'n_ordini': len(ordini), 'n_giocate': len(mie),
            'altre': (len(mie) if vista == 'giocate' else len(ordini)) > quante, 'link_altre': _link(request, n=quante + 300),
            'link_giocate': _link(request, vista='giocate', n=None), 'link_ordini': _link(request, vista='ordini', n=None),
        }
        if k:
            kb = info['kb']
            for nome, conto, colore, alto in (('k', k, grafici.GIA, 220), ('kb', kb, grafici.GRI, 200)):
                gg, vals, calo = acc.curva(conto['righe'])
                ctx |= {nome: conto, 'calo_' + nome: calo,
                        'graf_' + nome: grafici.linee([(vals, colore, '')], h=alto, etichette=gg) if vals else ''}
    return render(request, 'valuebet/pannello/strategie.html', ctx)


def _numero(v, tipo=float):
    try:
        return tipo(str(v).replace(',', '.')) if str(v).strip() != '' else None
    except ValueError:
        return None


@protetta
@require_GET
def backtest(request):
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET, base='tutto')
    f, avanzati, link_pulito = _filtri_segnale(request)
    ripetuti, tolti = request.GET.get('rip') == '1', []
    foto, voci_acc = _accettazione(request, g)
    k = acc.conto(acc.ordini(foto, p, f), *acc.tratto(foto, p)) if foto else None
    ordini = [] if k else conti.carta(g, p, f, ripetuti=ripetuti, tolti=tolti)
    c = conti.conti_carta(ordini)
    if k:
        gg, vals, calo = acc.curva(k['righe'])
        voci_acc |= {'k': k, 'calo_k': calo, 'graf_k': grafici.linee([(vals, grafici.GIA, '')], h=260, etichette=gg) if vals else '',
                     'v': acc.verdetto(k, foto['soglie']), 'k_sport': acc.per_dimensione(k['righe'], 'sport'),
                     'k_mercati': acc.per_dimensione(k['righe'], 'mercato')}
    righe_m, fai = (k['righe'], acc.matrice) if k else (ordini, conti.matrice)
    sc = conti.scelte_carta(g)
    ctx = _base(request, 'backtest', g, p, carta=True) | {
        'c': c, 'f': f, 'scelte': sc, 'nomi_sport': conti.SPORT, 'opz': _opzioni(f, sc), 'attivi': _attivi(request, f),
        'ripetuti': ripetuti, 'tolti': tolti[0] if tolti else 0, 'link_rip': _link(request, rip=None if ripetuti else '1'),
        'nomi_servizi': {k: v[0] for k, v in grafici.SERVIZI.items()},
        'avanzati': avanzati,
        'link_pulito': link_pulito,
        'graf': grafici.linee([(c['curva'], grafici.GIA, '')], h=260, etichette=c['giorni']) if c['curva'] else '',
        'm': _matrice(request, righe_m, conti.DIM_CARTA, 'mercato', 'quota', fai=fai),
        'm2': _matrice(request, righe_m, conti.DIM_CARTA, 'sport', 'quota', pr='r2', pc='c2', fai=fai),
    } | voci_acc
    ctx['cond_prova'], ctx['cond_errore'] = conti.condizione_da_filtri(g, _per_condizione(g, f, request.GET))
    # arrivati da «Modifica i filtri» di una strategia: la versione nuova e le sue condizioni che non sono filtri
    ctx['modifica'] = conti.Strategia.objects.filter(nome=request.GET.get('versione_di', '')).first()
    ctx['resto'] = ' '.join(request.GET.get('resto', '').split())[:conti.CONDIZIONE_MASSIMA]
    ctx['resto_parole'] = conti.condizione_a_parole(ctx['resto']) if ctx['resto'] else ''
    if ctx['resto'] and ctx['cond_prova']:
        ctx['cond_prova'] += ' AND ' + ctx['resto']
    ctx['q_attuale'] = request.GET.urlencode()
    ctx['del_gruppo'] = sorted(conti.Strategia.objects.filter(nome__in=conti.nel_gruppo(g)).exclude(stato='ritirata')
                               .values_list('nome', 'titolo'))
    return render(request, 'valuebet/pannello/backtest.html', ctx)


@protetta
@require_http_methods(['POST'])
def strategia_nuova(request):
    """«Metti in prova» dal Backtest (condizione dai filtri) o «Salva come versione nuova» dal dettaglio di una strategia
    (condizione scritta): un comando al nodo, che la registra in prova. Mai autorizzata da qui."""
    from django.http import QueryDict
    titolo = request.POST.get('titolo', '').strip()
    versione_di = request.POST.get('versione_di', '').strip()
    indietro = request.POST.get('indietro') or '/valuebet/strategie/'
    if not indietro.startswith('/valuebet/'):
        indietro = '/valuebet/strategie/'
    if 'q' in request.POST:
        q = QueryDict(request.POST['q'])
        condizione, errore = conti.condizione_da_filtri(conti.gruppo(q.get('g')), _per_condizione(conti.gruppo(q.get('g')), _filtri_di(q), q))
        resto = ' '.join(request.POST.get('resto', '').split())
        if condizione and resto:            # condizioni della strategia di partenza che non sono filtri del pannello
            condizione = f'{condizione} AND {resto}'
            if len(condizione) > conti.CONDIZIONE_MASSIMA:
                condizione, errore = None, f'condizione troppo lunga ({len(condizione)} caratteri su {conti.CONDIZIONE_MASSIMA})'
    else:
        condizione, errore = ' '.join(request.POST.get('condizione', '').split()), None
    if errore:
        messages.error(request, f'Non mandata: {errore}.')
        return redirect(indietro)
    import json as _json
    autorizza = request.POST.get('autorizza') == '1'
    try:
        c = cmd.crea('strategia_nuova', _json.dumps({'titolo': titolo, 'condizione': condizione, 'versione_di': versione_di,
                                                     'importo': request.POST.get('importo', ''), 'autorizza': autorizza}),
                     request.user.get_username(), _indirizzo(request))
    except cmd.NonValido as e:
        messages.error(request, f'Non mandata: {e}.')
        return redirect(indietro)
    messages.success(request, f'«{titolo}» mandata a casa (n. {c.pk}): compare tra le strategie appena il nodo la registra '
                              '(pochi secondi). ' + ('La autorizza subito: si gioca se le puntate sono accese.' if autorizza
                                                     else 'Non è autorizzata: per giocarla accendi l\'interruttore.'))
    return redirect(indietro)


@protetta
@require_http_methods(['POST'])
def strategia_comando(request):
    """Interruttore dell'autorizzazione e importo di una strategia, dalla pagina Strategie (11/12/2026, il titolare:
    "fammi inserire importo, metti toggle per autorizzazione"). Un comando al nodo, come dai Comandi."""
    nome = request.POST.get('nome', '').strip()
    azione = request.POST.get('azione', '')
    indietro = request.POST.get('indietro') or '/valuebet/strategie/'
    if not indietro.startswith('/valuebet/'):
        indietro = '/valuebet/strategie/'
    try:
        if azione == 'interruttore':
            tipo = 'autorizza' if request.POST.get('autorizza') == '1' else 'togli'
            c = cmd.crea(tipo, nome, request.user.get_username(), _indirizzo(request))
            cosa = 'Autorizzazione' if tipo == 'autorizza' else 'Revoca'
            messages.success(request, f'{cosa} mandata a casa (n. {c.pk}): l\'interruttore si aggiorna appena il nodo la '
                                      'esegue (pochi secondi).')
        elif azione == 'importo':
            c = cmd.crea('strategia_importo', f"{nome}|{request.POST.get('importo', '')}", request.user.get_username(),
                         _indirizzo(request))
            messages.success(request, f'Importo mandato a casa (n. {c.pk}).')
        else:
            raise cmd.NonValido('azione sconosciuta')
    except cmd.NonValido as e:
        messages.error(request, f'Non mandato: {e}.')
    return redirect(indietro)


def _codice_ok(request) -> tuple[bool, str]:
    """Il codice a tempo del comando: uno nuovo per ogni comando di gioco (un codice vale una volta sola)."""
    from django.utils import timezone
    sf = SecondoFattore.objects.filter(utente=request.user, attivo=True).first()
    if sf is None:
        return False, 'Secondo fattore non attivo.'
    if sf.bloccato_fino and sf.bloccato_fino > timezone.now():
        return False, 'Troppi codici sbagliati: riprova tra qualche minuto.'
    passo = totp.verifica(sf.segreto, request.POST.get('codice', ''), ultimo_passo=sf.ultimo_passo)
    if passo is None:
        sf.errori += 1
        if sf.errori >= ERRORI_MASSIMI:
            sf.errori, sf.bloccato_fino = 0, timezone.now() + BLOCCO
        sf.save()
        Accesso.objects.create(utente=request.user, esito='codice comando sbagliato', indirizzo=_indirizzo(request))
        return False, 'Codice a tempo non valido (ogni codice vale una volta: aspetta il prossimo).'
    sf.errori, sf.ultimo_passo = 0, passo
    sf.save()
    return True, ''


def _importo_base():
    """L'importo base delle puntate (config/online.json di casa), dall'ultimo stato mandato dal nodo; None se non si sa."""
    i = Istantanea.objects.filter(nome='stato').first()
    if i is None:
        return None
    try:
        d = json.loads(gzip.decompress(bytes(i.dati)))
    except (OSError, ValueError):
        return None
    return ((d.get('online') or {}).get('limiti') or {}).get('importo_eur')


def _stato_casa() -> dict:
    """L'ultimo stato mandato dal pannello di casa (per mostrare come stanno puntate e servizi)."""
    i = Istantanea.objects.filter(nome='stato').first()
    if i is None:
        return {}
    try:
        d = json.loads(gzip.decompress(bytes(i.dati)))
    except (OSError, ValueError):
        return {}
    o = d.get('online') or {}
    a, lim = o.get('alpha') or {}, o.get('limiti') or {}
    servizio = next((x for x in d.get('servizi') or [] if x.get('id') == 'online'), {})
    def lim_(v): return 'infinito' if v in (None, '', 0) else v
    return {'creata_ms': i.creata_ms, 'quando': conti.quando(i.creata_ms), 'voci': [
        ('Puntate', 'accese' if servizio.get('attivo') else 'ferme', bool(servizio.get('attivo'))),
        ('Modo', 'denaro vero' if o.get('modo') == 'vero' else 'a secco', o.get('modo') == 'vero'),
        ('Importo', f"{lim.get('importo_eur', '—')} €", None),
        ('EV Alpha', 'acceso' if a.get('attivo') else 'spento', bool(a.get('attivo'))),
        ('Value del sito di Pinnacle', 'accese' if a.get('ascolto') else 'spente', bool(a.get('ascolto'))),
        ('Giocate massime', lim_(lim.get('giocate_massime')), None),
        ('Spesa massima', lim_(lim.get('spesa_massima_eur')), None),
        ('Tentativi massimi', lim_(lim.get('tentativi_massimi')), None),
    ]}


def _registro(n=40) -> list[dict]:
    cmd.scadi()
    return [{'c': c, 'etichetta': cmd.CATALOGO.get(c.tipo, (c.tipo,))[0], 'stato_nome': cmd.STATI.get(c.stato, c.stato),
             'quando': conti.quando(c.creato_ms), 'valore': c.valore.split('|')[0] if c.tipo == 'macchina_aggiungi' else c.valore}
            for c in Comando.objects.all()[:n]]


@protetta
@require_http_methods(['GET', 'POST'])
def comandi(request):
    if request.method == 'POST':
        tipo = request.POST.get('tipo', '')
        if tipo not in cmd.CATALOGO or cmd.CATALOGO[tipo][1] == 'Sistema':
            messages.error(request, 'Comando sconosciuto.')
            return redirect('valuebet:comandi')
        try:
            valore = cmd.controlla(tipo, request.POST.get('valore', ''))
        except cmd.NonValido as e:
            messages.error(request, f'Non mandato: {e}.')
            return redirect('valuebet:comandi')
        # niente codice a tempo (tolto dal titolare il 10/12/2026): basta il login e la conferma nella pagina
        c = cmd.crea(tipo, valore, request.user.get_username(), _indirizzo(request))
        messages.success(request, f'«{cmd.CATALOGO[tipo][0]}» mandato a casa (n. {c.pk}): se non lo prende entro 2 minuti scade.')
        return redirect('valuebet:comandi')
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET)
    gruppi = []
    for nome in cmd.GRUPPI:
        voci = [(k, v[0], v[3]) for k, v in cmd.CATALOGO.items() if v[1] == nome]
        gruppi.append((nome, voci))
    strategie = list(conti.Strategia.objects.exclude(stato='ritirata').order_by('nome').values_list('nome', 'titolo', 'autorizzata_ms'))
    ctx = _base(request, 'comandi', g, p, periodi=False) | {
        'gruppi_cmd': gruppi, 'strategie': strategie, 'casa': _stato_casa(), 'registro': _registro(),
        'in_attesa': Comando.objects.filter(stato__in=['attesa', 'preso']).count()}
    return render(request, 'valuebet/pannello/comandi.html', ctx)


@protetta
@require_http_methods(['GET', 'POST'])
def sistema(request):
    if request.method == 'POST':
        azione = request.POST.get('azione', '')
        try:
            if azione == 'ritmo':
                # cambiare un ritmo non fa giocare: niente codice, ma resta nel registro dei comandi
                c = cmd.crea('ritmo', f"{request.POST.get('sito', '')}={request.POST.get('al_minuto', '')}",
                             request.user.get_username(), _indirizzo(request))
                messages.success(request, f'Ritmo mandato a casa (n. {c.pk}).')
            elif azione in ('aggiungi', 'revoca'):
                if azione == 'aggiungi':
                    m, codice, c = cmd.aggiungi_macchina(request.POST.get('nome', '').strip().lower(), request.POST.get('ruolo', ''),
                                                         request.POST.get('conto', '').strip(), request.user.get_username(),
                                                         _indirizzo(request))
                    request.session['vb_codice_pc'] = [m.nome, codice, m.codice_scade_ms]
                else:
                    nome = request.POST.get('nome', '')
                    c = cmd.crea('macchina_revoca', nome, request.user.get_username(), _indirizzo(request))
                    Macchina.objects.filter(nome=nome).update(stato='revocata', impronta='', codice_scade_ms=None)
                    messages.success(request, f'{nome} revocato: il nodo lo stacca appena prende il comando (n. {c.pk}).')
            else:
                raise cmd.NonValido('azione sconosciuta')
        except cmd.NonValido as e:
            messages.error(request, f'Non fatto: {e}')
        return redirect('valuebet:sistema')
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET)
    adesso = cmd.adesso_ms()
    macchine = []
    for m in Macchina.objects.all():
        eta = (adesso - m.battito_ms) / 1000 if m.battito_ms else None
        vivo = m.stato == 'attiva' and eta is not None and eta < 30
        macchine.append({'m': m, 'vivo': vivo, 'eta': eta, 'battito': conti.quando(m.battito_ms),
                         'scaduto': m.stato == 'in_attesa' and (m.codice_scade_ms or 0) < adesso})
    codice_pc = request.session.pop('vb_codice_pc', None)   # mostrato una volta sola
    ctx = _base(request, 'sistema', g, p, periodi=False) | {
        'macchine': macchine, 'ritmi': Ritmo.objects.all(), 'codice_pc': codice_pc,
        'codice_scade': conti.quando(codice_pc[2]) if codice_pc else '',
        'registro': [x for x in _registro(60) if cmd.CATALOGO.get(x['c'].tipo, ('', ''))[1] == 'Sistema'][:15],
        'nodo': _stato_casa(),
    }
    return render(request, 'valuebet/pannello/sistema.html', ctx)


@protetta
@require_http_methods(['GET', 'POST'])
def mappatura(request):
    """Campionati e squadre di Pinnacle con il loro nome su Goldbet (12/12/2026): conferma, rifiuta o scrivi a mano."""
    tipo = {'squadre': 'squadra', 'mercati': 'mercato'}.get(request.GET.get('t'), 'lega')
    if request.method == 'POST':
        try:
            if request.POST.get('azione') == 'aggiungi':
                m = mappa.aggiungi(request.POST.get('tipo', ''), request.POST.get('sport', ''), request.POST.get('pinnacle', ''),
                                   request.POST.get('goldbet', ''), request.user.get_username())
            else:
                m = mappa.decidi(int(request.POST.get('id') or 0), request.POST.get('azione', ''), request.POST.get('goldbet', ''),
                                 request.user.get_username())
            messages.success(request, f'«{m.pinnacle}»: {mappa.STATI[mappa.stato(m)]}'
                             + (f' → {m.scelta}' if m.scelta else '') + '. Casa la riceve entro un minuto.')
        except (mappa.NonValida, ValueError) as e:
            messages.error(request, f'Non fatto: {e}')
        return redirect(request.get_full_path())
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET)
    sport = request.GET.get('sport', '')
    filtro = request.GET.get('f', 'da_decidere')
    dati = mappa.elenco(tipo, sport, filtro, request.GET.get('q', '').strip())
    pagina = max(1, int(request.GET.get('pag') or 1)) if str(request.GET.get('pag') or '1').isdigit() else 1
    per_pagina = 100
    ctx = _base(request, 'mappatura', g, p, periodi=False) | dati | {
        'tipo': tipo, 'sport_scelto': sport, 'filtro': filtro, 'cerca': request.GET.get('q', ''),
        'aggiornamenti': mappa.aggiornamenti(),
        'righe': dati['righe'][(pagina - 1) * per_pagina:pagina * per_pagina],
        'pagina': pagina, 'pagine': max(1, -(-dati['totale'] // per_pagina)),
        'filtri': [(k, n, _link(request, f=k, pag=None), filtro == k, dati['conti_stato'].get(k, 0)) for k, n in
                   [('da_decidere', 'Da decidere'), ('dubbia', 'In dubbio'), ('aperta', 'Aperte'), ('associata', 'Automatiche'),
                    ('confermata', 'Confermate'), ('manuale', 'A mano'), ('rifiutata', 'Rifiutate'), ('tutte', 'Tutte')]],
        'schede': [('lega', 'Campionati', _link(request, t=None, pag=None, f=None)), ('squadra', 'Squadre', _link(request, t='squadre', pag=None, f=None)),
                   ('mercato', 'Mercati', _link(request, t='mercati', pag=None, f=None))],
        'sport_link': [('', 'Tutti', _link(request, sport=None, pag=None), not sport, None)]
                      + [(s, n, _link(request, sport=s, pag=None), sport == s, dd) for s, n, _, dd in dati['sport']],
        'sport_nomi': list(mappa.SPORT_NOMI.items()),
        'pag_prima': _link(request, pag=pagina - 1) if pagina > 1 else '',
        'pag_dopo': _link(request, pag=pagina + 1) if pagina * per_pagina < dati['totale'] else '',
    }
    return render(request, 'valuebet/pannello/mappatura.html', ctx)


@protetta
@require_GET
def terminale(request):
    """Terminale dei cali (23/12/2026, il titolare: «è possibile sviluppare una schermata come questa?», «metti tutto
    online»): elenco dei cali di Pinnacle per partita con Goldbet, value, limite e stato, e il grafico della linea. Stessa
    pagina del bot di casa; i dati sono le istantanee «ascolto», «ascolto_recenti» e «ascolto_linee»."""
    return render(request, 'valuebet/pannello/terminale.html')


@protetta
@require_GET
def ascolto(request):
    """Ascolto di Pinnacle (14/12/2026, il titolare: «la schermata http://127.0.0.1:8790/ mettila sul web… per ora mi
    interessa solo l'ascolto di Pinnacle senza EV e cali»): value ancora giocabili, cali più forti e partite del giro dei
    cloni, dall'istantanea «ascolto» che il PC di casa manda ogni 10 s. La pagina si aggiorna da sola."""
    g, p = conti.gruppo(request.GET.get('g')), conti.periodo(request.GET)
    return render(request, 'valuebet/pannello/ascolto.html', _base(request, 'ascolto', g, p, periodi=False))
