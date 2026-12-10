import gzip
import json
import time

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from . import totp
from .models import Istantanea, SecondoFattore

CHIAVE = 'k' * 40


def pacchetto(nome, contenuto: bytes, tipo='json', creato_ms=1234):
    testa = json.dumps({'nome': nome, 'tipo': tipo, 'creato_ms': creato_ms}).encode()
    return gzip.compress(testa + b'\n' + contenuto)


@override_settings(VALUEBET_CHIAVE=CHIAVE, VALUEBET_UTENTI=[])
class Ricevi(TestCase):
    def manda(self, corpo, chiave=CHIAVE):
        return self.client.post('/valuebet/api/ricevi/', data=corpo, content_type='application/octet-stream',
                                HTTP_AUTHORIZATION=f'Bearer {chiave}')

    def test_chiave_sbagliata_rifiutata(self):
        self.assertEqual(self.manda(pacchetto('stato', b'{}'), 'x' * 40).status_code, 401)
        self.assertFalse(Istantanea.objects.exists())

    @override_settings(VALUEBET_CHIAVE='')
    def test_senza_chiave_sul_sito_niente(self):
        self.assertEqual(self.manda(pacchetto('stato', b'{}'), '').status_code, 401)

    def test_nome_sconosciuto_e_json_rotto(self):
        self.assertEqual(self.manda(pacchetto('altro', b'{}')).status_code, 400)
        self.assertEqual(self.manda(pacchetto('stato', b'{rotto')).status_code, 400)

    def test_salva_e_sovrascrive(self):
        self.assertEqual(self.manda(pacchetto('stato', b'{"a":1}')).status_code, 200)
        self.assertEqual(self.manda(pacchetto('stato', b'{"a":2}', creato_ms=99)).status_code, 200)
        ist = Istantanea.objects.get(nome='stato')
        self.assertEqual(gzip.decompress(bytes(ist.dati)), b'{"a":2}')
        self.assertEqual(ist.creata_ms, 99)


