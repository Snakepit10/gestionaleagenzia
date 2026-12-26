"""Mappatura dei campionati e delle squadre tra Pinnacle e Goldbet (12/12/2026, il titolare: «crea una pagina sul
gestionale dove ci sono la mappatura di tutti i campionati divisi per sport e poi la mappatura delle squadre. Quelli
che rimangono aperti o in dubbio, mi dai un'indicazione... io te la confermo oppure te la rifiuto»).

- Il PC di casa manda le proposte (POST /valuebet/api/mappatura/ con la chiave): campionati e squadre di Pinnacle con
  l'associazione automatica o, se manca o è debole, un suggerimento e i nomi Goldbet possibili.
- Il titolare conferma, rifiuta o scrive il nome a mano nella pagina /valuebet/mappatura/. Le scelte non giocano
  e non toccano soldi: non chiedono il codice a tempo, ma restano con utente e ora.
- Casa scarica le scelte (GET /valuebet/api/mappatura/ con la chiave) in dati/mappatura.json, che l'abbinamento
  (vb/fonti/pinnacle_goldbet.py) legge prima delle associazioni automatiche.
"""
from __future__ import annotations

import time
from datetime import datetime
from zoneinfo import ZoneInfo

from .models import Mappatura, MappaturaElenco

TIPI = ('lega', 'squadra', 'mercato')
ELENCHI = {'lega': 'leghe', 'squadra': 'squadre', 'mercato': 'mercati'}
SPORT_NOMI = {'Football': 'Calcio', 'Basketball': 'Basket', 'Tennis': 'Tennis', 'Volleyball/Handball': 'Pallavolo e pallamano',
              'Hockey': 'Hockey'}
STATI = {'da_decidere': 'da decidere', 'aperta': 'aperta', 'dubbia': 'in dubbio', 'associata': 'associata in automatico',
         'confermata': 'confermata', 'manuale': 'scritta a mano', 'rifiutata': 'rifiutata'}
FIDUCIA_SICURA = 0.8
MASSIMO_VOCI = 5000
ROMA = ZoneInfo('Europe/Rome')
MASSIMO_ESEMPI = 8
SEPARATORE = ' · '                 # «Paese · Torneo» quando il titolare scrive anche il paese


class NonValida(ValueError):
    pass


def adesso_ms() -> int:
    return int(time.time() * 1000)


def _testo(v, n: int) -> str:
    return ' '.join(str(v or '').split())[:n]


def stato(m: Mappatura) -> str:
    """Lo stato di una voce come lo vede il titolare."""
    if m.scelta:
        return 'manuale' if m.come == 'manuale' else 'confermata'
    if not m.proposta or m.proposta in (m.rifiutate or []):
        return 'rifiutata' if m.rifiutate else 'aperta'
    if m.origine in ('automatica', 'alias', 'imparata') and (m.fiducia is None or m.fiducia >= FIDUCIA_SICURA):
        return 'associata'
    return 'dubbia'


def da_decidere(m: Mappatura) -> bool:
    return stato(m) in ('aperta', 'dubbia') or (stato(m) == 'rifiutata' and bool(m.candidati))


def _esempi(righe) -> list:
    """Le partite trovate da casa per una voce: dove (Pinnacle o Goldbet), competizione, partita, inizio, nota."""
    fuori = []
    for r in righe if isinstance(righe, list) else []:
        if not isinstance(r, dict) or r.get('dove') not in ('Pinnacle', 'Goldbet') or not _testo(r.get('partita'), 200):
            continue
        inizio = r.get('inizio_ms')
        fuori.append({'dove': r['dove'], 'torneo': _testo(r.get('torneo'), 200), 'partita': _testo(r.get('partita'), 200),
                      'inizio_ms': int(inizio) if isinstance(inizio, (int, float)) and not isinstance(inizio, bool) else None,
                      'nota': _testo(r.get('nota'), 80)})
        if len(fuori) >= MASSIMO_ESEMPI:
            break
    return fuori


