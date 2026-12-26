from django.conf import settings
from django.db import models


class Istantanea(models.Model):
    """L'ultima risposta del pannello Valuebet per un nome (stato, partite, ... e la pagina), compressa."""
    nome = models.CharField(max_length=40, unique=True)
    tipo = models.CharField(max_length=10, default='json')
    dati = models.BinaryField()  # gzip
    byte = models.PositiveIntegerField(default=0)
    creata_ms = models.BigIntegerField(default=0)  # quando l'ha preparata il server Valuebet
    ricevuta = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'istantanea'
        verbose_name_plural = 'istantanee'

    def __str__(self):
        return self.nome


class SecondoFattore(models.Model):
    """Codice a tempo (app di autenticazione) per entrare nella sezione Valuebet."""
    utente = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='valuebet_2fa')
    segreto = models.CharField(max_length=64)
    attivo = models.BooleanField(default=False)
    errori = models.PositiveSmallIntegerField(default=0)
    bloccato_fino = models.DateTimeField(null=True, blank=True)
    ultimo_passo = models.BigIntegerField(default=0)  # un codice vale una volta sola
    creato = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'secondo fattore'
        verbose_name_plural = 'secondi fattori'


class Accesso(models.Model):
    """Registro degli ingressi nella sezione Valuebet."""
    utente = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    quando = models.DateTimeField(auto_now_add=True)
    esito = models.CharField(max_length=40)
    indirizzo = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ['-quando']
        verbose_name_plural = 'accessi'


# ---------------------------------------------------------------- magazzino analitico (10/12/2026)
# Le righe del registro di Valuebet che servono all'analisi, mandate dal PC di casa (solo nuove o cambiate). Ogni riga
# ha la sua chiave naturale del registro: un nuovo invio la aggiorna, non la duplica. I nomi dei campi sono quelli
# di vb/web/magazzino.py nel repository di Valuebet.

class Strategia(models.Model):
    nome = models.CharField(max_length=80, unique=True)
    titolo = models.CharField(max_length=200, blank=True)
    condizione = models.TextField(blank=True)
    stato = models.CharField(max_length=20, blank=True)
    genitore = models.CharField(max_length=80, blank=True)
    proposta_da = models.CharField(max_length=60, blank=True)
    registrata_ms = models.BigIntegerField(null=True)
    autorizzata_ms = models.BigIntegerField(null=True)
    importo_eur = models.IntegerField(null=True)      # importo proprio della strategia; vuoto = quello delle puntate

    def __str__(self):
        return self.nome


class StrategiaEvento(models.Model):
    regola = models.CharField(max_length=80)
    evento = models.CharField(max_length=20)
    t_ms = models.BigIntegerField()
    da = models.CharField(max_length=20, blank=True)
    nota = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['regola', 'evento', 't_ms'], name='vb_evento_unico')]


class Segnale(models.Model):
    chiave = models.CharField(max_length=200, unique=True)
    servizio = models.CharField(max_length=20, blank=True)
    modo = models.CharField(max_length=4, blank=True)
    tipo = models.CharField(max_length=10, blank=True)
    concessionario = models.CharField(max_length=20, blank=True)
    sport = models.CharField(max_length=10, blank=True)
    lega = models.CharField(max_length=200, blank=True)
    evento = models.CharField(max_length=300, blank=True)
    mercato = models.CharField(max_length=40, blank=True)
    parametro = models.FloatField(null=True)
    periodo = models.IntegerField(null=True)
    sharp = models.CharField(max_length=20, blank=True)
    quota_gb = models.FloatField(null=True)
    quota_sharp = models.FloatField(null=True)
    pct_surebet = models.FloatField(null=True)
    edge = models.FloatField(null=True)
    pin_nvp = models.FloatField(null=True)
    pin_limite = models.FloatField(null=True)
    # 12/12/2026: nato da un calo di Pinnacle (1), da una partita ferma dell'ascolto (0), vuoto se non vale
    calo = models.IntegerField(null=True)
    calo_pct = models.FloatField(null=True)            # di quanto è sceso Pinnacle prima del segnale, in %
    rilevato_ms = models.BigIntegerField(db_index=True)


