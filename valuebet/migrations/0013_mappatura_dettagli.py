from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('valuebet', '0012_strategia_ordine_prova'),
    ]

    operations = [
        migrations.AddField(
            model_name='mappatura',
            name='dettagli',
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