def _dettagli(d) -> dict:
    """La scheda in più di una voce (26/12/2026): coppie «etichetta, valore» dei due siti, prove usate, motivo."""
    if not isinstance(d, dict):
        return {}
    fuori = {}
    for lato in ('pinnacle', 'goldbet'):
        coppie = [[_testo(c[0], 40), _testo(c[1], 200)] for c in (d.get(lato) or [])[:30]
                  if isinstance(c, (list, tuple)) and len(c) == 2 and _testo(c[0], 40) and _testo(c[1], 200)]
        if coppie:
            fuori[lato] = coppie
    prove = [_testo(p, 200) for p in (d.get('prove') or [])[:8] if _testo(p, 200)] if isinstance(d.get('prove'), list) else []
    if prove:
        fuori['prove'] = prove
    if _testo(d.get('motivo'), 300):
        fuori['motivo'] = _testo(d.get('motivo'), 300)
    return fuori


CAMPI_MERCATO_GB = ('scheda', 'nome', 'periodo', 'unita', 'tipo', 'regole', 'quota')
CAMPI_MERCATO_PIN = ('periodo_nome', 'descrizione', 'tipo', 'unita')


def _elenchi_in_piu(c: dict) -> dict:
    """Mercati dichiarati da Goldbet, mercati visti su Pinnacle e tornei Goldbet con i numeri, ripuliti."""
    fuori = {'mercati_gb': {}, 'mercati_pin': {}, 'tornei_numeri': {}}
    def numero(v):
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    for sport, righe in (c.get('mercati_gb') or {}).items() if isinstance(c.get('mercati_gb'), dict) else []:
        if sport in SPORT_NOMI and isinstance(righe, list):
            fuori['mercati_gb'][sport] = [
                {k: _testo(r.get(k), 120) for k in CAMPI_MERCATO_GB}
                | {'mti': [n for n in (r.get('mti') or [])[:20] if numero(n) is not None],
                   'esiti': [_testo(e, 40) for e in (r.get('esiti') or [])[:30] if _testo(e, 40)],
                   'linea': bool(r.get('linea')), 'letto': bool(r.get('letto'))}
                for r in righe[:500] if isinstance(r, dict) and _testo(r.get('nome'), 120)]
    for sport, righe in (c.get('mercati_pin') or {}).items() if isinstance(c.get('mercati_pin'), dict) else []:
        if sport in SPORT_NOMI and isinstance(righe, list):
            fuori['mercati_pin'][sport] = [
                {k: _testo(r.get(k), 80) for k in CAMPI_MERCATO_PIN}
                | {'periodo': numero(r.get('periodo')), 'partite': numero(r.get('partite')), 'linea': bool(r.get('linea')),
                   'esiti': [_testo(e, 40) for e in (r.get('esiti') or [])[:6] if _testo(e, 40)]}
                for r in righe[:200] if isinstance(r, dict)]
    for sport, paesi in (c.get('tornei_numeri') or {}).items() if isinstance(c.get('tornei_numeri'), dict) else []:
        if sport in SPORT_NOMI and isinstance(paesi, dict):
            fuori['tornei_numeri'][sport] = {
                _testo(p, 80): [{'nome': _testo(t.get('nome'), 200), 'sesso': _testo(t.get('sesso'), 20), 'tipo': _testo(t.get('tipo'), 30)}
                                | {k: numero(t.get(k)) for k in ('torneo_id', 'categoria_id', 'torneo_aams', 'partite')}
                                for t in righe[:300] if isinstance(t, dict) and _testo(t.get('nome'), 200)]
                for p, righe in list(paesi.items())[:400] if _testo(p, 80) and isinstance(righe, list)}
    return {k: v for k, v in fuori.items() if v}


def esempi_da_mostrare(m: Mappatura) -> list:
    fuori = []
    for r in m.esempi or []:
        quando = ''
        if r.get('inizio_ms'):
            try:
                quando = datetime.fromtimestamp(r['inizio_ms'] / 1000, ROMA).strftime('%d/%m %H:%M')
            except (OverflowError, OSError, ValueError):
                quando = ''
        fuori.append({**r, 'quando': quando})
    return fuori


