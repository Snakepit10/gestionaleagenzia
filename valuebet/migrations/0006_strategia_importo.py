from django.db import migrations, models


class Migration(migrations.Migration):
    """Ogni strategia può avere il suo importo a giocata (11/12/2026, il titolare: "fammi inserire importo")."""

    dependencies = [('valuebet', '0005_comando_valore_lungo')]

    operations = [
        migrations.AddField(model_name='strategia', name='importo_eur', field=models.IntegerField(null=True)),
    ]
