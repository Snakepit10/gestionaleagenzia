"""Comandi dal pannello sul sito (intervento 5, deciso dal titolare il 10/12/2026).

- Catalogo FISSO: il sito non manda mai testo libero, solo un tipo del catalogo e un valore controllato.
- Ogni comando di gioco chiede il codice a tempo, ogni volta (un codice vale una volta sola).
- Il nodo di casa va a prendere i comandi (GET con la chiave) e li controlla di nuovo, come quelli di Telegram:
  il sito non è creduto sulla parola. Railway non raggiunge mai casa.
- Un comando non preso entro 2 minuti scade. Tutto resta nel registro dei comandi.
- Cambiare un ritmo non chiede il codice (non fa giocare), ma va nel registro.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import time

from .models import Comando, Macchina, Ritmo, Strategia

SCADENZA_MS = 2 * 60 * 1000
CODICE_MACCHINA_MS = 30 * 60 * 1000

# tipo: (etichetta, gruppo, gioco, valore) — valore: None | 'euro' | 'pct' | 'limite' | 'strategia' | scelte (tuple)
CATALOGO = {
    'puntate_avvia':    ('Avvia le puntate', 'Puntate', True, None),
    'puntate_ferma':    ('Ferma le puntate', 'Puntate', True, None),
    'importo':          ('Importo a giocata (€)', 'Puntate', True, 'euro'),
    'modo':             ('Modo', 'Puntate', True, ('vero', 'a_secco')),
    'limite_giocate':   ('Giocate massime al giorno', 'Recinto', True, 'limite'),
    'limite_spesa':     ('Spesa massima al giorno (€)', 'Recinto', True, 'limite'),
    'limite_tentativi': ('Tentativi massimi al giorno', 'Recinto', True, 'limite'),
    'value':            ('Value minima singole (%)', 'Recinto', True, 'pct'),
    'value_multiple':   ('Value minima multiple (%)', 'Recinto', True, 'pct'),
    'alpha_accendi':    ('Accendi EV Alpha', 'Servizi', True, None),
    'alpha_spegni':     ('Spegni EV Alpha', 'Servizi', True, None),
    'ascolto_accendi':  ('Accendi le value del sito di Pinnacle', 'Servizi', True, None),
    'ascolto_spegni':   ('Spegni le value del sito di Pinnacle', 'Servizi', True, None),
    'autorizza':        ('Autorizza la strategia', 'Strategie', True, 'strategia'),
    'togli':            ('Togli la strategia', 'Strategie', True, 'strategia'),
    'ritmo':            ('Ritmo di un sito', 'Sistema', False, 'ritmo'),
    'macchina_aggiungi': ('Aggiungi un PC', 'Sistema', True, 'macchina'),
    'macchina_revoca':  ('Revoca un PC', 'Sistema', True, 'nome'),
    'strategia_nuova':  ('Strategia nuova', 'Sistema', False, 'nuova'),
    'strategia_importo': ('Importo della strategia', 'Sistema', True, 'importo_strategia'),
}
GRUPPI = ['Puntate', 'Recinto', 'Servizi', 'Strategie']
STATI = {'attesa': 'in attesa', 'preso': 'preso da casa', 'fatto': 'fatto', 'rifiutato': 'rifiutato', 'scaduto': 'scaduto'}
NOME_PC = re.compile(r'^[a-z0-9][a-z0-9-]{1,40}$')


class NonValido(ValueError):
    pass


def adesso_ms() -> int:
    return int(time.time() * 1000)


def importo_strategia(v) -> int | None:
    """Importo proprio di una strategia: vuoto = quello delle puntate; altrimenti euro interi da 1 a 100."""
    v = str(v if v is not None else '').strip().lower().removesuffix('€').strip()
    if v in ('', 'uguale'):
        return None
    if not v.isdigit() or not 1 <= int(v) <= 100:
        raise NonValido('importo in euro interi da 1 a 100 (vuoto = quello delle puntate)')
    return int(v)


def controlla(tipo: str, valore: str) -> str:
    """Il valore pulito, oppure NonValido. Stesse regole dei comandi di Telegram."""
    if tipo not in CATALOGO:
        raise NonValido('comando sconosciuto')
    regola = CATALOGO[tipo][3]
    v = (valore or '').strip()
    if regola is None:
        return ''
    if isinstance(regola, tuple):
        if v not in regola:
            raise NonValido('scelta non ammessa')
        return v
    if regola == 'euro':
        if not v.isdigit() or not 1 <= int(v) <= 500:
            raise NonValido('importo in euro interi, da 1 a 500')
        return str(int(v))
    if regola == 'limite':
        if v.lower() == 'infinito':
            return 'infinito'
        if not v.isdigit() or not 0 <= int(v) <= 100000:
            raise NonValido('un numero intero oppure «infinito»')
        return str(int(v))
    if regola == 'pct':
        if v.lower() == 'base':
            return 'base'
        try:
            n = float(v.replace(',', '.').rstrip('%'))
        except ValueError:
            raise NonValido('una percentuale da 0,1 a 50 oppure «base»')
        if not 0 < n <= 50:
            raise NonValido('una percentuale da 0,1 a 50 oppure «base»')
        return f'{n:g}'
    if regola == 'strategia':
        if not Strategia.objects.filter(nome=v).exists():
            raise NonValido('strategia non registrata')
        return v
    if regola == 'ritmo':
        sito, _, numero = v.partition('=')
        r = Ritmo.objects.filter(sito=sito).first()
        if r is None:
            raise NonValido('sito sconosciuto')
        try:
            n = float(numero.replace(',', '.'))
        except ValueError:
            raise NonValido('numero al minuto')
        if n <= 0 or (r.minimo is not None and n < r.minimo) or (r.massimo is not None and n > r.massimo):
            raise NonValido(f'fuori dai limiti del modulo ({r.minimo or 0:g}–{r.massimo or "∞"})')
        return f'{sito}={n:g}'
    if regola == 'nuova':
        try:
            d = json.loads(v)
            titolo, condizione = str(d.get('titolo') or '').strip(), str(d.get('condizione') or '').strip()
            versione_di = str(d.get('versione_di') or '').strip()
            autorizza = d.get('autorizza') is True
        except (ValueError, AttributeError):
            raise NonValido('dati della strategia non validi')
        importo = importo_strategia(d.get('importo'))
        if not 3 <= len(titolo) <= 120:
            raise NonValido('un titolo da 3 a 120 lettere')
        if not condizione or len(condizione) > 400 or ';' in condizione:
            raise NonValido('condizione vuota, troppo lunga (oltre 400) o con «;»')
        if versione_di and not Strategia.objects.filter(nome=versione_di).exists():
            raise NonValido('strategia da modificare non registrata')
        return json.dumps({'titolo': titolo, 'condizione': condizione, 'versione_di': versione_di or None,
                           'importo': importo, 'autorizza': autorizza}, ensure_ascii=False)
    if regola == 'importo_strategia':
        nome, _, euro = v.partition('|')
        if not Strategia.objects.filter(nome=nome).exists():
            raise NonValido('strategia non registrata')
        importo = importo_strategia(euro)
        return f"{nome}|{importo if importo else 'uguale'}"
    if regola in ('macchina', 'nome'):
        nome = v.split('|')[0]
        if not NOME_PC.match(nome):
            raise NonValido('nome: lettere minuscole, cifre e trattini')
        if regola == 'nome' and not Macchina.objects.filter(nome=nome).exclude(stato='revocata').exists():
            raise NonValido('PC sconosciuto')
        return v
    raise NonValido('comando sconosciuto')


def crea(tipo: str, valore: str, utente: str, indirizzo: str = '') -> Comando:
    t = adesso_ms()
    return Comando.objects.create(tipo=tipo, valore=controlla(tipo, valore), gioco=CATALOGO[tipo][2], creato_ms=t,
                                  scade_ms=t + SCADENZA_MS, utente=utente[:150], indirizzo=indirizzo[:64])


def scadi(t: int | None = None) -> int:
    t = t or adesso_ms()
    return Comando.objects.filter(stato='attesa', scade_ms__lt=t).update(stato='scaduto', finito_ms=t,
                                                                        esito='Non preso da casa entro 2 minuti.')


def da_prendere() -> list[dict]:
    """I comandi in attesa, segnati come presi: un comando si consegna una volta sola."""
    t = adesso_ms()
    scadi(t)
    fuori = []
    for c in Comando.objects.filter(stato='attesa').order_by('creato_ms'):
        if Comando.objects.filter(pk=c.pk, stato='attesa').update(stato='preso', preso_ms=t):
            fuori.append({'id': c.pk, 'tipo': c.tipo, 'valore': c.valore, 'gioco': c.gioco, 'creato_ms': c.creato_ms,
                          'scade_ms': c.scade_ms, 'utente': c.utente})
    return fuori


def esito(pk: int, ok: bool, testo: str) -> bool:
    return bool(Comando.objects.filter(pk=pk, stato='preso').update(
        stato='fatto' if ok else 'rifiutato', finito_ms=adesso_ms(), esito=(testo or '')[:2000]))


# ---------------------------------------------------------------- macchine

def impronta(codice: str) -> str:
    return hashlib.sha256(codice.encode()).hexdigest()


def nuovo_codice_macchina() -> str:
    """Codice usa e getta da scrivere nel programma del PC nuovo: 4 gruppi di 4, leggibile al telefono."""
    alfabeto = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
    s = ''.join(secrets.choice(alfabeto) for _ in range(16))
    return '-'.join(s[i:i + 4] for i in range(0, 16, 4))


def aggiungi_macchina(nome: str, ruolo: str, conto: str, utente: str, indirizzo: str = '') -> tuple[Macchina, str, Comando]:
    """PC nuovo in attesa: il codice si mostra UNA volta, se ne tiene solo l'impronta; il nodo la riceve con il comando."""
    if ruolo not in ('esecutore', 'operaio', 'entrambi'):
        raise NonValido('ruolo: esecutore, operaio o entrambi')
    if not NOME_PC.match(nome or ''):
        raise NonValido('nome: lettere minuscole, cifre e trattini')
    if ruolo != 'operaio' and not re.match(r'^[A-Za-z0-9 ._-]{2,60}$', conto or ''):
        raise NonValido("l'esecutore vuole il punto di gioco (conto o terminale)")
    if Macchina.objects.filter(nome=nome).exclude(stato='revocata').exists():
        raise NonValido('nome già usato')
    codice = nuovo_codice_macchina()
    t = adesso_ms()
    m, _ = Macchina.objects.update_or_create(nome=nome, defaults={
        'ruolo': ruolo, 'conto': conto if ruolo != 'operaio' else '', 'stato': 'in_attesa', 'impronta': impronta(codice),
        'codice_scade_ms': t + CODICE_MACCHINA_MS, 'creata_ms': t, 'battito_ms': None, 'dettagli': {}})
    c = crea('macchina_aggiungi', f'{nome}|{ruolo}|{m.conto}|{m.impronta}|{m.codice_scade_ms}', utente, indirizzo)
    return m, codice, c