def ricevi_elenco(c) -> bool:
    """L'elenco Goldbet di casa (tornei per sport e nazione, partite per sport e torneo), ripulito e salvato."""
    if not isinstance(c, dict):
        return False
    tornei, partite = {}, {}
    for sport, paesi in (c.get('tornei') or {}).items() if isinstance(c.get('tornei'), dict) else []:
        if sport in SPORT_NOMI and isinstance(paesi, dict):
            tornei[sport] = {_testo(p, 80): [_testo(n, 200) for n in nomi[:300] if _testo(n, 200)]
                             for p, nomi in list(paesi.items())[:400] if _testo(p, 80) and isinstance(nomi, list)}
    for sport, gruppi in (c.get('partite') or {}).items() if isinstance(c.get('partite'), dict) else []:
        if sport in SPORT_NOMI and isinstance(gruppi, dict):
            partite[sport] = {}
            for torneo, righe in list(gruppi.items())[:1500]:
                if _testo(torneo, 200) and isinstance(righe, list):
                    partite[sport][_testo(torneo, 200)] = [
                        {'partita': _testo(r.get('partita'), 200),
                         'inizio_ms': r['inizio_ms'] if isinstance(r.get('inizio_ms'), int) and not isinstance(r.get('inizio_ms'), bool) else None}
                        for r in righe[:80] if isinstance(r, dict) and _testo(r.get('partita'), 200)]
    e, _ = MappaturaElenco.objects.get_or_create(pk=1)
    in_piu = _elenchi_in_piu(c)
    for k in ('mercati_gb', 'mercati_pin', 'tornei_numeri'):      # un giro senza questi elenchi non cancella quelli di prima
        if k not in in_piu and (e.dati or {}).get(k):
            in_piu[k] = e.dati[k]
    if (e.dati or {}).get('programma'):
        in_piu['programma'] = e.dati['programma']
    e.dati, e.aggiornato_ms = {'tornei': tornei, 'partite': partite} | in_piu, adesso_ms()
    e.save()
    return True


def ricevi_programma(p) -> bool:
    """Che cosa gira sul PC di casa (26/12/2026): ora del codice, dell'avvio e dei file di anagrafica."""
    if not isinstance(p, dict):
        return False
    def numero(v):
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 10 ** 14 else None
    pulito = {k: numero(p.get(k)) for k in ('codice_ms', 'avviato_ms', 'mandato_ms', 'anagrafica_gb_ms', 'anagrafica_pin_ms')}
    pulito['codice_file'] = _testo(p.get('codice_file'), 60)
    e, _ = MappaturaElenco.objects.get_or_create(pk=1)
    e.dati = (e.dati or {}) | {'programma': pulito | {'ricevuto_ms': adesso_ms()}}
    e.save()
    return True


def aggiornamenti() -> dict:
    """Per la testa della pagina: l'ultimo arrivo dal PC di campionati, squadre e mercati, e il programma sul PC."""
    from django.db.models import Max
    tipi = []
    for tipo, nome in (('lega', 'campionati'), ('squadra', 'squadre'), ('mercato', 'mercati')):
        ultimo = Mappatura.objects.filter(tipo=tipo).aggregate(u=Max('visto_ms'))['u']
        tipi.append({'nome': nome, 'quando': _quando(ultimo), 'totale': Mappatura.objects.filter(tipo=tipo).count(),
                     'voci': Mappatura.objects.filter(tipo=tipo, visto_ms=ultimo).count() if ultimo else 0})
    e = MappaturaElenco.objects.filter(pk=1).first()
    p = ((e.dati or {}).get('programma') or {}) if e else {}
    programma = None
    if p:
        programma = {'codice': _quando(p.get('codice_ms')), 'file': p.get('codice_file') or '', 'avviato': _quando(p.get('avviato_ms')),
                     'ricevuto': _quando(p.get('ricevuto_ms')), 'anagrafica_gb': _quando(p.get('anagrafica_gb_ms')),
                     'anagrafica_pin': _quando(p.get('anagrafica_pin_ms')),
                     'vecchio': bool(p.get('codice_ms') and p.get('avviato_ms') and p['codice_ms'] > p['avviato_ms'])}
    return {'tipi': tipi, 'elenco': _quando(e.aggiornato_ms) if e else '', 'programma': programma}