class Ordine(models.Model):
    ordine = models.CharField(max_length=40, unique=True)   # id nel registro (testo)
    chiave = models.CharField(max_length=200, db_index=True)
    modalita = models.CharField(max_length=20)
    stato = models.CharField(max_length=20, blank=True)
    motivo_chiusura = models.CharField(max_length=300, blank=True)
    quota_chiesta = models.FloatField(null=True)
    quota_minima = models.FloatField(null=True)
    importo = models.FloatField(null=True)
    si = models.BigIntegerField(null=True)
    creato_ms = models.BigIntegerField(db_index=True)
    strategia_autorizzata = models.CharField(max_length=80, blank=True)
    esito_carta = models.CharField(max_length=20, blank=True)
    profitto_carta = models.FloatField(null=True)
    regolato_ms = models.BigIntegerField(null=True)
    nvp_chiusura = models.FloatField(null=True)
    limite_chiusura = models.FloatField(null=True)
    clv_chiusura = models.FloatField(null=True)


class Tentativo(models.Model):
    tentativo = models.BigIntegerField(unique=True)
    ordine = models.CharField(max_length=40, db_index=True)
    cliente = models.CharField(max_length=30, blank=True)
    esito = models.CharField(max_length=30, blank=True)
    motivo = models.CharField(max_length=300, blank=True)
    quota_letta = models.FloatField(null=True)
    quota_ottenuta = models.FloatField(null=True)
    t_inizio_ms = models.BigIntegerField(null=True)
    t_fine_ms = models.BigIntegerField(null=True)
    strategia = models.CharField(max_length=80, blank=True)
    strategia_come = models.CharField(max_length=20, blank=True)


class Giocata(models.Model):
    giocata = models.BigIntegerField(unique=True)
    ordine = models.CharField(max_length=40, db_index=True)
    chiave = models.CharField(max_length=200, blank=True)
    servizio = models.CharField(max_length=20, blank=True)
    tipo = models.CharField(max_length=10, blank=True)
    modo = models.CharField(max_length=4, blank=True)
    strategia = models.CharField(max_length=80, blank=True)
    quota = models.FloatField(null=True)
    importo = models.FloatField(null=True)
    piazzata_ms = models.BigIntegerField(db_index=True)
    esito = models.CharField(max_length=20, blank=True)
    profitto = models.FloatField(null=True)
    unita = models.FloatField(null=True)
    regolata_ms = models.BigIntegerField(null=True)
    riconciliata = models.BooleanField(default=False)


class Gamba(models.Model):
    chiave = models.CharField(max_length=200)
    n = models.PositiveSmallIntegerField()
    si = models.BigIntegerField(null=True)
    eid = models.BigIntegerField(null=True)
    quota = models.FloatField(null=True)
    mti = models.IntegerField(null=True)
    esito = models.CharField(max_length=40, blank=True)
    linea = models.FloatField(null=True)
    partita = models.CharField(max_length=300, blank=True)
    cosa = models.CharField(max_length=300, blank=True)
    nvp_chiusura = models.FloatField(null=True)
    clv_chiusura = models.FloatField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['chiave', 'n'], name='vb_gamba_unica')]


class StrategiaOrdine(models.Model):
    """Un ordine (vero o sulla carta) che rientra nella condizione di una strategia aperta, dalla sua registrazione.
    Lo calcola il PC con la stessa condizione della valutazione (10/12/2026)."""
    strategia = models.CharField(max_length=80, db_index=True)
    ordine = models.CharField(max_length=40, db_index=True)
    # True dalla registrazione (la prova che conta); False prima: backtest, solo per formulare ipotesi (13/12/2026)
    prova = models.BooleanField(default=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['strategia', 'ordine'], name='vb_strategia_ordine_unico')]


# ---------------------------------------------------------------- comandi dal sito e sistema (intervento 5)

class Comando(models.Model):
    """Un comando dato dal pannello sul sito. Il nodo di casa lo va a prendere (Railway non raggiunge mai casa),
    lo controlla come quelli di Telegram e scrive l'esito. Non preso entro 2 minuti: scade."""
    tipo = models.CharField(max_length=40)
    valore = models.TextField(blank=True)               # una strategia nuova porta titolo e condizione (fino a ~600 caratteri)
    gioco = models.BooleanField(default=False)          # comando di gioco: chiesto con il codice a tempo
    stato = models.CharField(max_length=12, default='attesa')  # attesa, preso, fatto, rifiutato, scaduto
    creato_ms = models.BigIntegerField(db_index=True)
    scade_ms = models.BigIntegerField()
    preso_ms = models.BigIntegerField(null=True)
    finito_ms = models.BigIntegerField(null=True)
    esito = models.TextField(blank=True)
    utente = models.CharField(max_length=150, blank=True)
    indirizzo = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ['-creato_ms']


