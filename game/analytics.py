"""Statistiche della lega, limitate alle sessioni già chiuse."""
import colorsys
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.db.models import Exists, OuterRef, Prefetch, Subquery
from django.utils import timezone
from django.utils.translation import gettext

from .models import (
    DEFAULT_TEAM_COLOR, Membership, Pick, Revision, SeasonMembership, Session, SessionEntry, SessionResult,
)
from .scoring import RULES, score_session
from .services import SLOTS, counted_revisions, entry_gains

# Palette categorica dei giocatori, nell'ordine di assegnazione. Scelta per
# restare distinguibile su sfondo chiaro (contrasto con il bianco da 3,5:1 a
# 8,3:1, soglia WCAG 3:1 per gli elementi grafici) e con le discromatopsie:
# distanza CIEDE2000 minima tra due colori 14,8 a vista normale e almeno 9,4
# nelle simulazioni di deuteranopia, protanopia e tritanopia (Machado 2009).
# I primi colori sono i più lontani tra loro, così i gruppi piccoli ne
# beneficiano; oltre il decimo giocatore i colori ricominciano tratteggiati.
COLORS = (
    '#1d4fa8',  # blu
    '#a6810f',  # ocra
    '#e0456f',  # rosa lampone
    '#0b8462',  # verde smeraldo
    '#7342e8',  # viola
    '#2a8fd0',  # azzurro
    '#7b3d19',  # marrone
    '#a1619a',  # malva
    '#365c40',  # verde bosco
    '#55506b',  # ardesia
)
LIMITS = [timedelta(minutes=m) for m in (5, 15, 60, 360, 1440)]
BANDS = ('≤5 min', '5–15 min', '15–60 min', '1–6 h', '6–24 h', '>24 h')
HEX_COLOR = re.compile(r'^#[0-9A-Fa-f]{6}$')
# Media del gruppo nell'istogramma del potenziale: stacco dal colore squadra.
MEAN_HUE_TARGET, MEAN_HUE_SHIFT = 250, 12  # gradi
MEAN_CONTRAST = 2.0

# REGOLA DA CONFERMARE CON IL PROPRIETARIO.
# Voto su un pilota che non partecipa più (iscrizione sostituita o ritirata) in
# una sessione con esito ufficiale. True: conta come posizione giocata e
# sbagliata (errore, coerente con 0 punti). False: la posizione esce dalla
# precisione e conta come non giocata, come una posizione lasciata vuota.
# In entrambi i casi la scelta resta nei conteggi per pilota, con 0 punti.
# Regola confermata dal proprietario il 20/12/2026: conta come errore.
INACTIVE_PICK_IS_MISS = True


def _outcome(pick, official):
    """Esito di una scelta per la precisione: True centro, False errore, None escluso."""
    if not pick.entry.active:
        return False if INACTIVE_PICK_IS_MISS else None
    return official.get(pick.slot) == pick.entry_id


def _rank(rows, field):
    """Mantiene l'ordine alfabetico per i pari merito (1, 1, 3)."""
    rows.sort(key=lambda row: -row[field])
    _positions(rows, field)


def _positions(rows, field):
    """Posizioni condivise (1, 1, 3) su righe già ordinate: pari valore di field."""
    for i, row in enumerate(rows):
        if not i or row[field] != rows[i - 1][field]:
            rank = i + 1
        row['rank'] = rank


def _medal(player):
    """Oro, argento o bronzo in base alla posizione; i pari merito condividono la medaglia.

    Con posizioni 1, 1, 3 ci sono due ori e un bronzo. Chi ha 0 punti non ha
    medaglia, così a inizio stagione la classifica non è tutta d'oro.
    """
    if player['total'] > 0 and player['rank'] <= 3:
        return ('gold', 'silver', 'bronze')[player['rank'] - 1]
    return ''


def _bars(rows, field, key=None):
    rows.sort(key=key or (lambda row: -row[field]))
    scale = max((row[field] for row in rows), default=0) or 1
    return [dict(row, width=round(row[field] * 100 / scale)) for row in rows]


def _pilot(entry):
    """Etichetta del pilota: sigla, cognome e colore della squadra dell'iscrizione."""
    color = entry.color
    return dict(
        code=entry.driver.code, surname=entry.driver.short_name,
        color=color if HEX_COLOR.match(color or '') else DEFAULT_TEAM_COLOR,
    )


def _pair_order(pair):
    """Migliore coppia di un giocatore: più punti, poi più scelte, poi cognome alfabetico."""
    return -pair['points'], -pair['votes'], pair['surname'].casefold(), pair['code']


