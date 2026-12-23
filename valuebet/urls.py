from django.urls import path

from . import pagine, views

app_name = 'valuebet'

urlpatterns = [
    path('', pagine.giocate, name='home'),
    path('ascolto/', pagine.ascolto, name='ascolto'),
    path('terminale/', pagine.terminale, name='terminale'),
    path('giocate/', pagine.lista, name='lista'),
    path('giocate/analisi/', pagine.analisi, name='analisi'),
    path('strategie/', pagine.strategie, name='strategie'),
    path('backtest/', pagine.backtest, name='backtest'),
    path('strategie/nuova/', pagine.strategia_nuova, name='strategia_nuova'),
    path('strategie/comando/', pagine.strategia_comando, name='strategia_comando'),
    path('comandi/', pagine.comandi, name='comandi'),
    path('sistema/', pagine.sistema, name='sistema'),
    path('mappatura/', pagine.mappatura, name='mappatura'),
    path('casa/', views.home, name='casa'),
    path('codice/', views.codice, name='codice'),
    path('esci/', views.esci, name='esci'),
    path('dati/<str:nome>/', views.dati, name='dati'),
    path('api/ricevi/', views.ricevi, name='ricevi'),
    path('api/righe/', views.righe, name='righe'),
    path('api/totali/', views.totali, name='totali'),
    path('api/comandi/', views.comandi_da_prendere, name='comandi_da_prendere'),
    path('api/comandi/<int:pk>/esito/', views.comando_esito, name='comando_esito'),
    path('api/sistema/', views.sistema_dal_nodo, name='sistema_dal_nodo'),
    path('api/mappatura/', views.mappatura_casa, name='mappatura_casa'),
]
