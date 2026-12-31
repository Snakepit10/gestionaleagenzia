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
        for u in ('/valuebet/giocate/', '/valuebet/strategie/', '/valuebet/backtest/', '/valuebet/comandi/', '/valuebet/sistema/'):
            self.assertEqual(self.client.get(u).status_code, 403, u)

    def test_basta_il_login_per_entrare(self):
        """Codice a tempo all'ingresso tolto dal titolare il 10/12/2026: resta per i comandi di gioco."""
        self.client.login(username='capo', password='pw-lunga-123')
        self.assertEqual(self.client.get('/valuebet/').status_code, 200)
        self.assertEqual(self.client.get('/valuebet/dati/stato/').status_code, 200)
        self.assertNotIn('attivalo una volta', self.client.get('/valuebet/comandi/').content.decode())
        self.assertNotIn('name="codice"', self.client.get('/valuebet/comandi/').content.decode())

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
        self.assertFalse(SecondoFattore.objects.get(utente=self.capo).attivo)

    def test_con_codice_pagina_e_dati(self):
        self.assertRedirects(self.entra_con_codice(), '/valuebet/comandi/', fetch_redirect_response=False)
        r = self.client.get('/valuebet/casa/')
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


@override_settings(VALUEBET_CHIAVE=CHIAVE, VALUEBET_UTENTI=[])
class Pannello(TestCase):
    """Pagine del pannello sul magazzino (intervento 5): gruppi e vero/carta mai sommati."""

    def setUp(self):
        from .models import Giocata, Ordine, Segnale, Strategia
        self.capo = User.objects.create_superuser('capo', 'c@example.com', 'pw-lunga-123')
        self.client.login(username='capo', password='pw-lunga-123')
        self.client.get('/valuebet/codice/')
        sf = SecondoFattore.objects.get(utente=self.capo)
        self.client.post('/valuebet/codice/', {'codice': totp.codice(sf.segreto, int(time.time() // 30))})
        adesso = int(time.time() * 1000)
        Strategia.objects.create(nome='EV Alpha', titolo='EV Alpha · tutto', autorizzata_ms=1)
        for i, (modo, tipo, esito, u) in enumerate([('PM', 'singola', 'W', 0.8), ('PM', 'singola', 'L', -1.0),
                                                     ('LV', 'singola', 'W', 5.0), ('PM', 'multipla', 'L', -1.0)]):
            k = f'{modo}|{i}'
            Segnale.objects.create(chiave=k, servizio='ev_alpha', modo=modo, tipo=tipo, sport='CAL', mercato='1X2-1',
                                   evento=f'Partita {i}', rilevato_ms=adesso - 1000)
            Ordine.objects.create(ordine=f'o{i}', chiave=k, modalita='reale', creato_ms=adesso - 900, clv_chiusura=0.02, nvp_chiusura=1.9)
            Giocata.objects.create(giocata=i, ordine=f'o{i}', chiave=k, servizio='ev_alpha', tipo=tipo, modo=modo,
                                   strategia='EV Alpha', quota=1.8, importo=1, piazzata_ms=adesso - 800, esito=esito,
                                   profitto=u, unita=u)
        for i, (modo, u) in enumerate([('PM', 0.5), ('PM', -1.0), ('LV', 9.0)]):
            k = f'C{modo}|{i}'
            Segnale.objects.create(chiave=k, servizio='betburger', modo=modo, tipo='singola', sport='BAS', mercato='OU-TO',
                                   quota_gb=2.0, rilevato_ms=adesso - 1000)
            Ordine.objects.create(ordine=f'c{i}', chiave=k, modalita='simulazione', creato_ms=adesso - 900, importo=20,
                                  esito_carta='W' if u > 0 else 'L', profitto_carta=u * 20, quota_chiesta=2.0)

    def test_giocate_solo_del_gruppo(self):
        r = self.client.get('/valuebet/?g=pm-s&p=tutto')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('−0,2', html)          # 0,8 − 1,0: solo prematch singole
        self.assertNotIn('+4,8', html)       # mai insieme al live
        r = self.client.get('/valuebet/?g=lv-s&p=tutto')
        self.assertIn('+5,0', r.content.decode())

    def test_lista_filtri(self):
        r = self.client.get('/valuebet/giocate/?g=pm-s&p=tutto&esito=W')
        html = r.content.decode()
        self.assertIn('Partita 0', html)
        self.assertNotIn('Partita 1', html)

    def test_strategia(self):
        r = self.client.get('/valuebet/strategie/?g=pm-s&s=EV+Alpha')
        self.assertEqual(r.status_code, 200)
        self.assertIn('fascia della fortuna', r.content.decode())

    def test_analisi_delle_giocate(self):
        r = self.client.get('/valuebet/giocate/analisi/?g=pm-s&p=tutto&r=mercato&c=quota')
        self.assertEqual(r.status_code, 200)
        html = r.content.decode()
        self.assertIn('1X2', html)
        self.assertIn('1,8–2,1', html)               # quota 1,8: fascia da 1,8 compreso
        self.assertIn('Per strategia', html)
        self.assertIn('2 giocate chiuse con questi filtri', html)   # grafico delle unità: prematch singole
        self.assertIn('clipPath', html)
        html = self.client.get('/valuebet/giocate/analisi/?g=pm-s&p=tutto&strategia=EV+Alpha&sport=CAL&sport=BAS').content.decode()
        self.assertIn('2 giocate chiuse con questi filtri', html)   # scelta multipla
        self.assertIn('Avanzate', html)
        r = self.client.get('/valuebet/giocate/analisi/?g=pm-s&p=tutto&qmin=2')
        self.assertIn('Nessuna giocata chiusa', r.content.decode())

    def test_matrice_somma_le_celle(self):
        from . import conti
        righe = [{'chiusa': True, 'unita': u, 'sport': s, 'quota': q} for u, s, q in
                 [(1.0, 'CAL', 1.9), (-1.0, 'CAL', 1.9), (0.5, 'BAS', 3.0), (2.0, 'BAS', 1.2)]]
        m = conti.matrice(righe, 'sport', 'quota')
        self.assertEqual(m['tot']['n'], 4)
        self.assertAlmostEqual(m['tot']['unita'], 2.5)
        self.assertEqual([x['nome'] for x in m['righe']], ['Calcio', 'Basket'])
        cal = m['righe'][0]
        self.assertEqual(cal['celle'][m['colonne'].index('1,8–2,1')]['n'], 2)
        self.assertEqual(conti.nome_mercato('Total \u00b7 Over 2.5'), 'Under/Over')
        self.assertEqual(conti.nome_mercato('Esito finale 1T \u00b7 1'), '1X2 1° tempo')

    def test_tutte_le_strategie_con_i_loro_ordini(self):
        from . import magazzino
        from .models import Strategia
        Strategia.objects.create(nome='ag-senza-giocate', titolo='Strategia senza giocate')
        Strategia.objects.create(nome='ag-vecchia', titolo='Strategia ritirata', stato='ritirata')
        righe = [{'strategia': 'ag-senza-giocate', 'ordine': 'c0'}, {'strategia': 'ag-senza-giocate', 'ordine': 'c1'}]
        magazzino.scrivi('strategia_ordine', righe)
        magazzino.scrivi('strategia_ordine', righe)          # due volte: nessun doppione
        magazzino.scrivi('strategia_ordine', [{'strategia': 'ag-vecchia', 'ordine': 'c0'}])
        r = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto')
        html = r.content.decode()
        self.assertIn('Strategia senza giocate', html)
        self.assertNotIn('Strategia ritirata', html)
        self.assertIn('Strategia ritirata', self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&tutte=1').content.decode())
        r = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-senza-giocate&vista=ordini')
        html = r.content.decode()
        self.assertIn('Ordini (2)', html)
        self.assertIn('−0,5', html)                           # carta: +0,5 − 1,0
        self.assertIn('Matrice sulla carta', html)
        self.assertIn('Nessun ordine regolato prima della registrazione', html)

    def test_backtest_separato_dalla_prova(self):
        """13/12/2026: gli ordini di prima della registrazione sono il backtest, mai sommati alla prova."""
        from . import magazzino
        from .models import Strategia
        Strategia.objects.create(nome='ag-bt', titolo='Con backtest')
        magazzino.scrivi('strategia_ordine', [{'strategia': 'ag-bt', 'ordine': 'c0', 'prova': 0},
                                              {'strategia': 'ag-bt', 'ordine': 'c1', 'prova': 0}])
        elenco = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto').content.decode()
        self.assertIn('backtest 2', elenco)
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-bt&vista=ordini').content.decode()
        self.assertIn('Backtest: prima della registrazione', html)
        self.assertIn('Ordini (0)', html)                     # la prova resta vuota
        self.assertIn('prova ancora vuota', html)

    def test_filtri_della_strategia_a_parole_e_modifica(self):
        """13/12/2026: cliccando una strategia si vedono i suoi filtri; «Modifica i filtri» apre il Backtest già impostato
        e la versione nuova tiene anche le condizioni che non sono filtri."""
        import json as _j
        from urllib.parse import unquote
        from .models import Comando, Strategia
        Strategia.objects.create(nome='ag-calo', titolo='Calo forte', condizione="s.modo = 'PM' AND s.tipo = 'singola' AND "
                                 "s.servizio IN ('cali', 'ascolto') AND s.sport = 'CAL' AND s.calo_pct >= 10 AND s.limite_pin < 500")
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-calo').content.decode()
        self.assertIn('Filtri impostati', html)
        for t in ('Prematch', 'singole', 'Calcio', 'da 10 punti', 'limite Pinnacle al segnale &lt; 500', 'Modifica i filtri'):
            self.assertIn(t, html)
        import re
        link = unquote(re.search(r'href="(/valuebet/backtest/\?[^"]*versione_di[^"]*)"', html).group(1).replace('&amp;', '&'))
        self.assertIn('versione_di=ag-calo', link)
        self.assertIn('sport=CAL', link)
        self.assertIn('cp_min=10', link)
        bt = self.client.get(link).content.decode()
        self.assertIn('Stai modificando', bt)
        self.assertIn('Calo forte v2', bt)
        q = link.split('?', 1)[1].replace('sport=CAL', 'sport=BAS')
        self.client.post('/valuebet/strategie/nuova/', {'q': q, 'titolo': 'Calo forte basket', 'versione_di': 'ag-calo',
                                                        'resto': 's.limite_pin < 500'})
        v = _j.loads(Comando.objects.order_by('-pk').first().valore)
        self.assertEqual(v['versione_di'], 'ag-calo')
        self.assertIn("s.sport IN ('BAS')", v['condizione'])
        self.assertIn('s.calo_pct >= 10', v['condizione'])
        self.assertTrue(v['condizione'].endswith('AND s.limite_pin < 500'))

    def test_strategie_solo_della_categoria(self):
        from .models import Strategia
        Strategia.objects.create(nome='ag-solo-pm', titolo='Solo prematch', condizione="s.modo = 'PM'")
        Strategia.objects.create(nome='ag-solo-lv', titolo='Solo live', condizione="s.modo = 'LV'")
        from . import magazzino
        magazzino.scrivi('strategia_ordine', [{'strategia': 'ag-solo-pm', 'ordine': 'c0'}, {'strategia': 'ag-solo-lv', 'ordine': 'c2'}])
        pm = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto').content.decode()
        lv = self.client.get('/valuebet/strategie/?g=lv-s&p=tutto').content.decode()
        self.assertIn('Solo prematch', pm)
        self.assertNotIn('Solo live', pm)
        self.assertIn('Solo live', lv)
        self.assertNotIn('Solo prematch', lv)
        self.assertNotIn('Solo prematch', self.client.get('/valuebet/strategie/?g=pm-m&p=tutto').content.decode())
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-solo-pm&sport=CAL').content.decode()
        self.assertIn('Ordini (0)', html)                     # filtro sport: l'ordine c0 è di basket

    def test_ordini_ripetuti_sulla_stessa_partita_e_mercato(self):
        from .models import Ordine, Segnale
        import time as _t
        adesso = int(_t.time() * 1000)
        for i, (merc, u) in enumerate([('OU-TO', 1.0), ('OU-TU', -1.0), ('OU-TO', 1.0)]):   # Over, Under, Over su un'altra linea
            k = f'RPM|{i}'
            Segnale.objects.create(chiave=k, servizio='betburger', modo='PM', tipo='singola', sport='TEN', mercato=merc,
                                   evento='A - B', quota_gb=2.0, rilevato_ms=adesso - 500 + i)
            Ordine.objects.create(ordine=f'r{i}', chiave=k, modalita='simulazione', creato_ms=adesso - 400 + i, importo=1,
                                  esito_carta='W' if u > 0 else 'L', profitto_carta=u, quota_chiesta=2.0)
        html = self.client.get('/valuebet/backtest/?g=pm-s&sport=TEN').content.decode()
        self.assertIn('ordini ripetuti su altre linee tolti: 1', html)   # solo il secondo Over
        self.assertIn('Il lato opposto resta', html)
        from . import conti
        self.assertEqual(conti.direzione('Total · Over 164.5'), conti.direzione('Total · Over 165.5'))
        self.assertNotEqual(conti.direzione('Total · Over 164.5'), conti.direzione('Total · Under 164.5'))
        self.assertEqual(conti.direzione('Handicap · Roma -1.5'), 'Handicap · Roma')
        self.assertNotEqual(conti.direzione('F-F1'), conti.direzione('F-F2'))
        html = self.client.get('/valuebet/backtest/?g=pm-s&sport=TEN&rip=1').content.decode()
        self.assertIn('Mostrati anche gli ordini ripetuti', html)

    def test_backtest_solo_carta_del_gruppo(self):
        r = self.client.get('/valuebet/backtest/?g=pm-s')
        html = r.content.decode()
        self.assertIn('−0,5', html)          # 0,5 − 1,0 sulla carta prematch
        self.assertNotIn('+8,5', html)       # il live resta fuori
        self.assertEqual(self.client.get('/valuebet/backtest/?g=pm-s&sport=CAL').status_code, 200)

    def test_backtest_scelta_multipla_e_avanzate(self):
        from .models import Segnale
        Segnale.objects.filter(chiave='CPM|0').update(pct_surebet=2.5, periodo=0)
        Segnale.objects.filter(chiave='CPM|1').update(pct_surebet=0.4, periodo=1)
        html = self.client.get('/valuebet/backtest/?g=pm-s&sport=BAS&sport=CAL').content.decode()
        self.assertIn('−0,5', html)                           # tutti e due gli ordini prematch
        html = self.client.get('/valuebet/backtest/?g=pm-s&sb_min=1').content.decode()
        self.assertIn('+0,5', html)                           # solo quello con la surebet al 2,5%
        self.assertIn('1 attivo', html)                       # le avanzate restano aperte e dicono quanti filtri
        html = self.client.get('/valuebet/backtest/?g=pm-s&periodo=1').content.decode()
        self.assertIn('−1,0', html)
        self.assertNotIn('Giorno della settimana', html)
        html = self.client.get('/valuebet/backtest/?g=pm-s&sport=BAS&sport=CAL&sb_min=1').content.decode()
        self.assertIn('href="?g=pm-s&amp;sport=CAL&amp;sb_min=1"', html)      # toglie solo «sport: Basket»
        self.assertIn('href="?g=pm-s&amp;sport=BAS&amp;sport=CAL"', html)     # toglie solo la surebet

    def test_comandi_e_sistema(self):
        for u in ('/valuebet/comandi/', '/valuebet/sistema/'):
            self.assertEqual(self.client.get(u).status_code, 200)

    def codice_nuovo(self):
        """Un codice a tempo non ancora usato (il passo successivo: la verifica ammette uno avanti)."""
        sf = SecondoFattore.objects.get(utente=self.capo)
        return totp.codice(sf.segreto, sf.ultimo_passo + 1)

    def test_comando_senza_codice_ma_con_le_regole(self):
        """Codice a tempo tolto dai comandi dal titolare il 10/12/2026: restano login e controllo dei valori."""
        from .models import Comando
        self.client.post('/valuebet/comandi/', {'tipo': 'importo', 'valore': '9999'})
        self.assertEqual(Comando.objects.count(), 0)            # valore fuori regola
        self.client.post('/valuebet/comandi/', {'tipo': 'testo_libero', 'valore': '/ferma'})
        self.assertEqual(Comando.objects.count(), 0)
        self.client.post('/valuebet/comandi/', {'tipo': 'importo', 'valore': '5'})
        c = Comando.objects.get()
        self.assertEqual((c.tipo, c.valore, c.gioco, c.stato), ('importo', '5', True, 'attesa'))
        anon = self.client_class()
        anon.post('/valuebet/comandi/', {'tipo': 'importo', 'valore': '6'})
        self.assertEqual(Comando.objects.count(), 1)            # senza login niente

    def test_metti_in_prova_e_versione_nuova(self):
        import json as _j
        from .models import Comando, Segnale
        Segnale.objects.create(chiave='PMX|1', modo='PM', tipo='singola', sport='CAL', mercato='OU-TO', rilevato_ms=1, servizio='betburger')
        Segnale.objects.create(chiave='PMX|2', modo='PM', tipo='singola', sport='CAL', mercato='Total · Over 2.5', rilevato_ms=1, servizio='ev_alpha')
        html = self.client.get('/valuebet/backtest/?g=pm-s&sport=CAL&mercato=Under/Over&qmin=2').content.decode()
        self.assertIn("s.modo = &#x27;PM&#x27; AND s.tipo = &#x27;singola&#x27; AND s.servizio IN", html)
        self.assertIn('o.quota_chiesta &gt;= 2', html)
        self.client.post('/valuebet/strategie/nuova/', {'q': 'g=pm-s&sport=CAL&mercato=Under/Over&qmin=2', 'titolo': 'Calcio over'})
        c = Comando.objects.get()
        v = _j.loads(c.valore)
        self.assertEqual((c.tipo, c.gioco, v['titolo'], v['versione_di']), ('strategia_nuova', False, 'Calcio over', None))
        self.assertIn("s.mercato LIKE 'OU-%' OR s.mercato LIKE 'Total ·%'", v['condizione'])
        self.assertIn("s.servizio IN ('betburger', 'ev_alpha')", v['condizione'])     # tutti, come nel Backtest
        # un filtro noto solo dopo il segnale non entra in una strategia
        self.client.post('/valuebet/strategie/nuova/', {'q': 'g=pm-s&clv_min=1', 'titolo': 'Con CLV'})
        self.assertEqual(Comando.objects.count(), 1)
        # modifica: versione nuova di una strategia registrata, condizione scritta
        from .models import Strategia
        Strategia.objects.create(nome='ag-titolare-prova2', titolo='Prova 2', condizione="s.modo = 'PM'")
        self.client.post('/valuebet/strategie/nuova/', {'versione_di': 'ag-titolare-prova2', 'titolo': 'Prova 3',
                                                        'condizione': "s.modo = 'PM' AND s.quota_gb >= 2.5"})
        self.assertEqual(Comando.objects.count(), 2)
        self.assertEqual(_j.loads(Comando.objects.order_by('-pk').first().valore)['versione_di'], 'ag-titolare-prova2')
        self.client.post('/valuebet/strategie/nuova/', {'versione_di': 'non-esiste', 'titolo': 'X y z', 'condizione': 's.sport = 1'})
        self.assertEqual(Comando.objects.count(), 2)

    def test_senza_importo_proprio_si_vede_la_base(self):
        """13/12/2026: una strategia senza importo suo gioca la base delle puntate (5 €): la pagina lo dice."""
        from .models import Strategia
        Istantanea.objects.update_or_create(nome='stato', defaults={
            'dati': gzip.compress(b'{"online": {"limiti": {"importo_eur": 5}}}'), 'byte': 40, 'creata_ms': 5})
        Strategia.objects.create(nome='ag-senza-importo', titolo='Senza importo', condizione="s.servizio = 'ascolto'", autorizzata_ms=5)
        Strategia.objects.create(nome='ag-a-uno', titolo='A un euro', condizione="s.servizio = 'ascolto'", autorizzata_ms=5, importo_eur=1)
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-senza-importo').content.decode()
        self.assertIn('5 € base', html)
        self.assertIn('adesso <b>5 €</b>', html)
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-a-uno').content.decode()
        self.assertIn('Gioca <b>1 €</b> a giocata', html)
        # un comando rifiutato dal nodo si vede, con il motivo
        from .models import Comando
        Comando.objects.create(tipo='togli', valore='ag-a-uno', stato='rifiutato', creato_ms=1, scade_ms=2,
                               esito='Errore sul nodo (TimeoutError)')
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-a-uno').content.decode()
        self.assertIn('non è stato eseguito', html)
        self.assertIn('TimeoutError', html)

    def test_strategia_nuova_senza_ordini_visibile_con_interruttore_e_importo(self):
        """11/12/2026: una strategia appena nata si vede anche senza ordini; importo e interruttore dal sito."""
        import json as _j
        from .models import Comando, Strategia
        Strategia.objects.create(nome='ag-ascolto-sopra-3', titolo='Ascolto sopra il 3%', condizione="s.servizio = 'ascolto' AND s.pct_surebet > 3")
        Strategia.objects.create(nome='ag-solo-lv-nuova', titolo='Solo live nuova', condizione="s.modo = 'LV' AND s.sport = 'TEN'")
        pm = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto').content.decode()
        self.assertIn('Ascolto sopra il 3%', pm)
        self.assertNotIn('Solo live nuova', pm)
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-ascolto-sopra-3').content.decode()
        self.assertIn('Non autorizzata: solo carta', html)
        self.assertIn('Nuova strategia', html)
        # interruttore: autorizza, poi l'esito dal nodo riporta la strategia aggiornata
        self.client.post('/valuebet/strategie/comando/', {'nome': 'ag-ascolto-sopra-3', 'azione': 'interruttore', 'autorizza': '1'})
        c = Comando.objects.get()
        self.assertEqual((c.tipo, c.valore), ('autorizza', 'ag-ascolto-sopra-3'))
        self.assertIn('in invio', self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-ascolto-sopra-3').content.decode())
        anon = self.client_class()
        anon.get('/valuebet/api/comandi/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        riga = {'nome': 'ag-ascolto-sopra-3', 'titolo': 'Ascolto sopra il 3%', 'condizione': "s.servizio = 'ascolto' AND s.pct_surebet > 3",
                'stato': 'aperta', 'genitore': None, 'proposta_da': 'titolare', 'registrata_ms': 1, 'autorizzata_ms': 5, 'importo_eur': 3}
        r = anon.post(f'/valuebet/api/comandi/{c.pk}/esito/', data=json.dumps({'ok': True, 'testo': 'Autorizzata', 'strategia': riga}),
                      content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.status_code, 200)
        st = Strategia.objects.get(nome='ag-ascolto-sopra-3')
        self.assertEqual((st.autorizzata_ms, st.importo_eur), (5, 3))
        html = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-ascolto-sopra-3').content.decode()
        self.assertIn('Autorizzata: gioca', html)
        self.assertIn('value="3"', html)
        # importo: valido e no
        self.client.post('/valuebet/strategie/comando/', {'nome': 'ag-ascolto-sopra-3', 'azione': 'importo', 'importo': '5'})
        self.assertEqual(Comando.objects.order_by('-pk').first().valore, 'ag-ascolto-sopra-3|5')
        self.client.post('/valuebet/strategie/comando/', {'nome': 'ag-ascolto-sopra-3', 'azione': 'importo', 'importo': ''})
        self.assertEqual(Comando.objects.order_by('-pk').first().valore, 'ag-ascolto-sopra-3|uguale')
        n = Comando.objects.count()
        self.client.post('/valuebet/strategie/comando/', {'nome': 'ag-ascolto-sopra-3', 'azione': 'importo', 'importo': '900'})
        self.client.post('/valuebet/strategie/comando/', {'nome': 'non-esiste', 'azione': 'interruttore', 'autorizza': '1'})
        self.assertEqual(Comando.objects.count(), n)
        # creazione con importo e autorizzazione
        self.client.post('/valuebet/strategie/nuova/', {'q': 'g=pm-s&sport=CAL', 'titolo': 'Calcio', 'importo': '2', 'autorizza': '1'})
        v = _j.loads(Comando.objects.order_by('-pk').first().valore)
        self.assertEqual((v['importo'], v['autorizza']), (2, True))
        self.client.post('/valuebet/strategie/nuova/', {'q': 'g=pm-s&sport=CAL', 'titolo': 'Calcio 2'})
        v = _j.loads(Comando.objects.order_by('-pk').first().valore)
        self.assertEqual((v['importo'], v['autorizza']), (None, False))

    def test_strategia_senza_storico_con_campi_vuoti_del_pc(self):
        """11/12/2026: il conto del PC di una strategia senza storico ha campi vuoti: la pagina non deve andare in 500."""
        from unittest import mock
        from .models import Strategia
        from .templatetags import vb
        Strategia.objects.create(nome='ag-vuota', titolo='Vuota', condizione="s.servizio = 'ascolto'")
        vuoto = {'ag-vuota': {'giocate': '', 'roi_scudo': '', 'giocate_scudo': '', 'z_scudo': '', 'verdetto': 'in attesa del PC'}}
        with mock.patch('valuebet.conti.valutazione_pc', return_value=vuoto):
            r = self.client.get('/valuebet/strategie/?g=pm-s&p=tutto&s=ag-vuota')
        self.assertEqual(r.status_code, 200)
        self.assertEqual((vb.intero(''), vb.num('x'), vb.pct(''), vb.segno(''), vb.pct100(''), vb.num0(None)), ('—',) * 3 + ('', '—', '—'))
        self.assertEqual(vb.intero(1234.0), '1.234')

    def test_ritiro_da_casa_esito_e_scadenza(self):
        from . import comandi as cmd
        from .models import Comando
        c = cmd.crea('autorizza', 'EV Alpha', 'capo')
        vecchio = cmd.crea('puntate_ferma', '', 'capo')
        Comando.objects.filter(pk=vecchio.pk).update(scade_ms=1)
        anon = self.client_class()
        self.assertEqual(anon.get('/valuebet/api/comandi/').status_code, 401)
        r = anon.get('/valuebet/api/comandi/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}').json()
        self.assertEqual([x['id'] for x in r['comandi']], [c.pk])
        self.assertEqual(anon.get('/valuebet/api/comandi/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}').json()['comandi'], [])
        self.assertEqual(Comando.objects.get(pk=vecchio.pk).stato, 'scaduto')
        r = anon.post(f'/valuebet/api/comandi/{c.pk}/esito/', data=json.dumps({'ok': True, 'testo': 'fatto'}),
                      content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Comando.objects.get(pk=c.pk).stato, 'fatto')
        r = anon.post(f'/valuebet/api/comandi/{c.pk}/esito/', data=json.dumps({'ok': False}),
                      content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.status_code, 409)                     # un esito solo

    def test_pc_nuovo_codice_una_volta_e_ritmo_senza_codice(self):
        from .models import Comando, Macchina, Ritmo
        r = self.client.post('/valuebet/sistema/', {'azione': 'aggiungi', 'nome': 'ufficio-2', 'ruolo': 'operaio'},
                             follow=True)
        m = Macchina.objects.get(nome='ufficio-2')
        html = r.content.decode()
        import re
        codice = re.search(r'([A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4})', html).group(1)
        from . import comandi as cmd
        self.assertEqual(m.impronta, cmd.impronta(codice))
        self.assertNotIn(codice, Comando.objects.get(tipo='macchina_aggiungi').valore)
        self.assertNotIn(codice, self.client.get('/valuebet/sistema/').content.decode())   # mostrato una volta
        self.client.post('/valuebet/sistema/', {'azione': 'aggiungi', 'nome': 'cassa', 'ruolo': 'esecutore'})
        self.assertFalse(Macchina.objects.filter(nome='cassa').exists())   # l'esecutore vuole il punto di gioco
        anon = self.client_class()
        corpo = {'macchine': [{'nome': 'ufficio-2', 'stato': 'attiva', 'battito_ms': 5, 'schede': 4},
                              {'nome': 'sconosciuto', 'stato': 'attiva'}],
                 'ritmi': [{'sito': 'pinnacle', 'modulo': 'sharp', 'al_minuto': 6, 'minimo': 1, 'massimo': 30}],
                 'saldi': [{'punto': 'goldbet-1', 'euro': 120.5, 'letto_ms': 10}]}
        r = anon.post('/valuebet/api/sistema/', data=json.dumps(corpo), content_type='application/json',
                      HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.json()['macchine'], 1)
        self.assertFalse(Macchina.objects.filter(nome='sconosciuto').exists())
        self.assertEqual(Macchina.objects.get(nome='ufficio-2').impronta, '')
        self.client.post('/valuebet/sistema/', {'azione': 'ritmo', 'sito': 'pinnacle', 'al_minuto': '99'})
        self.assertFalse(Comando.objects.filter(tipo='ritmo').exists())     # fuori dai limiti del modulo
        self.client.post('/valuebet/sistema/', {'azione': 'ritmo', 'sito': 'pinnacle', 'al_minuto': '12'})
        c = Comando.objects.get(tipo='ritmo')
        self.assertEqual((c.valore, c.gioco), ('pinnacle=12', False))
        self.assertEqual(Ritmo.objects.get().al_minuto, 6)                 # cambia solo quando lo dice il nodo
        self.assertIn('goldbet-1', self.client.get('/valuebet/?p=tutto').content.decode())

    def test_giro_di_pinnacle_in_cima_alle_pagine(self):
        anon = self.client_class()
        giro = {'acceso': True, 'in_corso': True, 'fase': 'campionati', 'fatte': 40, 'totale': 91, 'da_s': 52,
                'ultimo_s': 118, 'media_s': 121, 'giri': 17, 'dove': 'pc', 'password': 'non deve restare'}
        r = anon.post('/valuebet/api/sistema/', data=json.dumps({'giro': giro}), content_type='application/json',
                      HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.json()['giro'], 1)
        html = self.client.get('/valuebet/strategie/').content.decode()
        self.assertIn('dot verde', html)
        self.assertIn('40/91 campionati da 52 s', html)
        self.assertIn('ultimo giro 1:58', html)
        from .models import Istantanea
        self.assertNotIn(b'password', __import__('gzip').decompress(bytes(Istantanea.objects.get(nome='giro').dati)))
        Istantanea.objects.filter(nome='giro').update(creata_ms=1)            # il PC tace: pallino grigio
        self.assertIn('dot grigio', self.client.get('/valuebet/strategie/').content.decode())
        r = anon.post('/valuebet/api/sistema/', data=json.dumps({'giro': giro}), content_type='application/json')
        self.assertEqual(r.status_code, 401)

@override_settings(VALUEBET_CHIAVE=CHIAVE, VALUEBET_UTENTI=[])
class Accettazione(TestCase):
    """30/12/2026: Strategie e Backtest corretti con l'accettazione di Goldbet stimata a casa."""

    def setUp(self):
        Pannello.setUp(self)
        from . import accettazione
        from .models import Istantanea, Ordine, Segnale, Strategia
        accettazione._ultima.clear()
        self.adesso = int(time.time() * 1000)
        self.dal = self.adesso - 4 * accettazione.GIORNO
        Strategia.objects.create(nome='ag-acc', titolo='Con accettazione')
        ordini = {}
        # 30 partite, due ordini l'una: quello con CLV alta Goldbet non lo prende quasi mai
        for i in range(60):
            alta, k = i % 2, f'PM|PT{i // 2}|{i}|0|0'
            Segnale.objects.create(chiave=k, servizio='ascolto', modo='PM', tipo='singola', sport='CAL' if i % 4 < 2 else 'BAS',
                                   mercato='Total \u00b7 Over 2.5', evento=f'Partita {i // 2}', quota_gb=2.0, pct_surebet=9.0, rilevato_ms=self.dal)
            Ordine.objects.create(ordine=f'a{i}', chiave=k, modalita='simulazione', creato_ms=self.dal + (i + 1) * 60_000, importo=1,
                                  esito_carta='W' if alta else 'L', profitto_carta=1.0 if alta else -1.0, quota_chiesta=2.0,
                                  clv_chiusura=(0.20 if alta else -0.01) + (i // 2 % 3) * 0.001)
            ordini[f'a{i}'] = [0.1 if alta else 0.9, None, None, [0], 2.0 if alta else 4.0, 1.0, 1,
                               (0.20 if alta else -0.01) + (i // 2 % 3) * 0.001, 1.0 if alta else -1.0]
        conto = {'giudizio': 1, 'motivo': 'mancano 240 ordini', 'dal_ms': self.dal + 21 * 60_000, 'attese_al_giorno': 5.0, 'al_giorno': 10.0,
                 'corretta': {'media': 0.012, 'errore': 0.01, 'z': 1.2, 'n': 60, 'partite': 30}, 'accettate': 4, 'tentate': 9, 'vera': None,
                 'puntate': {'utile': 77.0, 'utile_da': -5.0, 'utile_a': 160.0, 'media': 6.4, 'minimo': 1, 'massimo': 20, 'mese': 4321.0}}
        foto = {'t': self.adesso, 'dal_ms': self.dal, 'modello': {'tentate': 1620, 'accettate': 725}, 'nomi': ['ag-acc'],
                'strategie': [{'regola': 'ag-acc', **conto}], 'confermate': {**conto, 'quante': 3}, 'ordini': ordini,
                'soglie': {'ordini': 300, 'partite': 60, 'z': 2.0}}
        from .models import Giocata
        for i in (4, 50):                              # la prima è di prima della registrazione
            Giocata.objects.create(giocata=900 + i, ordine=f'a{i}', chiave=f'PM|PT{i // 2}|{i}|0|0', servizio='ascolto', tipo='singola', modo='PM',
                                   strategia='Ascolto Pinnacle', quota=2.0, importo=1, piazzata_ms=self.adesso, esito='W', profitto=1, unita=1)
        Istantanea.objects.create(nome='accettazione', dati=gzip.compress(json.dumps(foto).encode()), creata_ms=self.adesso)

    def test_i_conti_pesano_con_la_probabilita(self):
        from . import accettazione, conti
        p = conti.periodo({'p': 'tutto'})
        f = accettazione.foto()
        k = accettazione.conto(accettazione.ordini(f, p, {}), *accettazione.tratto(f, p))
        self.assertEqual((k['ordini'], k['c']['n'], k['c']['partite']), (60, 60, 30))
        self.assertAlmostEqual(k['carta']['media'], 0.096, places=4)          # carta intera: metà a +20%, metà a -1%
        self.assertAlmostEqual(k['c']['media'], 0.9 * -0.01 + 0.1 * 0.20 + 0.001, places=4)
        self.assertAlmostEqual(k['unita'], 30 * 0.1 - 30 * 0.9)
        self.assertAlmostEqual(k['attese'], 30.0)
        # filtri con i valori della nascita (2% e 4%), non con quelli del segnale rinato (9%)
        self.assertEqual(len(accettazione.ordini(f, p, {'sb_min': 3.0})), 30)

    def test_una_selezione_conta_una_volta_e_la_tenuta_abbassa_solo_il_volume(self):
        from . import accettazione
        base = {'partita': 'x', 'clv': 0.02, 'chiusa': True, 'unita': 1.0, 'p': 0.5, 'p_prima': 0.5}
        righe = [dict(base, chiave=f'k{i}', partita=f'm{i}', creato_ms=i, tentata='rifiutata' if i % 4 else 'accettata') for i in range(80)]
        k = accettazione.conto(righe + [dict(righe[1], creato_ms=99)], 0, accettazione.GIORNO)
        self.assertEqual((k['ordini'], k['tenuta'], k['attese']), (80, 0.5, 20.0))
        self.assertAlmostEqual(k['c']['media'], 0.02)

    def test_pagine_corrette_e_carta_intera(self):
        html = self.client.get('/valuebet/backtest/?g=pm-s&p=tutto').content.decode()
        self.assertIn("Corretta con l'accettazione di Goldbet", html)
        self.assertIn('−24,0', html)
        self.assertIn('s.servizio IN (&#x27;ascolto&#x27;)', html)          # la strategia nuova conta gli stessi ordini
        html = self.client.get('/valuebet/backtest/?g=pm-s&p=tutto&acc=0').content.decode()
        self.assertIn('Torna ai numeri corretti', html)
        self.assertIn('Unità sulla carta', html)
        self.assertIn("l'accettazione di Goldbet non è stimata", self.client.get('/valuebet/backtest/?g=lv-s').content.decode())
        html = self.client.get('/valuebet/strategie/?g=pm-s&s=ag-acc&vista=ordini').content.decode()
        for testo in ('Le confermate insieme', 'mancano 240 ordini', '+77 €', 'in corso', 'Accettazione</th>', 'Ordini (40)', '4.321 €',
                      'Giocate vere (1)'):
            self.assertIn(testo, html)
        self.assertEqual(self.client.get('/valuebet/strategie/?g=pm-s&s=ag-acc&acc=0').status_code, 200)

    def test_senza_ordini_nei_filtri_non_si_rompe(self):
        for pagina in ('strategie/?s=ag-acc&', 'backtest/?'):
            self.assertEqual(self.client.get(f'/valuebet/{pagina}g=pm-s&sb_min=90').status_code, 200)


class CampioneDinamico(TestCase):
    def test_meno_ordini_con_affidabilita_piu_alta(self):
        from .accettazione import verdetto
        s = {'ordini': 300, 'partite': 60, 'z': 2.0, 'ordini_min': 100, 'partite_min': 40}
        nome = lambda n, p, z, s=s: verdetto({'c': {'n': n, 'partite': p, 'z': z}}, s)['nome']
        self.assertEqual([nome(150, 45, 2.83), nome(150, 45, 2.82), nome(99, 45, 9.0), nome(300, 60, 2.0)],
                         ['CONFERMATA', 'IN CORSO', 'IN CORSO', 'CONFERMATA'])
        self.assertEqual(nome(150, 45, 5.0, {'ordini': 300, 'partite': 60, 'z': 2.0}), 'IN CORSO')      # fotografia vecchia


class FiltroCalo(TestCase):
    """12/12/2026: filtro «dopo un calo di Pinnacle» (1 calo, 0 partita ferma dell'ascolto) nel Backtest e nelle strategie."""

    def test_condizione_e_filtro(self):
        from . import conti
        from .models import Segnale
        Segnale.objects.create(chiave='PM|PT1|11|0|0', servizio='ascolto', modo='PM', tipo='singola', calo=0, rilevato_ms=1)
        Segnale.objects.create(chiave='PM|PT1|12|0|0', servizio='cali', modo='PM', tipo='singola', calo=1, rilevato_ms=1)
        cond, motivo = conti.condizione_da_filtri('pm-s', {'calo': ['1']})
        self.assertIsNone(motivo)
        self.assertIn('s.calo IN (1)', cond)
        s = {k: None for k in conti.CAMPI_S} | {'servizio': 'ascolto', 'calo': 0}
        self.assertFalse(conti.passa_filtri(s, 2.0, None, {'calo': ['1']}))
        self.assertTrue(conti.passa_filtri(s, 2.0, None, {'calo': ['0']}))
        self.assertEqual(conti.scelte_carta('pm-s')['cali'], ['1', '0'])
        cond, _ = conti.condizione_da_filtri('pm-s', {'cp_min': 10.0})
        self.assertIn('s.calo_pct >= 10', cond)
        self.assertFalse(conti.passa_filtri(s | {'calo_pct': 5.0}, 2.0, None, {'cp_min': 10.0}))


@override_settings(VALUEBET_CHIAVE=CHIAVE, VALUEBET_UTENTI=[])
class Mappatura(TestCase):
    """Mappatura Pinnacle → Goldbet (12/12/2026): proposte da casa, scelte del titolare, ritorno a casa."""

    def setUp(self):
        User.objects.create_superuser('capo', 'c@example.com', 'pw-lunga-123')
        self.client.login(username='capo', password='pw-lunga-123')

    def manda(self, voci, chiave=CHIAVE):
        return self.client.post('/valuebet/api/mappatura/', json.dumps({'voci': voci}), content_type='application/json',
                                HTTP_AUTHORIZATION=f'Bearer {chiave}')

    def casa(self):
        return self.client.get('/valuebet/api/mappatura/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}').json()

    def test_elenco_goldbet_nella_pagina(self):
        corpo = {'voci': [{'tipo': 'lega', 'sport': 'Football', 'pinnacle': 'Italy - Serie C', 'paese': 'Italia', 'proposta': '',
                           'origine': 'nessuna'},
                          {'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Sudtirol', 'proposta': '', 'origine': 'nessuna',
                           'tornei_gb': ['Italia · Serie B']}],
                 'catalogo': {'tornei': {'Football': {'Italia': ['Serie A', 'Serie B', 'Serie C Girone A']}},
                              'partite': {'Football': {'Italia · Serie B': [{'partita': 'Alto Adige - Bari', 'inizio_ms': 1_765_558_800_000}]}}}}
        r = self.client.post('/valuebet/api/mappatura/', json.dumps(corpo), content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.json()['nuove'], 2)
        leghe = self.client.get('/valuebet/mappatura/')
        self.assertContains(leghe, 'class="casc" data-tipo="lega" data-sport="Football" data-paese="Italia"')
        self.assertContains(leghe, 'Serie C Girone A')
        self.assertContains(leghe, 'Tutti i tornei Goldbet per nazione')
        squadre = self.client.get('/valuebet/mappatura/?t=squadre')
        self.assertContains(squadre, 'data-torneo="Italia · Serie B"')
        self.assertContains(squadre, 'Alto Adige - Bari')
        self.assertContains(squadre, 'Tutte le partite Goldbet per nazione e torneo')

    def test_informazioni_in_piu_e_scelta_non_toccata(self):
        """26/12/2026: dettagli dei due siti, prove e motivo nella voce; mercati e numeri dei tornei in fondo."""
        from .models import Mappatura as M
        voce = {'tipo': 'lega', 'sport': 'Basketball', 'pinnacle': 'Italy - Lega A', 'paese': 'Italia', 'proposta': 'Serie A',
                'origine': 'suggerita', 'fiducia': 0.4,
                'dettagli': {'pinnacle': [['numero del campionato', '487'], ['sesso', 'uomini']],
                             'goldbet': [['numero del torneo', '890160'], ['numero della nazione', '7606']],
                             'prove': ['8 partite su Pinnacle, 8 lette nel torneo Goldbet', '7 alla stessa ora (entro 10 minuti)'],
                             'motivo': '', 'altro': 'ignorato'}}
        mercato = {'tipo': 'mercato', 'sport': 'Basketball', 'pinnacle': '1st half Handicap', 'proposta': '', 'origine': 'nessuna',
                   'dettagli': {'pinnacle': [['periodo', '1° tempo']], 'motivo': 'mercato non letto'}}
        catalogo = {'tornei': {'Basketball': {'Italia': ['Serie A']}}, 'partite': {},
                    'tornei_numeri': {'Basketball': {'Italia': [{'nome': 'Serie A', 'torneo_id': 890160, 'categoria_id': 7606,
                                                                 'torneo_aams': 3, 'partite': 8, 'sesso': 'uomini', 'tipo': 'prima squadra'}]}},
                    'mercati_gb': {'Basketball': [{'scheda': '1 Tempo', 'nome': 'T/T Handicap 1 Tempo', 'mti': [71], 'esiti': ['1', '2'],
                                                   'linea': True, 'periodo': '1° tempo', 'unita': 'punti', 'tipo': 'handicap',
                                                   'regole': '', 'letto': False}]},
                    'mercati_pin': {'Basketball': [{'periodo': 1, 'periodo_nome': '1° tempo', 'descrizione': 'Half 1', 'tipo': 'handicap',
                                                    'unita': 'punti', 'esiti': ['casa', 'ospite'], 'linea': True, 'partite': 143}]}}
        corpo = {'voci': [voce, mercato], 'catalogo': catalogo}
        r = self.client.post('/valuebet/api/mappatura/', json.dumps(corpo), content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        self.assertEqual(r.json()['nuove'], 2)
        m = M.objects.get(tipo='lega')
        self.assertEqual(sorted(m.dettagli), ['goldbet', 'pinnacle', 'prove'])
        self.client.post('/valuebet/mappatura/', {'id': m.pk, 'azione': 'manuale', 'goldbet': 'Serie A1'})
        self.client.post('/valuebet/api/mappatura/', json.dumps({'voci': [voce | {'dettagli': {'prove': ['nuova']}}]}),
                         content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        m.refresh_from_db()
        self.assertEqual((m.scelta, m.come, m.dettagli), ('Serie A1', 'manuale', {'prove': ['nuova']}))
        from .models import MappaturaElenco
        self.assertIn('mercati_gb', MappaturaElenco.objects.get(pk=1).dati)      # un giro senza elenchi non li cancella
        leghe = self.client.get('/valuebet/mappatura/?f=tutte')
        self.assertContains(leghe, 'informazioni e prove')
        self.assertContains(leghe, '<td>890160</td><td>7606</td>')
        mercati = self.client.get('/valuebet/mappatura/?t=mercati')
        self.assertContains(mercati, 'Perché manca: mercato non letto')
        self.assertContains(mercati, 'Tutti i mercati dei due siti')
        self.assertContains(mercati, 'data-v="T/T Handicap 1 Tempo · 71"')
        self.assertContains(mercati, 'Half 1')

    def test_squadre_aperte_ricalcolate_ore_e_versione(self):
        """26/12/2026: casa riceve le squadre aperte, le ricalcola senza toccare proposta, scelte e rifiuti; la pagina
        mostra l'ora dell'ultimo arrivo e la versione del programma sul PC."""
        from .models import Mappatura as M
        def manda(corpo):
            return self.client.post('/valuebet/api/mappatura/', json.dumps(corpo), content_type='application/json',
                                    HTTP_AUTHORIZATION=f'Bearer {CHIAVE}')
        manda({'voci': [{'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Audace Cerignola', 'proposta': 'Cerignola', 'origine': 'suggerita'},
                        {'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Hibernians', 'proposta': 'Hibernians FC', 'origine': 'suggerita'}]})
        a, b = M.objects.get(pinnacle='Audace Cerignola'), M.objects.get(pinnacle='Hibernians')
        self.client.post('/valuebet/mappatura/', {'id': a.pk, 'azione': 'manuale', 'goldbet': 'Cerignola Calcio'})
        self.client.post('/valuebet/mappatura/', {'id': b.pk, 'azione': 'rifiuta'})
        casa = self.client.get('/valuebet/api/mappatura/', HTTP_AUTHORIZATION=f'Bearer {CHIAVE}').json()
        self.assertEqual(casa['aperte'], [['Football', 'Hibernians']])
        r = manda({'voci': [{'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Hibernians', 'solo_dettagli': True,
                             'nota': 'campionato non ancora associato', 'dettagli': {'motivo': 'campionato non ancora associato'}},
                            {'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Mai Vista', 'solo_dettagli': True, 'nota': 'x'}],
                   'programma': {'codice_ms': 1798290000000, 'codice_file': 'bot.py', 'avviato_ms': 1798280000000,
                                 'mandato_ms': 1798291000000, 'anagrafica_gb_ms': 1798290500000, 'anagrafica_pin_ms': None}}).json()
        self.assertEqual((r['solo_informazioni'], r['nuove']), (1, 0))
        b.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((b.proposta, b.rifiutate, b.dettagli), ('Hibernians FC', ['Hibernians FC'], {'motivo': 'campionato non ancora associato'}))
        self.assertEqual((a.scelta, a.come), ('Cerignola Calcio', 'manuale'))
        self.assertFalse(M.objects.filter(pinnacle='Mai Vista').exists())
        pagina = self.client.get('/valuebet/mappatura/?t=squadre&f=tutte')
        self.assertContains(pagina, 'Ultimo arrivo dal PC di casa')
        self.assertContains(pagina, '(bot.py)')
        self.assertContains(pagina, 'va riavviato')

    def test_voce_del_mercato_con_unita_prende_il_posto_della_vecchia(self):
        from .models import Mappatura as M
        self.manda([{'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': 'Handicap', 'proposta': 'T/T Handicap Games · 73', 'origine': 'suggerita'},
                    {'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': '1st half Esito finale', 'proposta': '', 'origine': 'nessuna'}])
        self.client.post('/valuebet/mappatura/', {'id': M.objects.get(pinnacle='Handicap').pk, 'azione': 'rifiuta'})
        self.client.post('/valuebet/mappatura/', {'id': M.objects.get(pinnacle='1st half Esito finale').pk, 'azione': 'manuale',
                                                 'goldbet': 'Vincente (escl. ritiro) Set 1 · 7967'})
        nuove = [{'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': 'Handicap · set', 'sostituisce': 'Handicap', 'proposta': '',
                  'origine': 'nessuna', 'dettagli': {'pinnacle': [['unità', 'set']], 'motivo': 'Goldbet non dichiara un mercato'}},
                 {'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': 'Handicap · game', 'proposta': 'T/T Handicap Games · 73', 'origine': 'suggerita'},
                 {'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': '1st half Esito finale · set', 'sostituisce': '1st half Esito finale',
                  'proposta': 'Vincente (escl. ritiro) Set 1 · 7967', 'origine': 'suggerita'}]
        self.manda(nuove)
        self.manda(nuove)                                   # un secondo giro non cambia niente
        self.assertEqual(sorted(M.objects.filter(tipo='mercato').values_list('pinnacle', flat=True)),
                         ['1st half Esito finale · set', 'Handicap · game', 'Handicap · set'])
        v = M.objects.get(pinnacle='Handicap · set')
        self.assertEqual((v.rifiutate, v.dettagli['pinnacle']), (['T/T Handicap Games · 73'], [['unità', 'set']]))
        self.assertEqual(M.objects.get(pinnacle='1st half Esito finale · set').come, 'manuale')
        self.assertEqual(M.objects.get(pinnacle='Handicap · game').rifiutate, [])
        casa = {x['pinnacle']: x for x in self.casa()['mercati']}
        self.assertEqual(casa['1st half Esito finale · set']['goldbet'], 'Vincente (escl. ritiro) Set 1 · 7967')

    def test_elenchi_veri_di_casa(self):
        import os
        from . import mappatura as mp
        f = os.environ.get('VB_ELENCHI_PROVA')
        if not f or not os.path.exists(f):
            self.skipTest('senza il file degli elenchi di casa')
        with open(f, encoding='utf-8') as h:
            c = json.load(h)
        mp.ricevi_elenco({'tornei': {}, 'partite': {}} | c)
        m = {g['sport']: g for g in mp.elenco_goldbet('mercato', '')['mercati']}
        print({s: (g['n'], g['letti'], len(g['pinnacle'])) for s, g in m.items()})
        for g in m.values():
            self.assertTrue(g['goldbet'] and g['pinnacle'])
        self.assertContains(self.client.get('/valuebet/mappatura/?t=mercati&f=tutte'), 'T/T Handicap 1 Tempo')

    def test_mercati(self):
        from .models import Mappatura as M
        voci = [{'tipo': 'mercato', 'sport': 'Tennis', 'pinnacle': 'Handicap', 'proposta': 'T/T Handicap Games · 73',
                 'origine': 'suggerita', 'fiducia': 0.5, 'candidati': ['T/T Handicap Games · 73'], 'nota': 'es. Sakamoto -2.5'}]
        self.assertEqual(self.manda(voci).json()['nuove'], 1)
        pagina = self.client.get('/valuebet/mappatura/?t=mercati')
        self.assertContains(pagina, 'T/T Handicap Games · 73')
        self.assertContains(pagina, 'Mercati · 1')
        m = M.objects.get(tipo='mercato')
        self.client.post('/valuebet/mappatura/?t=mercati', {'id': m.pk, 'azione': 'conferma'})
        self.assertEqual(self.casa()['mercati'], [{'sport': 'Tennis', 'pinnacle': 'Handicap', 'goldbet': 'T/T Handicap Games · 73',
                                                   'stato': 'confermata'}])

    def test_partite_trovate_nella_pagina(self):
        from .models import Mappatura as M
        voci = [{'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Sudtirol', 'proposta': '', 'origine': 'nessuna',
                 'esempi': [{'dove': 'Pinnacle', 'torneo': 'Italy - Serie B', 'partita': 'Sudtirol - Bari', 'inizio_ms': 1_765_558_800_000},
                            {'dove': 'Goldbet', 'torneo': 'Serie B', 'partita': 'Alto Adige - Bari', 'inizio_ms': 1_765_558_800_000,
                             'nota': 'stesso torneo, stessa ora'},
                            {'dove': 'altrove', 'partita': 'x'}, 'boh']}]
        self.assertEqual(self.manda(voci).json()['nuove'], 1)
        self.assertEqual(len(M.objects.get(pinnacle='Sudtirol').esempi), 2)
        pagina = self.client.get('/valuebet/mappatura/?t=squadre')
        self.assertContains(pagina, 'partite trovate · 2')
        self.assertContains(pagina, 'Alto Adige - Bari')
        self.assertContains(pagina, '12/12 18:00')                       # ora di Roma
        self.assertContains(pagina, 'stesso torneo, stessa ora')

    def test_proposte_scelte_e_ritorno_a_casa(self):
        from django.test import Client
        from .models import Mappatura as M
        self.assertEqual(self.manda([], chiave='x' * 40).status_code, 401)
        self.assertEqual(Client().get('/valuebet/api/mappatura/').status_code, 401)
        voci = [{'tipo': 'lega', 'sport': 'Football', 'pinnacle': 'Italy - Serie A', 'paese': 'Italia', 'proposta': 'Serie A',
                 'origine': 'automatica', 'fiducia': 1.0},
                {'tipo': 'lega', 'sport': 'Football', 'pinnacle': 'Italy - Primavera 3 U19', 'paese': 'Italia',
                 'proposta': 'Campionato Primavera 3', 'origine': 'suggerita', 'fiducia': 0.5,
                 'candidati': ['Campionato Primavera 3', 'Campionato Primavera 1']},
                {'tipo': 'lega', 'sport': 'Football', 'pinnacle': 'Scotland - Highland League', 'paese': 'Scozia', 'proposta': '',
                 'origine': 'nessuna', 'candidati': ['Premiership', 'Championship']},
                {'tipo': 'squadra', 'sport': 'Football', 'pinnacle': 'Inter', 'proposta': 'Inter Milano', 'origine': 'imparata'},
                {'tipo': 'boh', 'sport': 'Football', 'pinnacle': 'x'}]
        self.assertEqual(self.manda(voci).json(), {'ok': True, 'nuove': 4, 'aggiornate': 0, 'solo_informazioni': 0})
        self.assertEqual(self.casa()['leghe'], [])                     # niente di scelto: casa non riceve niente
        pagina = self.client.get('/valuebet/mappatura/')
        self.assertContains(pagina, 'Primavera 3 U19')
        self.assertContains(pagina, 'Highland League')
        self.assertNotContains(pagina, 'Italy - Serie A')               # automatica sicura: non è da decidere
        self.assertContains(self.client.get('/valuebet/mappatura/?f=tutte'), 'Italy - Serie A')
        prim = M.objects.get(pinnacle='Italy - Primavera 3 U19')
        scoz = M.objects.get(pinnacle='Scotland - Highland League')
        serie_a = M.objects.get(pinnacle='Italy - Serie A')
        self.client.post('/valuebet/mappatura/', {'id': prim.pk, 'azione': 'conferma'})
        self.client.post('/valuebet/mappatura/', {'id': scoz.pk, 'azione': 'manuale', 'goldbet': 'Scozia · Highland League'})
        self.client.post('/valuebet/mappatura/', {'id': serie_a.pk, 'azione': 'rifiuta'})
        self.client.post('/valuebet/mappatura/', {'azione': 'aggiungi', 'tipo': 'squadra', 'sport': 'Football',
                                                  'pinnacle': 'Cavese U19', 'goldbet': 'Cavese U19'})
        c = self.casa()
        self.assertEqual(c['leghe'], [
            {'sport': 'Football', 'pinnacle': 'Italy - Serie A', 'goldbet': 'Serie A', 'stato': 'rifiutata'},
            {'sport': 'Football', 'pinnacle': 'Italy - Primavera 3 U19', 'goldbet': 'Campionato Primavera 3', 'stato': 'confermata', 'paese': 'Italia'},
            {'sport': 'Football', 'pinnacle': 'Scotland - Highland League', 'goldbet': 'Highland League', 'stato': 'manuale', 'paese': 'Scozia'}])
        self.assertEqual(c['squadre'], [{'sport': 'Football', 'pinnacle': 'Cavese U19', 'goldbet': 'Cavese U19', 'stato': 'manuale'}])
        # una nuova proposta da casa non tocca le scelte del titolare
        self.manda([{**voci[1], 'proposta': 'Campionato Primavera 1', 'fiducia': 0.4}])
        prim.refresh_from_db()
        self.assertEqual((prim.scelta, prim.proposta, prim.utente), ('Campionato Primavera 3', 'Campionato Primavera 1', 'capo'))
        # riapri: torna all'automatico
        self.client.post('/valuebet/mappatura/', {'id': serie_a.pk, 'azione': 'riapri'})
        self.assertNotIn('Italy - Serie A', [x['pinnacle'] for x in self.casa()['leghe']])
        self.assertContains(self.client.get('/valuebet/mappatura/?t=squadre&f=tutte'), 'Inter Milano')


class AscoltoPinnacle(TestCase):
    """Pagina dell'ascolto di Pinnacle (14/12/2026): solo dall'istantanea «ascolto» mandata dal PC di casa."""

    def test_pagina_e_dati_solo_col_login(self):
        self.assertEqual(self.client.get('/valuebet/ascolto/').status_code, 302)
        User.objects.create_superuser('capo', 'c@example.com', 'pw-lunga-123')
        self.client.login(username='capo', password='pw-lunga-123')
        r = self.client.get('/valuebet/ascolto/')
        self.assertContains(r, 'Ascolto Pinnacle')
        self.assertContains(r, '/valuebet/dati/ascolto/')
        self.assertEqual(self.client.get('/valuebet/dati/ascolto/').status_code, 503)
        corpo = json.dumps({'value_vive': [], 'cali': [], 'partite': []}).encode()
        Istantanea.objects.create(nome='ascolto', dati=gzip.compress(corpo), byte=len(corpo), creata_ms=1)
        r = self.client.get('/valuebet/dati/ascolto/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(json.loads(gzip.decompress(r.content)), {'value_vive': [], 'cali': [], 'partite': []})
