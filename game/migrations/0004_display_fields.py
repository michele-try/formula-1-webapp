import django.core.validators
from django.db import migrations, models

# Copie congelate: la migrazione non dipende da futuri cambi di game.models.
PARTICLES = frozenset({
    'de', 'del', 'della', 'der', 'den', 'di', 'da', 'dos', 'das', 'du',
    'van', 'von', 'le', 'la',
})
DEFAULT_COLOR = '#888888'
# Colori di riferimento delle livree, per nome di squadra normalizzato.
TEAM_COLORS = {
    'ferrari': '#E8002D', 'scuderia ferrari': '#E8002D',
    'mclaren': '#FF8000',
    'red bull': '#3671C6', 'red bull racing': '#3671C6', 'oracle red bull racing': '#3671C6',
    'mercedes': '#27F4D2', 'mercedes-amg': '#27F4D2',
    'aston martin': '#229971',
    'alpine': '#0093CC',
    'williams': '#64C4FF',
    'racing bulls': '#6692FF', 'visa cash app rb': '#6692FF', 'rb': '#6692FF',
    'kick sauber': '#52E252', 'sauber': '#52E252', 'stake f1 team kick sauber': '#52E252',
    'audi': '#F50537',
    'haas': '#B6BABD', 'moneygram haas': '#B6BABD',
    'cadillac': '#1E1E1E',
}


def surname(full_name, fallback):
    words = (full_name or '').split()
    if not words:
        return fallback
    start = len(words) - 1
    while start > 1 and words[start - 1] in PARTICLES:
        start -= 1
    return ' '.join(words[start:])[:40] or fallback


def fill(apps, schema_editor):
    Driver = apps.get_model('game', 'Driver')
    Team = apps.get_model('game', 'Team')
    for driver in Driver.objects.filter(short_name=''):
        driver.short_name = surname(driver.name, driver.code)
        driver.save(update_fields=['short_name'])
    for team in Team.objects.all():
        key = ' '.join(team.name.casefold().split())
        color = TEAM_COLORS.get(key, DEFAULT_COLOR)
        if team.color != color:
            team.color = color
            team.save(update_fields=['color'])


class Migration(migrations.Migration):

    dependencies = [
        ('game', '0003_session_cancel_and_substitution'),
    ]

    operations = [
        migrations.AddField(
            model_name='driver',
            name='short_name',
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name='team',
            name='color',
            field=models.CharField(default='#888888', max_length=7, validators=[django.core.validators.RegexValidator('^#[0-9A-Fa-f]{6}$', 'Usa un colore esadecimale nel formato #RRGGBB.')]),
        ),
        # Indietro non serve nulla: i campi vengono rimossi dalle operazioni inverse.
        migrations.RunPython(fill, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='driver',
            constraint=models.CheckConstraint(condition=models.Q(('short_name', ''), _negated=True), name='driver_short_name_not_empty'),
        ),
    ]
