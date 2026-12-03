from django.contrib import admin

from .models import Accesso, Istantanea


@admin.register(Istantanea)
class IstantaneaAdmin(admin.ModelAdmin):
    list_display = ('nome', 'tipo', 'byte', 'creata_ms', 'ricevuta')
    exclude = ('dati',)
    readonly_fields = ('nome', 'tipo', 'byte', 'creata_ms', 'ricevuta')


@admin.register(Accesso)
class AccessoAdmin(admin.ModelAdmin):
    list_display = ('quando', 'utente', 'esito', 'indirizzo')
    list_filter = ('esito',)