def aggiorna_sistema(dati: dict) -> dict:
    """Stato che manda il nodo: macchine (battito, lavoro), ritmi dichiarati dai moduli, saldi letti."""
    from .models import Saldo
    n = {'macchine': 0, 'ritmi': 0, 'saldi': 0}
    if isinstance(dati.get('giro'), dict):
        # il giro dei campionati di Pinnacle, dal bot del PC ogni 20 s: pallino in cima a ogni pagina (11/12/2026)
        import gzip
        from .models import Istantanea
        tieni = ('acceso', 'in_corso', 'fase', 'fatte', 'totale', 'da_s', 'ultimo_s', 'media_s', 'giri', 'finito_ms',
                 'saltate', 'per_sport', 'dove', 'stato', 'adesso_ms')
        giro = {k: dati['giro'][k] for k in tieni if k in dati['giro']}
        corpo = gzip.compress(json.dumps(giro).encode())
        Istantanea.objects.update_or_create(nome='giro', defaults={'tipo': 'json', 'dati': corpo, 'byte': len(corpo),
                                                                   'creata_ms': adesso_ms()})
        n['giro'] = 1
    for x in dati.get('macchine') or []:
        nome = str(x.get('nome', ''))
        if not NOME_PC.match(nome):
            continue
        m = Macchina.objects.filter(nome=nome).first()
        if m is None:
            continue                       # il sito non crea macchine che non ha chiesto lui
        if x.get('stato') in ('attiva', 'revocata'):
            m.stato = x['stato']
            if m.stato == 'attiva':
                m.impronta, m.codice_scade_ms = '', None
        m.battito_ms = int(x.get('battito_ms') or 0) or m.battito_ms
        m.dettagli = {k: x[k] for k in ('memoria_mb', 'memoria_libera_mb', 'schede', 'rete', 'lavoro', 'versione') if k in x}
        m.save()
        n['macchine'] += 1
    for x in dati.get('ritmi') or []:
        sito = str(x.get('sito', ''))[:40]
        if not sito:
            continue
        Ritmo.objects.update_or_create(sito=sito, defaults={
            k: x.get(k) for k in ('modulo', 'tipo', 'al_minuto', 'minimo', 'massimo', 'uso', 'nota') if k in x
        } | {'rifiuti': int(x.get('rifiuti') or 0), 'aggiornato_ms': adesso_ms()})
        n['ritmi'] += 1
    for x in dati.get('saldi') or []:
        try:
            Saldo.objects.get_or_create(punto=str(x['punto'])[:60], letto_ms=int(x['letto_ms']), defaults={'euro': float(x['euro'])})
            n['saldi'] += 1
        except (KeyError, TypeError, ValueError):
            continue
    return n