def _quando(ms) -> str:
    if not ms:
        return ''
    try:
        return datetime.fromtimestamp(ms / 1000, ROMA).strftime('%d/%m %H:%M')
    except (OverflowError, OSError, ValueError, TypeError):
        return ''


def _con_ora(righe: list) -> list:
    fuori = []
    for r in righe:
        casa, _, ospite = r['partita'].partition(' - ')
        fuori.append({**r, 'quando': _quando(r.get('inizio_ms')), 'casa': casa, 'ospite': ospite})
    return fuori


def elenco_goldbet(tipo: str, sport: str) -> dict:
    """Per il fondo della pagina: tornei per nazione (campionati) o partite per nazione e torneo (squadre)."""
    e = MappaturaElenco.objects.filter(pk=1).first()
    dati = e.dati if e else {}
    sport_scelti = [sport] if sport else list(SPORT_NOMI)
    gruppi = []
    if tipo == 'lega':
        for s in sport_scelti:
            for paese, nomi in sorted((dati.get('tornei') or {}).get(s, {}).items()):
                gruppi.append({'sport': SPORT_NOMI.get(s, s), 'nome': paese, 'tornei': nomi, 'n': len(nomi)})
    elif tipo == 'squadra':
        for s in sport_scelti:
            per_paese: dict = {}
            for torneo, righe in (dati.get('partite') or {}).get(s, {}).items():
                paese, _, nome = torneo.partition(' · ')
                per_paese.setdefault(paese if nome else '', []).append({'nome': torneo, 'partite': _con_ora(righe)})
            for paese, tornei in sorted(per_paese.items()):
                tornei.sort(key=lambda t: t['nome'])
                gruppi.append({'sport': SPORT_NOMI.get(s, s), 'nome': paese or 'altri', 'gruppi': tornei,
                               'n': sum(len(t['partite']) for t in tornei)})
    numeri = {s: v for s, v in (dati.get('tornei_numeri') or {}).items() if s in sport_scelti} if tipo == 'lega' else {}
    for g in gruppi if tipo == 'lega' else []:          # i numeri di torneo e nazione accanto ai nomi
        chiave = next((s for s, n in SPORT_NOMI.items() if n == g['sport']), g['sport'])
        g['numeri'] = (numeri.get(chiave) or {}).get(g['nome']) or []
    mercati = []
    if tipo == 'mercato':
        for s in sport_scelti:
            gb = (dati.get('mercati_gb') or {}).get(s) or []
            pin = (dati.get('mercati_pin') or {}).get(s) or []
            if gb or pin:
                mercati.append({'sport': SPORT_NOMI.get(s, s), 'goldbet': gb, 'pinnacle': pin,
                                'letti': sum(1 for m in gb if m.get('letto')), 'n': len(gb)})
    return {'gruppi': gruppi, 'mercati': mercati, 'aggiornato': _quando(e.aggiornato_ms) if e else '', 'dati': dati}


def _passa_alla_voce_con_unita(sport: str, vecchia: str, nuova: str) -> None:
    """26/12/2026 (il titolare: «le voci vecchie… aggiornale o eliminale»): le voci dei mercati ora portano l'unità
    («Handicap · set»). La voce di prima senza unità («Handicap») diventa quella nuova con le decisioni già prese
    (scelta, rifiuti); se la nuova c'è già, le passa le decisioni che a quella mancano e sparisce."""
    if not vecchia or vecchia == nuova:
        return
    prima = Mappatura.objects.filter(tipo='mercato', sport=sport, pinnacle=vecchia).first()
    if prima is None:
        return
    dopo = Mappatura.objects.filter(tipo='mercato', sport=sport, pinnacle=nuova).first()
    if dopo is None:
        prima.pinnacle = nuova
        prima.save(update_fields=['pinnacle'])
        return
    if not dopo.scelta and not dopo.rifiutate:
        for campo in ('scelta', 'scelta_paese', 'come', 'rifiutate', 'deciso_ms', 'utente'):
            setattr(dopo, campo, getattr(prima, campo))
        dopo.save()
    prima.delete()