def _per_choice_order(row):
    """Modalità «Per scelta»: media più alta, poi più scelte, poi cognome alfabetico."""
    return -row['avg'], -row['votes'], row['surname'].casefold(), row['code']


def _hit_order(row):
    return -row['hit_rate'], -row['votes'], row['surname'].casefold(), row['code']


def _lost_rows(pilots, potential, earned, member_pk):
    """Totali stagionali completi e righe con sole perdite positive."""
    if member_pk is None:
        return [], dict(potential=0, base=0, lost=0)
    rows = []
    for code, pilot in pilots.items():
        available = potential[code]
        obtained = earned[member_pk, code]
        rows.append(dict(pilot, potential=available, base=obtained, lost=available - obtained))
    totals = {field: sum(p[field] for p in rows) for field in ('potential', 'base', 'lost')}
    lost = sorted((p for p in rows if p['lost'] > 0),
                  key=lambda p: (-p['lost'], p['surname'].casefold(), p['code']))
    return lost, totals


def _luminance(color):
    """Luminanza relativa WCAG di un colore #rrggbb."""
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(first, second):
    """Rapporto di contrasto WCAG, da 1 a 21."""
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


def _mean_color(color):
    """Colore della media: tinta poco ruotata verso il blu-viola e contrasto >= 2 con la squadra."""
    def to_hex(rgb):
        return '#' + ''.join(f'{round(255 * c):02x}' for c in rgb)

    hue, saturation, value = colorsys.rgb_to_hsv(*(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    # Percorso più breve verso la tinta di arrivo, senza superarla.
    distance = (MEAN_HUE_TARGET - 360 * hue + 180) % 360 - 180
    hue = (hue + max(-MEAN_HUE_SHIFT, min(MEAN_HUE_SHIFT, distance)) / 360) % 1

    # Il contrasto si misura sul colore già arrotondato, quello mostrato.
    for step in range(101):
        candidate = to_hex(colorsys.hsv_to_rgb(hue, saturation, max(0, value - step / 100)))
        if _contrast(color, candidate) >= MEAN_CONTRAST:
            return candidate
    # Squadra troppo scura: si schiarisce. Il bianco finale basta sempre.
    rotated = colorsys.hsv_to_rgb(hue, saturation, value)
    for step in range(1, 101):
        candidate = to_hex(c + (1 - c) * step / 100 for c in rotated)
        if _contrast(color, candidate) >= MEAN_CONTRAST:
            break
    return candidate


def _potential_chart(pilots, potential, earned, voters, member_pk):
    """Una scala comune per potenziale, media della lega e valore personale."""
    scale = max(potential.values(), default=0) or 1
    rows = []
    for code, pilot in pilots.items():
        value = potential[code]
        personal = earned[member_pk, code] if member_pk is not None else None
        # La media include anche chi non ha guadagnato punti con questo pilota,
        # purché abbia almeno un pronostico chiuso nella stagione.
        mean = sum(earned[pk, code] for pk in voters) / len(voters) if voters else None
        rows.append(dict(
            pilot, points=value, width=100 * value / scale,
            mean_color=_mean_color(pilot['color']),
            mean=mean, mean_width=100 * mean / scale if mean is not None else None,
            personal=personal, personal_width=100 * personal / scale if personal is not None else None,
            # Nei totali nessuno supera il potenziale: la barra è sempre la più alta.
            mean_above=False, exceeded=False, marker=bool(value) and personal is not None,
            points_note='', mean_note='', personal_note='',
        ))
    return sorted(rows, key=lambda p: (-p['points'], p['surname'].casefold(), p['code']))


def _potential_avg_chart(pilots, potential, positions, earned, choices, member_pk):
    """Modalità «Per scelta»: punti base, senza bonus, per posizione o per scelta.

    Potenziale: punti disponibili / posizioni ufficiali ottenute (0 senza posizioni).
    Media del gruppo: punti di tutti / scelte valutate di tutti, non media di medie.
    Tu: i propri punti / le proprie scelte. Senza scelte il valore manca (None), non è 0.
    earned e choices hanno le stesse chiavi (giocatore, pilota) e le stesse sessioni.
    """
    group_points, group_choices = Counter(), Counter()
    for (_, code), count in choices.items():
        group_choices[code] += count
    for (_, code), points in earned.items():
        group_points[code] += points

    def ratio(points, count):
        """Valore e dettaglio «punti/conteggio»; None e vuoto senza conteggio."""
        return (points / count, f' ({points}/{count})') if count else (None, '')

    rows = []
    for code, pilot in pilots.items():
        value, note = ratio(potential[code], positions[code])
        mean, mean_note = ratio(group_points[code], group_choices[code])
        own = member_pk, code
        personal, personal_note = ratio(earned[own], choices[own]) if member_pk is not None else (None, '')
        rows.append(dict(
            pilot, points=value or 0, points_note=note, mean=mean, mean_note=mean_note,
            personal=personal, personal_note=personal_note, mean_color=_mean_color(pilot['color']),
        ))
    # Chi sceglie il pilota solo nelle posizioni che valgono di più supera il
    # potenziale medio: la scala comprende tutti e tre i valori.
    scale = max((value for row in rows for value in (row['points'], row['mean'], row['personal'])
                 if value is not None), default=0) or 1
    for row in rows:
        row['width'] = 100 * row['points'] / scale
        for field in ('mean', 'personal'):
            row[f'{field}_width'] = 100 * row[field] / scale if row[field] is not None else None
        row['mean_above'] = (row['mean'] or 0) > row['points']
        row['exceeded'] = row['mean_above'] or (row['personal'] or 0) > row['points']
        # Anche a 0: distingue una scelta senza punti da un pilota mai scelto.
        row['marker'] = row['personal'] is not None
    return sorted(rows, key=lambda p: (-p['points'], p['surname'].casefold(), p['code']))


def _potential_drivers(season, schedule, results, base, ticks, choices, voters, member_pk, rule):
    """Punti e tick disponibili dai risultati ufficiali, anche senza pronostici."""
    entries = SessionEntry.objects.filter(session__weekend__season=season).select_related(
        'driver', 'team',
    ).order_by('session__weekend__round_no', 'session__kind', 'pk')
    pilots, codes = {}, {}
    for entry in entries:
        code = entry.driver.code
        codes[entry.pk] = code
        # Come negli altri grafici, l'iscrizione più recente determina il colore.
        pilots[code] = _pilot(entry)

    potential, potential_ticks, positions = Counter(), Counter(), Counter()
    for sessions in schedule.values():
        race = sessions.get('race')
        # Un podio completo rende disponibile il bonus podio e, se presente
        # una pole ufficiale, anche il bonus weekend. Ogni scelta può avere
        # al massimo un tick bonus, come nella metrica Hit rate.
        complete_podium = race is not None and set(SLOTS['race']) <= results.get(race.pk, {}).keys()
        for session in sessions.values():
            for slot, entry_id in results.get(session.pk, {}).items():
                code = codes[entry_id]
                potential[code] += rule.points[slot]
                positions[code] += 1
                potential_ticks[code] += 1 + complete_podium

    rows = [dict(pilot, points=potential[code]) for code, pilot in pilots.items()]
    bars = _bars(rows, 'points', key=lambda p: (-p['points'], p['surname'].casefold(), p['code']))
    lost_points, point_totals = _lost_rows(pilots, potential, base, member_pk)
    lost_ticks, tick_totals = _lost_rows(pilots, potential_ticks, ticks, member_pk)

    return {
        'potential_drivers': bars,
        'potential_scale': max(potential.values(), default=0),
        'potential_points_chart': _potential_chart(pilots, potential, base, voters, member_pk),
        'potential_avg_chart': _potential_avg_chart(pilots, potential, positions, base, choices, member_pk),
        'potential_ticks_chart': _potential_chart(pilots, potential_ticks, ticks, voters, member_pk),
        'potential_tick_scale': max(potential_ticks.values(), default=0),
        'potential_voter_count': len(voters),
        'my_lost_drivers': lost_points,
        'my_lost_totals': point_totals,
        'my_lost_tick_drivers': lost_ticks,
        'my_lost_tick_totals': tick_totals,
    }


def _drivers(players, choices, base, bonuses, pilots, ticks=None):
    ticks = ticks or Counter()
    drivers, pairs = [], []
    # Con le regole 2027 un pilota può portare bonus (quota del poleman) senza essere stato scelto.
    for code in sorted({code for _, code in choices} | {code for (_, code), extra in bonuses.items() if extra}):
        driver = dict(pilots[code], votes=0, base=0, bonus=0, points=0, ticks=0)
        for pk, player in players.items():
            key = pk, code
            if choices[key] or bonuses[key]:
                points = base[key] + bonuses[key]
                pairs.append(dict(
                    pilots[code], pk=pk, name=player['name'], me=player['me'],
                    votes=choices[key], base=base[key], bonus=bonuses[key], points=points,
                    ticks=ticks[key],
                    hit_rate=100 * ticks[key] / choices[key] if choices[key] else 0,
                ))
                driver['votes'] += choices[key]
                driver['base'] += base[key]
                driver['bonus'] += bonuses[key]
                driver['points'] += points
                driver['ticks'] += ticks[key]
        driver['avg'] = driver['points'] / driver['votes'] if driver['votes'] else 0
        driver['hit_rate'] = 100 * driver['ticks'] / driver['votes'] if driver['votes'] else 0
        drivers.append(driver)
    for pair in pairs:
        pair['avg'] = pair['points'] / pair['votes'] if pair['votes'] else 0
    _rank(pairs, 'points')
    # Migliori amici: una riga per giocatore con la sua coppia migliore secondo
    # _pair_order (punti, poi scelte, poi cognome del pilota in ordine alfabetico).
    # I giocatori senza scelte valutate non compaiono. Le righe sono poi ordinate
    # per punti con posizioni condivise (1, 1, 3) e, a pari punti, per giocatore.
    best = {}
    for pair in sorted(pairs, key=_pair_order):
        best.setdefault(pair['pk'], dict(pair))
    friends = sorted(best.values(), key=lambda pair: pair['name'])
    _rank(friends, 'points')
    # Migliori amici «Per scelta»: per ogni giocatore il pilota con la media
    # punti/scelte più alta (spareggio: più scelte, poi cognome). Righe ordinate
    # per media, poi scelte, poi giocatore; posizioni condivise a pari media.
    best_avg = {}
    for pair in sorted(pairs, key=_per_choice_order):
        best_avg.setdefault(pair['pk'], dict(pair))
    friends_avg = sorted(
        best_avg.values(), key=lambda p: (-p['avg'], -p['votes'], p['name'].casefold(), p['name']),
    )
    _positions(friends_avg, 'avg')
    best_hit = {}
    for pair in sorted(pairs, key=_hit_order):
        best_hit.setdefault(pair['pk'], dict(pair))
    friends_hit = sorted(
        best_hit.values(), key=lambda p: (-p['hit_rate'], -p['votes'], p['name'].casefold(), p['name']),
    )
    _positions(friends_hit, 'hit_rate')
    # Pagina personale: solo le coppie del giocatore collegato.
    mine = sorted((dict(p) for p in pairs if p['me']), key=_pair_order)
    drivers.sort(key=lambda driver: -driver['votes'])
    chosen = [driver for driver in drivers if driver['votes']]
    return {
        'pairs': pairs,
        'best_friends': friends,
        'best_friends_avg': friends_avg,
        'best_friends_hit': friends_hit,
        'my_drivers': mine,
        'my_totals': {
            field: sum(p[field] for p in mine) for field in ('votes', 'base', 'bonus', 'points')
        },
        'popular': _bars(chosen, 'votes'),
        'productive': _bars(drivers, 'points'),
        'productive_avg': _bars(chosen, 'avg', key=_per_choice_order),
        'productive_hit': _bars(chosen, 'hit_rate', key=_hit_order),
    }


def _plots(players, rounds, submissions, voters):
    """Grafici per giocatore: solo chi ha almeno un pronostico in una sessione chiusa.

    Chi è iscritto ma non ha mai votato nella stagione (per esempio un gestore che
    non gioca) resta in classifica e nel dettaglio per GP, ma non nei grafici.
    Chi ha votato compare sempre, anche con 0 punti.
    """
    players = {pk: player for pk, player in players.items() if pk in voters}
    # Coordinate intere per SVG, indipendenti dai separatori decimali locali.
    peak = max((p['total'] for p in players.values()), default=0)
    step = max(1, (peak + 3) // 4)
    for pk, player in players.items():
        player['line'] = ' '.join(
            f'{i * 100},{200 - round(50 * value / step)}'
            for i, value in enumerate([0, *player['cumulative']])
        )
        times = submissions[pk]
        player['sent'] = len(times)
        known = [interval for interval in times.values() if interval is not None]
        player['timed'] = len(known)
        if known:
            counts = Counter(bisect_left(LIMITS, interval) for interval in known)
            percentages = [100 * counts[i] / len(known) for i in range(len(BANDS))]
            player['percentages'] = percentages
            player['histogram'] = '0,200 ' + ' '.join(
                f'{x},{200 - round(2 * percent)}'
                for i, percent in enumerate(percentages)
                for x in (100 * i, 100 * (i + 1))
            ) + ' 600,200'
    return {
        'rounds': rounds,
        'plot_width': 100 * len(rounds),
        'min_width': 46 * (len(rounds) + 1),
        'scale': [step * i for i in range(4, -1, -1)],
        'bands': BANDS,
        'timed': sum(p['timed'] for p in players.values()),
        'sent': sum(p['sent'] for p in players.values()),
        # Disegna il profilo personale per ultimo, anche in caso di sovrapposizioni.
        'profiles': sorted(players.values(), key=lambda p: p['me']),
    }


def _accuracy():
    return {
        slot: dict(label='Pole Q3' if slot == 'pole' else slot, hits=0, played=0, chances=0)
        for slot in (*SLOTS['pole'], *SLOTS['race'])
    }


def _versus_pk(raw, member, voters):
    """Giocatore scelto per il confronto, o None se il parametro non è valido.

    Valgono solo i pk interi di altri giocatori presenti nei grafici: iscritti
    attivi della stessa lega (e partecipanti, nelle stagioni archiviate) con
    almeno un pronostico chiuso. Ogni altro valore è ignorato senza errori, così
    un pk qualsiasi non rivela nulla su chi non compare già nei grafici.
    """
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
        return None
    pk = int(raw)
    return pk if pk in voters and pk != member.pk else None


def _versus_drivers(member_pk, rival_pk, choices, pilots):
    """Conteggi delle scelte pubbliche valutate, senza dati della pagina personale."""
    codes = {code for pk, code in choices if pk in (member_pk, rival_pk)}
    return sorted(
        (dict(pilots[code], own=choices[member_pk, code], other=choices[rival_pk, code])
         for code in codes),
        key=lambda row: (row['surname'].casefold(), row['code']),
    )


def _position_charts(races, results, votes, member_pk):
    """Posizione vera e prevista di ogni pilota nei podi: 1, 2, 3, oppure 4 se è fuori dal podio.

    truth: per ogni posizione vera, la previsione media del titolare e del gruppo.
    guess: per ogni previsione del titolare, la posizione vera media e la previsione
    media del gruppo nelle stesse gare. Il gruppo sono gli altri giocatori: con il
    titolare dentro, in guess la curva si avvicinerebbe alla bisettrice per costruzione.
    Contano le gare con podio ufficiale completo corse dal pilota e votate dal giocatore;
    un pilota non scelto è previsto fuori dal podio. Ogni punto è None senza osservazioni.
    In elenco resta solo chi, in queste gare, è arrivato o è stato messo sul podio da qualcuno.
    La distanza è la media di |previsione - posizione vera|: a differenza della media delle
    posizioni, errori opposti non si compensano.
    """
    places = {slot: i for i, slot in enumerate(SLOTS['race'], 1)}
    out = len(places) + 1
    pilots = {}
    # Per pilota e gara: posizione vera e previsioni {giocatore: posizione}.
    history = defaultdict(list)
    predicted = defaultdict(dict)  # gara -> giocatore -> {iscrizione: posizione}
    for (pk, session_id), revision in votes.items():
        if session_id in races:
            picks = predicted[session_id][pk] = {}
            for pick in revision.picks.all():
                # Un doppione dello storico vale per la posizione migliore.
                picks[pick.entry_id] = min(places[pick.slot], picks.get(pick.entry_id, out))
    entries = SessionEntry.objects.filter(
        session_id__in=races, status=SessionEntry.ACTIVE,
    ).select_related('driver', 'team').order_by('session__weekend__round_no', 'pk')
    for entry in entries:
        official = results.get(entry.session_id, {})
        if not places.keys() <= official.keys():
            continue
        true = next((place for slot, place in places.items() if official[slot] == entry.pk), out)
        pilots[entry.driver.code] = _pilot(entry)
        history[entry.driver.code].append((true, {
            pk: picks.get(entry.pk, out) for pk, picks in predicted[entry.session_id].items()
        }))

    def point(races_here, observations):
        """observations: coppie (valore, errore assoluto). races_here: gare con almeno un'osservazione."""
        if not observations:
            return None
        return dict(y=sum(value for value, _ in observations) / len(observations), races=races_here,
                    distance=sum(error for _, error in observations) / len(observations),
                    hits=sum(not error for _, error in observations), votes=len(observations))

    def others(rows):
        rows = [(true, [place for pk, place in votes_.items() if pk != member_pk]) for true, votes_ in rows]
        return point(sum(bool(places_) for _, places_ in rows),
                     [(place, abs(place - true)) for true, places_ in rows for place in places_])

    charts = []
    for code, pilot in pilots.items():
        rows = history[code]
        if not any(place < out for true, votes_ in rows for place in (true, *votes_.values())):
            continue
        mine = [(true, votes_) for true, votes_ in rows if member_pk in votes_]
        grid = range(1, out + 1)
        when_true = {x: [row for row in rows if row[0] == x] for x in grid}
        when_guess = {x: [row for row in mine if row[1][member_pk] == x] for x in grid}
        charts.append(dict(
            code=code, surname=pilot['surname'], color=pilot['color'],
            picks=sum(len(when_guess[x]) for x in places.values()),
            podiums=sum(len(when_true[x]) for x in places.values()),
            truth=dict(
                own=[point(len(own), [(row[1][member_pk], abs(row[1][member_pk] - x)) for row in own])
                     for x in grid for own in [[row for row in when_true[x] if member_pk in row[1]]]],
                group=[others(when_true[x]) for x in grid],
            ),
            guess=dict(
                real=[point(len(when_guess[x]), [(row[0], abs(row[0] - x)) for row in when_guess[x]]) for x in grid],
                group=[others(when_guess[x]) for x in grid],
            ),
        ))
    # All'apertura il pilota messo più spesso sul podio, poi quello con più podi veri.
    first = min(charts, key=lambda p: (-p['picks'], -p['podiums'], p['surname'].casefold()), default=None)
    charts.sort(key=lambda p: (p['surname'].casefold(), p['code']))
    return {'position_charts': charts, 'position_default': first['code'] if first else ''}


def report(member, season, versus=None, scoring_rules=None):
    # Il confronto dei regolamenti usa gli stessi pronostici e risultati pubblici,
    # senza modificare i punti ufficiali memorizzati per la stagione.
    rule_code = scoring_rules if scoring_rules in RULES else season.scoring_rules
    rule = RULES[rule_code]
    # Tutti gli iscritti della lega, anche inattivi o mai votanti, in ordine di
    # iscrizione (pk): la posizione in questo elenco fissa il colore del giocatore,
    # così chi inizia a votare più tardi non fa slittare i colori degli altri.
    enrollment = SeasonMembership.objects.filter(member_id=OuterRef('pk'), season=season)
    roster = list(Membership.objects.filter(league_id=member.league_id).annotate(
        season_active=Subquery(enrollment.values('active')[:1]),
        participated=Exists(Revision.objects.filter(
            prediction__member_id=OuterRef('pk'), prediction__session__weekend__season=season,
        )),
    ).order_by('pk').values(
        'pk', 'user__username', 'active', 'user__is_active', 'participated', 'historical_only',
        'manager', 'season_active',
    ))
    palette = {row['pk']: i for i, row in enumerate(roster)}
    members = [row for row in roster if row['active'] and row['user__is_active']]
    if member.pk not in {row['pk'] for row in members if not row['historical_only']}:
        raise PermissionDenied
    if season.archived:
        members = [row for row in members if (row['manager'] and row['participated'])
                   or (not row['manager'] and row['season_active'] is not None)]
    else:
        members = [row for row in members if not row['historical_only']
                   and (row['manager'] or row['season_active'] is not None)]
    members.sort(key=lambda row: row['user__username'])
    players = {
        row['pk']: dict(name=row['user__username'], me=row['pk'] == member.pk,
                        total=0, pole=0, race=0, bonus=0, cumulative=[],
                        dnf=row['season_active'] is False and not row['manager'])
        for row in members
    }
    season_participant = member.pk in players
    now = timezone.now()
    schedule = defaultdict(dict)
    closed, cancelled = {}, set()
    for session in Session.objects.filter(weekend__season=season).select_related(
        'weekend', 'window',
    ).order_by('weekend__round_no', 'kind'):
        schedule[session.weekend][session.kind] = session
        if season.archived or (session.window.deadline and session.window.deadline <= now):
            closed[session.pk] = session
            # Sessione senza esito: niente punti, precisione, partecipazione o scelte.
            if session.cancelled:
                cancelled.add(session.pk)

    results = defaultdict(dict)
    official = SessionResult.objects.filter(
        version__official=True, version__session_id__in=closed.keys() - cancelled,
    )
    for session_id, slot, entry_id in official.values_list('version__session_id', 'slot', 'entry_id'):
        results[session_id][slot] = entry_id
    gains = entry_gains(rule, [pair for slots in results.values() for pair in slots.items()])
    # Il poleman vero riceve la sua quota di bonus podio anche da chi non lo ha scelto.
    polemen = {
        entry.pk: entry for entry in SessionEntry.objects.filter(
            pk__in=[slots['pole'] for slots in results.values() if 'pole' in slots],
        ).select_related('driver', 'team')
    } if rule.podium_pole_bonus else {}

    # L'ultimo invio chiuso conta anche in attesa di risultato. Un batch
    # condiviso fra pole e podio (Monaco) produce una sola osservazione.
    submissions = defaultdict(dict)
    votes = {}
    revisions = counted_revisions().filter(
        prediction__member_id__in=players, prediction__session_id__in=closed,
    ).select_related('prediction').prefetch_related(
        Prefetch('picks', queryset=Pick.objects.select_related('entry__driver', 'entry__team')),
    )
    for revision in revisions:
        pk = revision.prediction.member_id
        session = closed[revision.prediction.session_id]
        when = revision.submitted_at
        submissions[pk][revision.batch_id] = session.window.deadline - when if when and session.window.deadline else None
        votes[pk, session.pk] = revision
    # Ha fatto almeno un pronostico chiuso nella stagione, anche in una sessione annullata.
    voters = {pk for pk, _ in votes}
    # Colore stabile per giocatore: indice nell'ordine di iscrizione (pk) tra
    # tutti gli iscritti della lega, anche se nei grafici compaiono solo i
    # votanti. Non dipende da chi guarda, dai punti né da chi ha già votato; un
    # nuovo iscritto prende il colore successivo senza spostare gli esistenti.
    for pk in sorted(pk for pk in players if pk in voters):
        i = palette[pk]
        players[pk]['color'] = COLORS[i % len(COLORS)]
        players[pk]['dashed'] = i >= len(COLORS)
        players[pk]['series'] = i  # aggancia voce di legenda e linee nei grafici
    for player in players.values():
        player.setdefault('color', COLORS[0])
        player.setdefault('dashed', False)

    # Precisione e partecipazione di ogni giocatore, con le stesse regole: la
    # dashboard mostra la propria e, su richiesta, quella di un avversario.
    accuracy = {pk: _accuracy() for pk in players}
    choices, base, bonuses = Counter(), Counter(), Counter()
    ticks = Counter()
    pilots = {}
    rounds, breakdown = [], []
    for weekend, sessions in schedule.items():
        scored = any(s.pk in results for s in sessions.values())
        if scored:
            rounds.append(weekend)
        rows = []
        for pk, player in players.items():
            row = dict(name=player['name'], me=player['me'], total=0, pole='—', race='—',
                       bonus='—')
            poleman = None
            pole = sessions.get('pole')
            official_pole = polemen.get(results[pole.pk].get('pole')) if pole and pole.pk in results else None
            for kind, session in sessions.items():
                sid = session.pk
                if sid not in closed:
                    row[kind] = gettext('Da chiudere')
                    continue
                if sid in cancelled:
                    row[kind] = gettext('Annullata')
                    continue
                if sid not in results:
                    row[kind] = gettext('In attesa')
                    continue
                stats = accuracy[pk]
                # Tutte le occasioni ufficiali della stagione valgono anche per
                # chi si iscrive a stagione iniziata (decisione del proprietario).
                for slot in SLOTS[kind]:
                    stats[slot]['chances'] += 1
                revision = votes.get((pk, sid))
                if not revision:
                    row[kind] = gettext('Assente')
                    continue
                picks = list(revision.picks.all())
                outcomes = {pick.pk: _outcome(pick, results[sid]) for pick in picks}
                hits = {pick.slot for pick in picks if outcomes[pick.pk]}
                score = score_session(rule, hits, kind, pole_hit=poleman is not None, gains={
                    slot: gains.get(entry_id, 0) for slot, entry_id in results[sid].items()})
                # Pole e Gara mostrano i punti base; i bonus (podio, weekend
                # perfetto e guadagni, registrati sulla gara) hanno una colonna propria.
                extra = score.bonus
                row[kind] = score.base if score.points else gettext('0 · Errato')
                row['bonus'] = (row['bonus'] if row['bonus'] != '—' else 0) + extra
                row['total'] += score.points
                player[kind] += score.base
                player['bonus'] += extra
                for pick in picks:
                    key = pk, pick.entry.driver.code
                    # In ordine di round: vale il colore della squadra più recente.
                    pilots[key[1]] = _pilot(pick.entry)
                    choices[key] += 1
                    hit = outcomes[pick.pk]
                    if hit is not None:
                        stats[pick.slot]['played'] += 1
                        stats[pick.slot]['hits'] += int(hit)
                    if hit:
                        base[key] += rule.points[pick.slot]
                        ticks[key] += 1
                        if kind == 'pole':
                            poleman = key
                        else:
                            if score.podium_bonus:
                                bonuses[key] += rule.podium_share
                            # Il guadagno dipende dalla gara del pilota: non dà un tick in più.
                            if rule.gains:
                                bonuses[key] += gains.get(pick.entry_id, 0)
                            ticks[key] += bool(score.podium_bonus or score.combined_bonus)
                            if score.combined_bonus:
                                bonuses[key] += rule.combined_race_bonus
                # I cinque punti del weekend perfetto: due alla pole, uno per posizione del podio.
                if score.combined_bonus and poleman:
                    bonuses[poleman] += rule.combined_pole_bonus
                    ticks[poleman] += 1
                if score.podium_bonus and rule.podium_pole_bonus:
                    if official_pole:
                        key = pk, official_pole.driver.code
                        pilots.setdefault(key[1], _pilot(official_pole))
                        ticks[key] += poleman is not None
                    else:
                        # Qualifica annullata o in attesa: la quota va al vincitore della gara.
                        key = pk, next(pick.entry.driver.code for pick in picks if pick.slot == 'P1')
                    bonuses[key] += rule.podium_pole_bonus
            player['total'] += row['total']
            if scored:
                player['cumulative'].append(player['total'])
            rows.append(row)
        # Nel weekend: punti del weekend decrescenti, a parità nome alfabetico.
        rows.sort(key=lambda row: (-row['total'], row['name'].casefold(), row['name']))
        # Punti per weekend: solo i GP della stagione mostrata con almeno una
        # sessione chiusa; i GP futuri non hanno ancora nulla da mostrare.
        if any(s.pk in closed for s in sessions.values()):
            breakdown.append(dict(weekend=weekend, scored=scored, rows=rows))
    # Dal più recente al più vecchio; il primo è aperto nel modello.
    breakdown.reverse()

    ranking = [player for player in players.values() if not player['dnf']]
    _rank(ranking, 'total')
    for player in ranking:
        player['medal'] = _medal(player)
    withdrawn = sorted((player for player in players.values() if player['dnf']),
                       key=lambda player: (-player['total'], player['name']))
    for player in withdrawn:
        player['rank'] = None
        player['medal'] = ''
    ranking.extend(withdrawn)
    for stats in accuracy.values():
        for stat in stats.values():
            if stat['played']:
                stat['rate'] = round(stat['hits'] * 100 / stat['played'])
    mine = list(accuracy.get(member.pk, _accuracy()).values())
    # Versus: solo tra chi compare nei grafici; la scelta non valida è ignorata.
    rivals = sorted(
        (dict(pk=pk, name=players[pk]['name'], color=players[pk]['color'],
              dashed=players[pk]['dashed']) for pk in voters if pk != member.pk),
        key=lambda rival: (rival['name'].casefold(), rival['name']),
    )
    rival = _versus_pk(versus, member, voters)
    versus_drivers = []
    if rival is not None:
        rival = next(r for r in rivals if r['pk'] == rival)
        rival['accuracy'] = list(accuracy[rival['pk']].values())
        mine = [dict(stat, other=other) for stat, other in zip(mine, rival['accuracy'])]
        versus_drivers = _versus_drivers(member.pk, rival['pk'], choices, pilots)
    return {
        'scoring_rule': rule, 'scoring_rule_code': rule_code,
        'season_participant': season_participant,
        'ranking': ranking, 'breakdown': breakdown, 'accuracy': mine,
        'versus_options': rivals, 'versus': rival, 'versus_drivers': versus_drivers,
        'my_color': players.get(member.pk, {}).get('color', COLORS[0]),
        'pending': len(closed) - len(cancelled) - len(results), 'official_count': len(results),
        'cancelled_count': len(cancelled),
        **_drivers(players, choices, base, bonuses, pilots, ticks),
        **_potential_drivers(season, schedule, results, base, ticks, choices, voters,
                             member.pk if season_participant else None, rule),
        **_position_charts(
            {sid for sid, session in closed.items() if session.kind == 'race' and sid in results},
            results, votes, member.pk),
        'voted': member.pk in voters,
        **_plots(players, rounds, submissions, voters),
    }
