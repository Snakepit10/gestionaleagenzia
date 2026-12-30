"""Sezione Valuebet del sito: il pannello di casa in sola lettura.

Il server Valuebet manda qui (POST /valuebet/api/ricevi/, chiave in VALUEBET_CHIAVE) le risposte del suo pannello e la
pagina stessa. Il titolare entra con il suo utente del gestionale (superuser, eventualmente tra VALUEBET_UTENTI) e un
codice a tempo (tolto all'ingresso il 10/12/2026: resta per i comandi). Nella pagina le letture vanno alle istantanee; ogni comando è rifiutato: i comandi restano nel
pannello di casa e su Telegram.
"""
import gzip
import hmac
import json
import time
import zlib
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import comandi as cmd
from . import magazzino, totp
from . import mappatura as mappa
from .models import Accesso, Istantanea, SecondoFattore

NOMI = {'pagina', 'stato', 'partite', 'rapporti', 'analisi_stato', 'analisi_schede', 'ascolto', 'ascolto_storico', 'ascolto_recenti', 'ascolto_linee', 'ascolto_chiuse', 'ascolto_al_via', 'accettazione'}
MASSIMO_ARRIVO = 8 * 1024 * 1024
MASSIMO_APERTO = 40 * 1024 * 1024
ERRORI_MASSIMI = 5
BLOCCO = timedelta(minutes=15)


def _indirizzo(request):
    return (request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip() or request.META.get('REMOTE_ADDR', ''))[:64]


def ammesso(user) -> bool:
    if not (user.is_authenticated and user.is_superuser and user.is_active):
        return False
    elenco = getattr(settings, 'VALUEBET_UTENTI', [])
    return not elenco or user.get_username() in elenco


def protetta(vista):
    """Utente ammesso (superuser, eventualmente tra VALUEBET_UTENTI) con il login del gestionale.
    Il codice a tempo all'ingresso è stato tolto dal titolare il 10/12/2026 («già faccio il login per entrare»):
    resta solo per ogni comando di gioco (pagine Comandi e Sistema)."""
    @wraps(vista)
    @login_required
    def dentro(request, *a, **k):
        if not ammesso(request.user):
            return HttpResponseForbidden('Sezione riservata.')
        return vista(request, *a, **k)
    return dentro


# ---------------------------------------------------------------- arrivo dal server Valuebet

def _chiave_giusta(request) -> bool:
    chiave = getattr(settings, 'VALUEBET_CHIAVE', '')
    dato = request.META.get('HTTP_AUTHORIZATION', '')
    return bool(chiave) and len(chiave) >= 32 and hmac.compare_digest(dato.encode(), f'Bearer {chiave}'.encode())


def _aperto(request) -> bytes:
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    corpo = d.decompress(request.body, MASSIMO_APERTO)
    if d.unconsumed_tail:
        raise OverflowError
    return corpo


@csrf_exempt
@require_POST
def righe(request):
    """Magazzino analitico (10/12/2026): righe nuove o cambiate del registro, dal PC di casa."""
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    if int(request.META.get('CONTENT_LENGTH') or 0) > MASSIMO_ARRIVO:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    try:
        d = json.loads(_aperto(request))
        n = magazzino.scrivi(str(d['tabella']), d['righe'])
    except OverflowError:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    except (zlib.error, ValueError, KeyError, TypeError) as e:
        return JsonResponse({'errore': f'pacchetto illeggibile: {str(e)[:200]}'}, status=400)
    return JsonResponse({'ok': True, 'scritte': n})


@csrf_exempt
@require_GET
def comandi_da_prendere(request):
    """Il nodo di casa ritira i comandi dati dal sito (Railway non raggiunge mai casa): ogni comando una volta sola."""
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    return JsonResponse({'comandi': cmd.da_prendere(), 'adesso_ms': cmd.adesso_ms()})


@csrf_exempt
@require_POST
def comando_esito(request, pk: int):
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    try:
        d = json.loads(request.body[:20000])
        ok = cmd.esito(pk, bool(d['ok']), str(d.get('testo', '')))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({'errore': 'pacchetto illeggibile'}, status=400)
    if ok and isinstance(d.get('strategia'), dict):
        # la strategia toccata dal comando torna subito con l'esito (11/12/2026): il sito la mostra senza aspettare
        # l'invio del magazzino
        try:
            magazzino.scrivi('strategia', [d['strategia']])
        except (ValueError, TypeError):
            pass
    return JsonResponse({'ok': ok}, status=200 if ok else 409)


@csrf_exempt
@require_POST
def sistema_dal_nodo(request):
    """Stato del sistema dal nodo: macchine (battito, lavoro), ritmi dichiarati dai moduli, saldi per punto di gioco."""
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    if int(request.META.get('CONTENT_LENGTH') or 0) > MASSIMO_ARRIVO:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    try:
        n = cmd.aggiorna_sistema(json.loads(request.body))
    except (ValueError, TypeError, AttributeError):
        return JsonResponse({'errore': 'pacchetto illeggibile'}, status=400)
    return JsonResponse({'ok': True} | n)


