from django.db import migrations, models


class Migration(migrations.Migration):
    """Il valore di un comando diventa testo senza limite: una strategia nuova (titolo e condizione) superava i 120
    caratteri e su Postgres la richiesta finiva in errore 500."""

    dependencies = [('valuebet', '0004_strategia_ordine')]

    operations = [
        migrations.AlterField(model_name='comando', name='valore', field=models.TextField(blank=True)),
    ]