def ricevi(voci: list) -> dict:
    """Le proposte di casa. Non toccano mai le scelte del titolare; tengono le voci che non arrivano più."""
    if not isinstance(voci, list) or len(voci) > MASSIMO_VOCI:
        raise NonValida('elenco delle voci mancante o troppo lungo')
    t, n = adesso_ms(), {'nuove': 0, 'aggiornate': 0, 'solo_informazioni': 0}
    for x in voci:
        if not isinstance(x, dict) or x.get('tipo') not in TIPI:
            continue
        sport, pinnacle = _testo(x.get('sport'), 30), _testo(x.get('pinnacle'), 200)
        if not sport or not pinnacle:
            continue
        if x.get('solo_dettagli'):
            # 26/12/2026: una squadra aperta ricalcolata da casa senza una proposta nuova. Si aggiornano solo nota e
            # informazioni di una voce che c'è già: la proposta di prima, le scelte e i rifiuti restano come sono.
            n['solo_informazioni'] += Mappatura.objects.filter(tipo=x['tipo'], sport=sport, pinnacle=pinnacle).update(
                nota=_testo(x.get('nota'), 1500), dettagli=_dettagli(x.get('dettagli')), visto_ms=t)
            continue
        fiducia = x.get('fiducia')
        valori = {'paese': _testo(x.get('paese'), 80), 'proposta': _testo(x.get('proposta'), 200),
                  'origine': _testo(x.get('origine'), 20), 'nota': _testo(x.get('nota'), 1500), 'visto_ms': t,
                  'fiducia': float(fiducia) if isinstance(fiducia, (int, float)) and not isinstance(fiducia, bool) else None,
                  'candidati': [_testo(c, 200) for c in (x.get('candidati') or [])[:30] if _testo(c, 200)],
                  'esempi': _esempi(x.get('esempi')), 'dettagli': _dettagli(x.get('dettagli')),
                  'tornei_gb': [_testo(t, 200) for t in (x.get('tornei_gb') or [])[:6] if _testo(t, 200)]}
        if x['tipo'] == 'mercato':
            _passa_alla_voce_con_unita(sport, _testo(x.get('sostituisce'), 200), pinnacle)
        _, nuova = Mappatura.objects.update_or_create(tipo=x['tipo'], sport=sport, pinnacle=pinnacle, defaults=valori)
        n['nuove' if nuova else 'aggiornate'] += 1
    return n


def decidi(pk: int, azione: str, nome: str, utente: str) -> Mappatura:
    """Conferma (la proposta), rifiuta (la proposta, o la scelta di prima), scrive a mano, oppure toglie la scelta."""
    m = Mappatura.objects.filter(pk=pk).first()
    if m is None:
        raise NonValida('voce sconosciuta')
    if azione == 'conferma':
        if not m.proposta:
            raise NonValida('nessuna proposta da confermare: scrivi il nome a mano')
        m.scelta, m.scelta_paese, m.come = m.proposta, m.paese, 'confermata'
        m.rifiutate = [r for r in m.rifiutate or [] if r != m.proposta]
    elif azione == 'rifiuta':
        via = m.scelta or m.proposta
        if not via:
            raise NonValida('niente da rifiutare')
        m.rifiutate = list(dict.fromkeys([*(m.rifiutate or []), via]))[-30:]
        m.scelta, m.scelta_paese, m.come = '', '', ''
    elif azione == 'manuale':
        nome = _testo(nome, 200)
        paese = m.paese
        if m.tipo == 'lega' and SEPARATORE.strip() in nome:
            paese, _, nome = (p.strip() for p in nome.partition(SEPARATORE.strip()))
        if len(nome) < 2:
            raise NonValida('scrivi il nome come lo mostra Goldbet')
        m.scelta, m.scelta_paese, m.come = nome, _testo(paese, 80), 'manuale'
        m.rifiutate = [r for r in m.rifiutate or [] if r != nome]
    elif azione == 'riapri':
        m.scelta, m.scelta_paese, m.come, m.rifiutate = '', '', '', []
    else:
        raise NonValida('azione sconosciuta')
    m.deciso_ms, m.utente = adesso_ms(), utente[:150]
    m.save()
    return m