@csrf_exempt
def mappatura_casa(request):
    """Mappatura Pinnacle → Goldbet (12/12/2026): POST = proposte dal PC di casa, GET = scelte del titolare per casa."""
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    if request.method == 'GET':
        return JsonResponse(mappa.per_casa())
    if request.method != 'POST':
        return JsonResponse({'errore': 'metodo non ammesso'}, status=405)
    if int(request.META.get('CONTENT_LENGTH') or 0) > MASSIMO_ARRIVO:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    try:
        corpo = _aperto(request) if request.META.get('HTTP_CONTENT_ENCODING') == 'gzip' else request.body
        dati = json.loads(corpo)
        n = mappa.ricevi(dati['voci'])
        if dati.get('catalogo'):
            mappa.ricevi_elenco(dati['catalogo'])
        if dati.get('programma'):
            mappa.ricevi_programma(dati['programma'])
    except OverflowError:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    except (zlib.error, ValueError, KeyError, TypeError) as e:
        return JsonResponse({'errore': f'pacchetto illeggibile: {str(e)[:200]}'}, status=400)
    return JsonResponse({'ok': True} | n)


@csrf_exempt
@require_GET
def totali(request):
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    return JsonResponse(magazzino.totali())


@csrf_exempt
@require_POST
def ricevi(request):
    if not _chiave_giusta(request):
        return JsonResponse({'errore': 'non autorizzato'}, status=401)
    if int(request.META.get('CONTENT_LENGTH') or 0) > MASSIMO_ARRIVO:
        return JsonResponse({'errore': 'troppo grande'}, status=413)
    try:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        corpo = d.decompress(request.body, MASSIMO_APERTO)
        if d.unconsumed_tail:
            return JsonResponse({'errore': 'troppo grande'}, status=413)
        testa, contenuto = corpo.split(b'\n', 1)
        testa = json.loads(testa)
        nome, tipo = str(testa['nome']), str(testa.get('tipo', 'json'))
        if nome not in NOMI or tipo not in ('json', 'html'):
            return JsonResponse({'errore': 'nome sconosciuto'}, status=400)
        if tipo == 'json':
            json.loads(contenuto)
    except (zlib.error, ValueError, KeyError, TypeError):
        return JsonResponse({'errore': 'pacchetto illeggibile'}, status=400)
    compresso = gzip.compress(contenuto, 6)
    Istantanea.objects.update_or_create(nome=nome, defaults={
        'tipo': tipo, 'dati': compresso, 'byte': len(contenuto), 'creata_ms': int(testa.get('creato_ms') or 0)})
    return JsonResponse({'ok': True})


# ---------------------------------------------------------------- secondo fattore

@login_required
def codice(request):
    if not ammesso(request.user):
        return HttpResponseForbidden('Sezione riservata.')
    sf, _ = SecondoFattore.objects.get_or_create(utente=request.user, defaults={'segreto': totp.nuovo_segreto()})
    errore = ''
    if sf.bloccato_fino and sf.bloccato_fino > timezone.now():
        errore = 'Troppi codici sbagliati: riprova tra qualche minuto.'
    elif request.method == 'POST':
        passo = totp.verifica(sf.segreto, request.POST.get('codice', ''), ultimo_passo=sf.ultimo_passo)
        if passo is None:
            sf.errori += 1
            if sf.errori >= ERRORI_MASSIMI:
                sf.errori, sf.bloccato_fino = 0, timezone.now() + BLOCCO
            sf.save()
            Accesso.objects.create(utente=request.user, esito='codice sbagliato', indirizzo=_indirizzo(request))
            errore = 'Codice non valido.'
        else:
            primo = not sf.attivo
            sf.attivo, sf.errori, sf.bloccato_fino, sf.ultimo_passo = True, 0, None, passo
            sf.save()
            request.session.cycle_key()
            request.session['valuebet_2fa_ms'] = int(time.time() * 1000)
            Accesso.objects.create(utente=request.user, esito='attivato' if primo else 'entrato',
                                   indirizzo=_indirizzo(request))
            return redirect('valuebet:comandi')
    contesto = {'errore': errore, 'da_attivare': not sf.attivo}
    if not sf.attivo:
        contesto.update(segreto=sf.segreto, otpauth=totp.indirizzo(sf.segreto, request.user.get_username()))
    return render(request, 'valuebet/codice.html', contesto)


@login_required
@require_POST
def esci(request):
    request.session.pop('valuebet_2fa_ms', None)
    return redirect('home')


# ---------------------------------------------------------------- pannello in sola lettura

