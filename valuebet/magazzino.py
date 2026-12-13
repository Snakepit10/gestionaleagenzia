"""Magazzino analitico di Valuebet (10/12/2026): ricezione delle righe dal PC di casa e totali per il confronto.

POST /valuebet/api/righe/  (Authorization: Bearer VALUEBET_CHIAVE, corpo gzip) {"tabella": nome, "righe": [...]}
GET  /valuebet/api/totali/ (stessa chiave) → righe e somme per tabella, per controllare che coincidano col registro.

Solo i campi elencati qui entrano; un campo sconosciuto rende il pacchetto illeggibile (meglio un errore di un dato
messo nel posto sbagliato). Ogni riga si scrive per chiave naturale: inviata due volte, si aggiorna.
"""
from django.db import transaction
from django.db.models import Count, Sum

from .models import Gamba, Giocata, Ordine, Segnale, Strategia, StrategiaEvento, StrategiaOrdine, Tentativo

TABELLE = {
    'strategia': (Strategia, ['nome']),
    'strategia_evento': (StrategiaEvento, ['regola', 'evento', 't_ms']),
    'segnale': (Segnale, ['chiave']),
    'ordine': (Ordine, ['ordine']),
    'tentativo': (Tentativo, ['tentativo']),
    'giocata': (Giocata, ['giocata']),
    'gamba': (Gamba, ['chiave', 'n']),
    'strategia_ordine': (StrategiaOrdine, ['strategia', 'ordine']),
}
MASSIMO_RIGHE = 5000


def campi(modello):
    return [f.name for f in modello._meta.concrete_fields if f.name != 'id']


def _pulita(modello, riga: dict) -> dict:
    noti = {f.name: f for f in modello._meta.concrete_fields if f.name != 'id'}
    sconosciuti = set(riga) - set(noti)
    if sconosciuti:
        raise ValueError(f'campi sconosciuti: {sorted(sconosciuti)}')
    fuori = {}
    for nome, f in noti.items():
        v = riga.get(nome) if nome in riga or not f.has_default() else f.get_default()   # campo mancante: il suo valore di base
        if v is None and not f.null:
            v = '' if f.get_internal_type() in ('CharField', 'TextField') else (False if f.get_internal_type() == 'BooleanField' else v)
        if isinstance(v, str) and getattr(f, 'max_length', None):
            v = v[:f.max_length]
        fuori[nome] = v
    return fuori


def scrivi(tabella: str, righe: list) -> int:
    if tabella not in TABELLE:
        raise ValueError('tabella sconosciuta')
    if not isinstance(righe, list) or len(righe) > MASSIMO_RIGHE:
        raise ValueError('righe non valide')
    modello, chiavi = TABELLE[tabella]
    oggetti = [modello(**_pulita(modello, r)) for r in righe]
    aggiorna = [c for c in campi(modello) if c not in chiavi]
    with transaction.atomic():
        if aggiorna:
            modello.objects.bulk_create(oggetti, batch_size=1000, update_conflicts=True, unique_fields=chiavi,
                                        update_fields=aggiorna)
        else:                                   # la riga è tutta chiave: c'è già o non c'è
            modello.objects.bulk_create(oggetti, batch_size=1000, ignore_conflicts=True)
    return len(oggetti)


def totali() -> dict:
    fuori = {nome: {'righe': m.objects.count()} for nome, (m, _) in TABELLE.items()}
    g = Giocata.objects.aggregate(importo=Sum('importo'), profitto=Sum('profitto'), unita=Sum('unita'))
    fuori['giocata'].update({k: round(v or 0, 4) for k, v in g.items()})
    fuori['giocata']['per_servizio'] = {r['servizio']: {'righe': r['n'], 'profitto': round(r['p'] or 0, 4), 'unita': round(r['u'] or 0, 4)}
                                        for r in Giocata.objects.values('servizio').annotate(n=Count('id'), p=Sum('profitto'), u=Sum('unita'))}
    o = Ordine.objects.aggregate(profitto_carta=Sum('profitto_carta'))
    fuori['ordine']['profitto_carta'] = round(o['profitto_carta'] or 0, 4)
    fuori['ordine']['per_modalita'] = {r['modalita']: r['n'] for r in Ordine.objects.values('modalita').annotate(n=Count('id'))}
    return fuori