class Macchina(models.Model):
    """Un PC client: esecutore, operaio o entrambi. Entra con un codice usa e getta (se ne tiene solo l'impronta)."""
    nome = models.CharField(max_length=60, unique=True)
    ruolo = models.CharField(max_length=12)             # esecutore, operaio, entrambi
    conto = models.CharField(max_length=60, blank=True)  # per l'esecutore: il punto di gioco (conto o terminale)
    stato = models.CharField(max_length=12, default='in_attesa')  # in_attesa, attiva, revocata
    impronta = models.CharField(max_length=64, blank=True)       # sha256 del codice usa e getta
    codice_scade_ms = models.BigIntegerField(null=True)
    creata_ms = models.BigIntegerField()
    battito_ms = models.BigIntegerField(null=True)
    dettagli = models.JSONField(default=dict, blank=True)  # memoria, schede, rete, lavoro: dal nodo

    class Meta:
        ordering = ['nome']


class Ritmo(models.Model):
    """Ritmo di un sito per TUTTO il sistema (un secchio di gettoni sul nodo), dichiarato dai moduli."""
    sito = models.CharField(max_length=40, unique=True)
    modulo = models.CharField(max_length=40, blank=True)   # concessionario, sharp, generatore
    tipo = models.CharField(max_length=20, blank=True)
    al_minuto = models.FloatField(null=True)
    minimo = models.FloatField(null=True)
    massimo = models.FloatField(null=True)
    uso = models.FloatField(null=True)                 # frazione usata nell'ultima ora
    rifiuti = models.IntegerField(default=0)           # rifiuti del sito nell'ultima ora
    nota = models.CharField(max_length=200, blank=True)
    aggiornato_ms = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['modulo', 'sito']


class Saldo(models.Model):
    """Saldo di un punto di gioco, registrato a ogni lettura (deciso dal titolare il 10/12/2026). Mai nei log."""
    punto = models.CharField(max_length=60, db_index=True)
    euro = models.FloatField()
    letto_ms = models.BigIntegerField(db_index=True)

    class Meta:
        unique_together = [('punto', 'letto_ms')]


# ---------------------------------------------------------------- mappatura Pinnacle → Goldbet (12/12/2026)

class Mappatura(models.Model):
    """Un campionato o una squadra di Pinnacle e il suo nome su Goldbet. La proposta la manda il PC di casa (associazione
    automatica o suggerimento); la scelta è del titolare (conferma, rifiuto, nome scritto a mano) e torna a casa."""
    tipo = models.CharField(max_length=10)                  # lega, squadra
    sport = models.CharField(max_length=30)                 # come lo scrive Pinnacle: Football, Basketball, Tennis, ...
    pinnacle = models.CharField(max_length=200)
    paese = models.CharField(max_length=80, blank=True)     # paese del torneo su Goldbet (solo leghe)
    proposta = models.CharField(max_length=200, blank=True)  # nome Goldbet proposto da casa
    origine = models.CharField(max_length=20, blank=True)   # automatica, alias, imparata, suggerita, nessuna
    fiducia = models.FloatField(null=True)                  # 0-1: quanto la proposta somiglia
    candidati = models.JSONField(default=list, blank=True)  # altri nomi Goldbet possibili (per scegliere a mano)
    esempi = models.JSONField(default=list, blank=True)     # partite trovate: dove, torneo, partita, inizio_ms
    tornei_gb = models.JSONField(default=list, blank=True)  # tornei Goldbet della competizione di una squadra («Nazione · Torneo»)
    dettagli = models.JSONField(default=dict, blank=True)   # 26/12/2026: ciò che i due siti dicono, prove usate, motivo se manca
    nota = models.TextField(blank=True)                    # 26/12/2026: intera (prima tagliata a 300 caratteri)
    scelta = models.CharField(max_length=200, blank=True)   # nome Goldbet scelto dal titolare
    scelta_paese = models.CharField(max_length=80, blank=True)
    come = models.CharField(max_length=12, blank=True)      # confermata, manuale (con scelta)
    rifiutate = models.JSONField(default=list, blank=True)  # nomi Goldbet rifiutati dal titolare
    visto_ms = models.BigIntegerField(default=0)
    deciso_ms = models.BigIntegerField(null=True)
    utente = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ['tipo', 'sport', 'pinnacle']
        constraints = [models.UniqueConstraint(fields=['tipo', 'sport', 'pinnacle'], name='vb_mappatura_unica')]


class MappaturaElenco(models.Model):
    """L'elenco Goldbet mandato da casa con le proposte: tornei per sport e nazione, partite lette per sport e torneo."""
    dati = models.JSONField(default=dict, blank=True)
    aggiornato_ms = models.BigIntegerField(default=0)