SPESSORE = """<script>
(function () {
  var BASE = '/valuebet/dati/';
  var MAPPA = {'/api/stato': 'stato', '/api/partite': 'partite', '/api/rapporti': 'rapporti',
               '/api/analisi/stato': 'analisi_stato', '/api/analisi/schede': 'analisi_schede'};
  var vero = window.fetch.bind(window);
  function risposta(stato, testo) {
    return Promise.resolve(new Response(JSON.stringify({errore: testo, error: testo}),
      {status: stato, headers: {'Content-Type': 'application/json'}}));
  }
  window.fetch = function (u, o) {
    o = o || {};
    var s = typeof u === 'string' ? u : (u && u.url) || '';
    try { s = new URL(s, location.href); } catch (e) { return vero(u, o); }
    if (s.origin !== location.origin || s.pathname.indexOf('/api/') !== 0) return vero(u, o);
    if ((o.method || 'GET').toUpperCase() !== 'GET')
      return risposta(403, 'Sul sito il pannello è in sola lettura: i comandi restano nel pannello di casa e su Telegram.');
    var nome = MAPPA[s.pathname.replace(/\\/$/, '')];
    if (!nome) return risposta(404, 'Disponibile solo nel pannello di casa.');
    return vero(BASE + nome + '/', {credentials: 'same-origin', cache: 'no-cache'}).then(function (r) {
      if (nome === 'stato') segna(r.headers.get('X-Preparata-Ms'));
      return r;
    });
  };
  function segna(ms) {
    var e = document.getElementById('vb-sito');
    if (!e || !ms) return;
    var eta = Math.max(0, Math.round((Date.now() - Number(ms)) / 1000));
    var t = new Date(Number(ms)).toLocaleTimeString('it-IT', {hour: '2-digit', minute: '2-digit'});
    e.querySelector('b').textContent = 'dati delle ' + t + (eta > 300 ? ' · fermi da ' + Math.round(eta / 60) + ' min' : '');
    e.className = eta > 300 ? 'vecchi' : '';
  }
  document.addEventListener('DOMContentLoaded', function () {
    var d = document.createElement('div');
    d.id = 'vb-sito';
    d.innerHTML = 'Sito · sola lettura · <b>in attesa dei dati</b> · <a href="/">gestionale</a> · '
      + '<form method="post" action="/valuebet/esci/" style="display:inline"><input type="hidden" name="csrfmiddlewaretoken" value="__CSRF__">'
      + '<button type="submit">esci</button></form>';
    document.body.appendChild(d);
  });
})();
</script>
<style>
#vb-sito{position:fixed;right:10px;bottom:10px;z-index:99999;background:#1b2330;color:#cfd6e0;border:1px solid #34404f;
 border-radius:999px;padding:5px 12px;font:12px system-ui,sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.4)}
#vb-sito.vecchi{border-color:#d9822b;color:#ffd7a8}
#vb-sito a,#vb-sito button{color:#8ab4ff;background:none;border:0;padding:0;font:inherit;cursor:pointer;text-decoration:underline}
</style>
"""


@protetta
@require_GET
def home(request):
    try:
        pagina = Istantanea.objects.get(nome='pagina')
    except Istantanea.DoesNotExist:
        return render(request, 'valuebet/attesa.html', {})
    html = gzip.decompress(bytes(pagina.dati)).decode('utf-8', errors='replace')
    from django.middleware.csrf import get_token
    spessore = SPESSORE.replace('__CSRF__', get_token(request))
    i = html.lower().find('<head>')
    html = html[:i + 6] + spessore + html[i + 6:] if i >= 0 else spessore + html
    r = HttpResponse(html, content_type='text/html; charset=utf-8')
    r['Cache-Control'] = 'no-store'
    r['Referrer-Policy'] = 'no-referrer'
    Accesso.objects.filter(utente=request.user, quando__gte=timezone.now() - timedelta(hours=1)).exists() or \
        Accesso.objects.create(utente=request.user, esito='pannello aperto', indirizzo=_indirizzo(request))
    return r


@protetta
@require_GET
def dati(request, nome):
    if nome not in NOMI - {'pagina'}:
        return JsonResponse({'errore': 'Disponibile solo nel pannello di casa.'}, status=404)
    try:
        ist = Istantanea.objects.get(nome=nome)
    except Istantanea.DoesNotExist:
        return JsonResponse({'errore': 'Ancora nessun dato dal server Valuebet.'}, status=503)
    etichetta = f'"{ist.creata_ms}-{ist.byte}"'
    if request.META.get('HTTP_IF_NONE_MATCH') == etichetta:
        r = HttpResponse(status=304)
    else:
        r = HttpResponse(bytes(ist.dati), content_type='application/json; charset=utf-8')
        r['Content-Encoding'] = 'gzip'
    r['ETag'] = etichetta
    r['Cache-Control'] = 'private, no-cache'
    r['X-Preparata-Ms'] = str(ist.creata_ms)
    return r
