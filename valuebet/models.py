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
