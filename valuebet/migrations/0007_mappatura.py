from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('valuebet', '0006_strategia_importo'),
    ]

    operations = [
        migrations.CreateModel(
            name='Mappatura',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(max_length=10)),
                ('sport', models.CharField(max_length=30)),
                ('pinnacle', models.CharField(max_length=200)),
                ('paese', models.CharField(blank=True, max_length=80)),
                ('proposta', models.CharField(blank=True, max_length=200)),
                ('origine', models.CharField(blank=True, max_length=20)),
                ('fiducia', models.FloatField(null=True)),
                ('candidati', models.JSONField(blank=True, default=list)),
                ('nota', models.CharField(blank=True, max_length=300)),
                ('scelta', models.CharField(blank=True, max_length=200)),
                ('scelta_paese', models.CharField(blank=True, max_length=80)),
                ('come', models.CharField(blank=True, max_length=12)),
                ('rifiutate', models.JSONField(blank=True, default=list)),
                ('visto_ms', models.BigIntegerField(default=0)),
                ('deciso_ms', models.BigIntegerField(null=True)),
                ('utente', models.CharField(blank=True, max_length=150)),
            ],
            options={'ordering': ['tipo', 'sport', 'pinnacle']},
        ),
        migrations.AddConstraint(
            model_name='mappatura',
            constraint=models.UniqueConstraint(fields=('tipo', 'sport', 'pinnacle'), name='vb_mappatura_unica'),
        ),
    ]