class Codici(TestCase):
    def test_rfc6238(self):
        # vettore di prova dell'RFC 6238 (SHA-1, 59 s -> 94287082, ultime 6 cifre)
        s = __import__('base64').b32encode(b'12345678901234567890').decode()
        self.assertEqual(totp.codice(s, 59 // 30), '287082')

    def test_un_codice_vale_una_volta(self):
        s = totp.nuovo_segreto()
        adesso = 1_800_000_000
        c = totp.codice(s, adesso // 30)
        passo = totp.verifica(s, c, adesso)
        self.assertIsNotNone(passo)
        self.assertIsNone(totp.verifica(s, c, adesso, ultimo_passo=passo))


@override_settings(VALUEBET_CHIAVE=CHIAVE, VALUEBET_UTENTI=[])
class Accesso(TestCase):
    def setUp(self):
        self.capo = User.objects.create_superuser('capo', 'c@example.com', 'pw-lunga-123')
        self.operatore = User.objects.create_user('op', 'o@example.com', 'pw-lunga-123')
        Istantanea.objects.create(nome='pagina', tipo='html', dati=gzip.compress(
            '<html><head><title>p</title></head><body>pannello</body></html>'.encode()), byte=10)
        Istantanea.objects.create(nome='stato', dati=gzip.compress(b'{"ok":1}'), byte=8, creata_ms=5)

    def entra_con_codice(self):
        self.client.login(username='capo', password='pw-lunga-123')
        self.client.get('/valuebet/codice/')
        sf = SecondoFattore.objects.get(utente=self.capo)
        return self.client.post('/valuebet/codice/', {'codice': totp.codice(sf.segreto, int(time.time() // 30))})

    def test_anonimo_va_al_login(self):
        r = self.client.get('/valuebet/')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/accounts/login/', r['Location'])

    def test_non_superuser_respinto(self):
        self.client.login(username='op', password='pw-lunga-123')
        self.assertEqual(self.client.get('/valuebet/').status_code, 403)
        self.assertEqual(self.client.get('/valuebet/dati/stato/').status_code, 403)

    def test_senza_codice_niente_dati(self):
        self.client.login(username='capo', password='pw-lunga-123')
        self.assertRedirects(self.client.get('/valuebet/'), '/valuebet/codice/', fetch_redirect_response=False)
        self.assertEqual(self.client.get('/valuebet/dati/stato/').status_code, 401)

    def test_codice_sbagliato_e_blocco(self):
        self.client.login(username='capo', password='pw-lunga-123')
        self.client.get('/valuebet/codice/')
        for _ in range(5):
            self.client.post('/valuebet/codice/', {'codice': '000000'})
        sf = SecondoFattore.objects.get(utente=self.capo)
        self.assertIsNotNone(sf.bloccato_fino)
        giusto = totp.codice(sf.segreto, int(time.time() // 30))
        r = self.client.post('/valuebet/codice/', {'codice': giusto})
        self.assertEqual(r.status_code, 200)  # bloccato: resta sulla pagina del codice
        self.assertEqual(self.client.get('/valuebet/').status_code, 302)

    def test_con_codice_pagina_e_dati(self):
        self.assertRedirects(self.entra_con_codice(), '/valuebet/', fetch_redirect_response=False)
        r = self.client.get('/valuebet/')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('sola lettura', html)
        self.assertLess(html.index('window.fetch'), html.index('pannello'))
        r = self.client.get('/valuebet/dati/stato/')
        self.assertEqual(r['Content-Encoding'], 'gzip')
        self.assertEqual(gzip.decompress(r.content), b'{"ok":1}')
        self.assertEqual(self.client.get('/valuebet/dati/stato/', HTTP_IF_NONE_MATCH=r['ETag']).status_code, 304)
        self.assertEqual(self.client.get('/valuebet/dati/pagina/').status_code, 404)
        self.assertEqual(self.client.get('/valuebet/dati/ordine/').status_code, 404)

    def test_la_chiave_non_si_vede_dopo_attivazione(self):
        self.entra_con_codice()
        sf = SecondoFattore.objects.get(utente=self.capo)
        self.client.post('/valuebet/esci/')
        self.assertNotIn(sf.segreto, self.client.get('/valuebet/codice/').content.decode())

    @override_settings(VALUEBET_UTENTI=['altro'])
    def test_elenco_utenti(self):
        self.client.login(username='capo', password='pw-lunga-123')
        self.assertEqual(self.client.get('/valuebet/codice/').status_code, 403)


@override_settings(VALUEBET_CHIAVE=CHIAVE)
class Magazzino(TestCase):
    """Righe del registro dal PC di casa (10/12/2026)."""

    def manda(self, tabella, righe, chiave=CHIAVE):
        corpo = gzip.compress(json.dumps({'tabella': tabella, 'righe': righe}).encode())
        return self.client.post('/valuebet/api/righe/', data=corpo, content_type='application/octet-stream',
                                HTTP_AUTHORIZATION=f'Bearer {chiave}')

    def giocata(self, **k):
        return {'giocata': 1, 'ordine': 10, 'chiave': 'PM|PT1|2|0|0', 'servizio': 'ev_alpha', 'tipo': 'singola', 'modo': 'PM',
                'strategia': 'ag-x', 'quota': 2.0, 'importo': 5.0, 'piazzata_ms': 1000, 'esito': 'vinta', 'profitto': 5.0,
                'unita': 1.0, 'regolata_ms': 2000, 'riconciliata': True, **k}

    def test_chiave_e_campi(self):
        from .models import Giocata
        self.assertEqual(self.manda('giocata', [self.giocata()], 'x' * 40).status_code, 401)
        self.assertEqual(self.manda('giocata', [self.giocata(saldo=3)]).status_code, 400)      # campo sconosciuto
        self.assertEqual(self.manda('altro', []).status_code, 400)
        self.assertFalse(Giocata.objects.exists())
        self.assertEqual(self.client.get('/valuebet/api/totali/').status_code, 401)

    def test_due_volte_si_aggiorna(self):
        from .models import Giocata, Gamba
        self.assertEqual(self.manda('giocata', [self.giocata(esito='in_attesa', profitto=None, unita=None)]).status_code, 200)
        self.assertEqual(self.manda('giocata', [self.giocata(), self.giocata(giocata=2, servizio='betburger', profitto=-5.0, unita=-1.0, esito='persa')]).json()['scritte'], 2)
        self.assertEqual(Giocata.objects.count(), 2)
        self.assertEqual(Giocata.objects.get(giocata=1).esito, 'vinta')
        self.manda('gamba', [{'chiave': 'PM|PTMa', 'n': 0, 'si': 1, 'quota': 2.0, 'esito': None}])
        self.manda('gamba', [{'chiave': 'PM|PTMa', 'n': 0, 'si': 1, 'quota': 2.1}])
        self.assertEqual(Gamba.objects.get().quota, 2.1)
        t = self.client.get('/valuebet/api/totali/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}').json()
        self.assertEqual((t['giocata']['righe'], t['giocata']['profitto'], t['giocata']['unita']), (2, 0.0, 0.0))
        self.assertEqual(t['giocata']['per_servizio']['ev_alpha'], {'righe': 1, 'profitto': 5.0, 'unita': 1.0})
