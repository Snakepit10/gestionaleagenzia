from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('valuebet', '0013_mappatura_dettagli'),
    ]

    operations = [
        migrations.AlterField(
            model_name='mappatura',
            name='nota',
            field=models.TextField(blank=True),
        ),
    ]
