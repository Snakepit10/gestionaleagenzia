from django.urls import path

from . import views

app_name = 'valuebet'

urlpatterns = [
    path('', views.home, name='home'),
    path('codice/', views.codice, name='codice'),
    path('esci/', views.esci, name='esci'),
    path('dati/<str:nome>/', views.dati, name='dati'),
    path('api/ricevi/', views.ricevi, name='ricevi'),
    path('api/righe/', views.righe, name='righe'),
    path('api/totali/', views.totali, name='totali'),
]
