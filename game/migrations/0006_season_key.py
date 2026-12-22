from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [('game', '0005_membership_historical_only')]

    operations = [
        migrations.AlterField(
            model_name='season', name='year',
            field=models.PositiveSmallIntegerField(blank=True, null=True, unique=True),
        ),
        migrations.AddField(
            model_name='season', name='key',
            field=models.SlugField(blank=True, max_length=60, null=True, unique=True),
        ),
    ]
