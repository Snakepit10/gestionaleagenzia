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