def aggiungi(tipo: str, sport: str, pinnacle: str, goldbet: str, utente: str) -> Mappatura:
    """Un'associazione scritta a mano dal titolare per un nome che casa non ha ancora mandato."""
    if tipo not in TIPI:
        raise NonValida('tipo: campionato, squadra o mercato')
    sport, pinnacle = _testo(sport, 30), _testo(pinnacle, 200)
    if sport not in SPORT_NOMI:
        raise NonValida('sport sconosciuto')
    if len(pinnacle) < 2:
        raise NonValida('scrivi il nome come lo mostra Pinnacle')
    m, _ = Mappatura.objects.get_or_create(tipo=tipo, sport=sport, pinnacle=pinnacle, defaults={'origine': 'titolare'})
    return decidi(m.pk, 'manuale', goldbet, utente)


def per_casa() -> dict:
    """Le scelte del titolare, nella forma di dati/mappatura.json."""
    fuori = {'leghe': [], 'squadre': [], 'mercati': [], 'aperte': [], 'adesso_ms': adesso_ms()}
    for m in Mappatura.objects.order_by('pk'):
        if m.tipo == 'squadra' and not m.scelta and len(fuori['aperte']) < MASSIMO_VOCI:
            fuori['aperte'].append([m.sport, m.pinnacle])      # da decidere: casa le ricalcola a ogni giro
        if not m.scelta and not m.rifiutate:
            continue
        dove = fuori[ELENCHI[m.tipo]]
        base = {'sport': m.sport, 'pinnacle': m.pinnacle}
        if m.scelta:
            dove.append({**base, 'goldbet': m.scelta, 'stato': m.come or 'confermata',
                         **({'paese': m.scelta_paese} if m.tipo == 'lega' and m.scelta_paese else {})})
        for r in m.rifiutate or []:
            if r != m.scelta:
                dove.append({**base, 'goldbet': r, 'stato': 'rifiutata'})
    return fuori


def elenco(tipo: str, sport: str = '', filtro: str = '', cerca: str = '') -> dict:
    """Le voci della pagina: prima quelle da decidere, poi le altre; conti per sport e per stato."""
    voci = list(Mappatura.objects.filter(tipo=tipo))
    conti_sport: dict = {}
    for m in voci:
        conti_sport.setdefault(m.sport, {'tutte': 0, 'da_decidere': 0})
        conti_sport[m.sport]['tutte'] += 1
        conti_sport[m.sport]['da_decidere'] += da_decidere(m)
    if sport:
        voci = [m for m in voci if m.sport == sport]
    conti_stato = {k: 0 for k in STATI} | {'tutte': len(voci)}
    for m in voci:
        conti_stato[stato(m)] += 1
        conti_stato['da_decidere'] += da_decidere(m)
    if filtro == 'da_decidere':
        voci = [m for m in voci if da_decidere(m)]
    elif filtro in STATI:
        voci = [m for m in voci if stato(m) == filtro]
    if cerca:
        c = cerca.lower()
        voci = [m for m in voci if c in f'{m.pinnacle} {m.proposta} {m.scelta} {m.paese}'.lower()]
    voci.sort(key=lambda m: (not da_decidere(m), m.sport, m.pinnacle.lower()))
    righe = [{'m': m, 'stato': stato(m), 'stato_nome': STATI[stato(m)], 'da_decidere': da_decidere(m),
              'sport_nome': SPORT_NOMI.get(m.sport, m.sport),
              'candidati': [c for c in m.candidati or [] if c not in (m.rifiutate or [])],
              'esempi': esempi_da_mostrare(m)} for m in voci]
    sport_elenco = [(s, SPORT_NOMI.get(s, s), c['tutte'], c['da_decidere']) for s, c in sorted(conti_sport.items())]
    goldbet = elenco_goldbet(tipo, sport)
    dati_gb = goldbet.pop('dati')
    sport_righe = {r['m'].sport for r in righe}
    chiave = 'tornei' if tipo == 'lega' else 'partite'
    catalogo_gb = {} if tipo == 'mercato' else {chiave: {s: v for s, v in (dati_gb.get(chiave) or {}).items() if s in sport_righe}}
    return {'goldbet': goldbet, 'catalogo_gb': catalogo_gb, 'righe': righe, 'conti_stato': conti_stato, 'sport': sport_elenco, 'totale': len(righe)}
