"""Revisione QA indipendente delle viste grafiche: tabella unica, classifica, piloti.

Esiti attesi derivati a mano da docs/game_rules.md e docs/analytics.md, senza
consultare i test degli autori. Punti: pole 5; P1 2, P2 3, P3 4; podio esatto
+6 (15 in tutto); pole e podio esatti +5 combinato registrato sulla gara (25).

Segretezza: fino alla chiusura di ciascun pronostico solo l'autore lo vede. In un
GP ordinario dopo Q1 le pole sono visibili, i podi restano segreti fino al giro
di formazione. A Monaco pole e podio si svelano insieme a Q1.

Tecnica principale per la segretezza: prova differenziale. Si rende la pagina di
un osservatore, un altro giocatore cambia il voto ancora segreto, si rende di
nuovo: l'HTML (a meno del token CSRF) deve essere identico. Così nessuna forma di
fuga (sigla, cognome, data-*, title, JSON, commenti, ordine) passa inosservata.
"""
import re
from datetime import timedelta
from html import unescape
from itertools import count
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import services
from .analytics import COLORS, report
from .models import (
    Driver, League, Membership, Season, SeasonMembership, Session, SessionEntry, Team, VotingWindow, Weekend,
)

# Sigla -> cognome. I cognomi non seguono l'ordine delle sigle, per scoprire
# ordinamenti fatti sulla sigla invece che sul cognome.
DRIVERS = {
    'AAA': 'Zorzi', 'BBB': 'Bianchi', 'CCC': 'Ciampi', 'DDD': 'Doria',
    'EEE': 'Esposito', 'FFF': 'Ferri', 'GGG': 'Gialli',
}
CSRF = re.compile(r'name="csrfmiddlewaretoken" value="[^"]*"')


def normalize(html):
    return CSRF.sub('name="csrfmiddlewaretoken" value=""', html)


def text(fragment):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', fragment)).split())


def walk(obj, seen=None):
    """Tutti gli oggetti annidati in dict, liste e tuple del contesto."""
    seen = seen if seen is not None else set()
    if id(obj) in seen:
        return
    seen.add(id(obj))
    yield obj
    if isinstance(obj, dict):
        for value in obj.values():
            yield from walk(value, seen)
    elif isinstance(obj, (list, tuple, set)):
        for value in obj:
            yield from walk(value, seen)


class UIBase(TestCase):
    def setUp(self):
        User = get_user_model()
        self.league = League.objects.create(name='Lega QA')
        self.users, self.m = {}, {}
        for name in ('ada', 'bruno', 'carla'):
            self.users[name] = User.objects.create_user(name, password='x')
            self.m[name] = Membership.objects.create(
                user=self.users[name], league=self.league, manager=name == 'ada',
            )
        self.ada, self.bruno, self.carla = self.m['ada'], self.m['bruno'], self.m['carla']
        self.team = Team.objects.create(name='Scuderia QA', color='#112233')
        self.drivers = {
            code: Driver.objects.create(code=code, name=f'Nome {surname}', short_name=surname)
            for code, surname in DRIVERS.items()
        }
        self.season = Season.objects.create(year=2026)
        for member in self.m.values():
            SeasonMembership.objects.create(season=self.season, member=member)
        self.now = timezone.now()
        # Le scadenze dei test dipendono solo dall'ordine degli eventi.
        # Disaccoppia quest'ordine dagli aggiustamenti dell'orologio del PC.
        ticks = count()
        self.enterContext(patch(
            'django.utils.timezone.now',
            side_effect=lambda: self.now + timedelta(microseconds=next(ticks)),
        ))

    # --- costruzione -------------------------------------------------------
    def window(self):
        return VotingWindow.objects.create(
            opens_at=self.now - timedelta(days=2), closes_at=self.now + timedelta(days=2),
        )

    def session(self, weekend, kind, window, codes=None):
        session = Session.objects.create(weekend=weekend, kind=kind, window=window)
        for i, code in enumerate(codes or DRIVERS, start=1):
            SessionEntry.objects.create(
                session=session, driver=self.drivers[code], team=self.team, number=i,
            )
        return session

    def gp(self, round_no, name, monaco=False, season=None, race_codes=None):
        weekend = Weekend.objects.create(
            season=season or self.season, round_no=round_no, name=name, circuit=name,
        )
        pole_window = self.window()
        race_window = pole_window if monaco else self.window()
        pole = self.session(weekend, 'pole', pole_window)
        race = self.session(weekend, 'race', race_window, race_codes)
        return weekend, pole, race

    def entry(self, session, code):
        return SessionEntry.objects.get(session=session, driver__code=code)

    def data(self, session, codes):
        return {
            slot: str(self.entry(session, code).pk)
            for slot, code in zip(services.SLOTS[session.kind], codes)
        }

    def vote(self, member, session, *codes):
        SeasonMembership.objects.get_or_create(season=session.weekend.season, member=member)
        services.vote(member, session.window, self.data(session, codes))

    def vote_monaco(self, member, pole, race, pole_code, podium):
        SeasonMembership.objects.get_or_create(season=pole.weekend.season, member=member)
        payload = self.data(pole, [pole_code])
        payload.update(self.data(race, podium))
        services.vote(member, pole.window, payload)

    def close(self, session):
        """La scadenza prevista è trascorsa (orologio del server)."""
        # Adesso esatto: gli invii già fatti restano prima del limite.
        VotingWindow.objects.filter(pk=session.window_id).update(closes_at=timezone.now())
        session.window.refresh_from_db()

    def publish(self, session, *codes):
        session.refresh_from_db()
        services.publish(self.ada, session, self.data(session, codes))

    # --- lettura delle pagine --------------------------------------------
    def page(self, name, url):
        self.client.force_login(self.users[name])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response

    def weekend_page(self, name, weekend):
        return self.page(name, reverse('weekend', args=[weekend.pk]))

    def league_rows(self, html):
        """Righe del tbody della tabella «Pronostici della lega»: [(intestazione, celle)]."""
        section = re.search(r'<section class="card league".*?</section>', html, re.S).group(0)
        tbody = re.search(r'<tbody>(.*?)</tbody>', section, re.S)
        if tbody is None:
            return []
        rows = []
        for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', tbody.group(1), re.S):
            head = text(re.search(r'<th[^>]*>(.*?)</th>', tr, re.S).group(1))
            cells = [text(td) for td in re.findall(r'<td[^>]*>(.*?)</td>', tr, re.S)]
            rows.append((head, cells))
        return rows

    def league_row(self, html, name):
        return dict(self.league_rows(html))[name]

    def standings_rows(self, html):
        table = re.search(
            r'<table aria-label="Classifica della stagione">.*?<tbody>(.*?)</tbody>', html, re.S,
        ).group(1)
        rows = []
        for tr in re.findall(r'<tr([^>]*)>(.*?)</tr>', table, re.S):
            attrs, body = tr
            name = text(re.search(r'<th[^>]*>(.*?)</th>', body, re.S).group(1))
            cells = [text(td) for td in re.findall(r'<td[^>]*>(.*?)</td>', body, re.S)]
            rows.append(dict(
                name=name, personal='personal' in attrs, rank=cells[0],
                pole=int(cells[1]), race=int(cells[2]), bonus=int(cells[3]), total=int(cells[4]),
            ))
        return rows


# =============================================================================
# Segretezza della tabella unica
# =============================================================================
class SecretLeagueTableTests(UIBase):
    def setUp(self):
        super().setUp()
        # Il podio ha anche SGR, usato per la ricerca testuale della fuga.
        self.drivers['SGR'] = Driver.objects.create(
            code='SGR', name='Nome Segretissimo', short_name='Segretissimo',
        )
        self.weekend, self.pole, self.race = self.gp(
            1, 'Monza', race_codes=[*DRIVERS, 'SGR'],
        )

    def assert_same_after(self, viewer, change):
        before = normalize(self.weekend_page(viewer, self.weekend).content.decode())
        change()
        after = normalize(self.weekend_page(viewer, self.weekend).content.decode())
        self.assertEqual(before, after, f'La pagina di {viewer} dipende da un voto ancora segreto')

    def test_before_q1_no_other_pole_or_podium_for_player_and_manager(self):
        self.vote(self.ada, self.pole, 'AAA')
        self.vote(self.bruno, self.pole, 'BBB')
        self.vote(self.bruno, self.race, 'BBB', 'CCC', 'DDD')
        response = self.weekend_page('carla', self.weekend)
        self.assertIsNone(response.context['league'])
        for group in response.context['windows']:
            for item in group['sessions']:
                self.assertEqual(item['revealed'], [])
        for viewer in ('carla', 'ada'):  # ada è il gestore
            self.assert_same_after(viewer, lambda: (
                self.vote(self.bruno, self.pole, 'EEE'),
                self.vote(self.bruno, self.race, 'FFF', 'GGG', 'AAA'),
            ))
        # Controllo positivo: l'autore vede il proprio voto.
        own = self.weekend_page('bruno', self.weekend).content.decode()
        self.assertIn('data-saved="%d"' % self.entry(self.race, 'AAA').pk, own)

    def test_after_q1_poles_visible_podium_secret(self):
        self.vote(self.ada, self.pole, 'AAA')
        self.vote(self.bruno, self.pole, 'BBB')
        self.vote(self.bruno, self.race, 'SGR', 'CCC', 'DDD')
        self.close(self.pole)

        html = self.weekend_page('carla', self.weekend).content.decode()
        # Le pole degli amici sono visibili (prima colonna di ciascuna riga).
        self.assertTrue(self.league_row(html, 'bruno')[0].startswith('BBB'))
        self.assertTrue(self.league_row(html, 'ada')[0].startswith('AAA'))

        # Controllo di sensibilità: la pagina dell'autore cambia davvero.
        with self.assertRaises(AssertionError):
            self.assert_same_after('bruno', lambda: self.vote(self.bruno, self.race, 'EEE', 'CCC', 'DDD'))
        # Il podio di Bruno resta segreto per giocatore e gestore.
        for viewer in ('carla', 'ada'):
            self.assert_same_after(viewer, lambda: self.vote(self.bruno, self.race, 'FFF', 'CCC', 'DDD'))
        self.vote(self.bruno, self.race, 'SGR', 'CCC', 'DDD')

        # Ricerca testuale: SGR non partecipa più (non è nel menù), ma resta il voto di Bruno.
        services.replace_entry(self.ada, self.entry(self.race, 'SGR'), {})
        own = self.weekend_page('bruno', self.weekend).content.decode()
        self.assertIn('Segretissimo', own)  # controllo positivo: l'avviso all'autore
        response = self.weekend_page('carla', self.weekend)
        html = response.content.decode()
        for needle in ('SGR', 'Segretissimo', 'Nome Segretissimo'):
            self.assertNotIn(needle, html)

        # Contesto: nessuna scelta di podio altrui in `league` o `windows`.
        secret = set(SessionEntry.objects.filter(
            pick__revision__prediction__member=self.bruno,
            pick__revision__prediction__session=self.race, pick__revision__current=True,
        ).values_list('pk', flat=True))
        def entries_in(obj):
            return {
                e.pk for e in walk(obj)
                if isinstance(e, SessionEntry) and e.session_id == self.race.pk
            }
        # `league` non contiene nessuna iscrizione del podio aperto.
        self.assertEqual(entries_in(response.context['league']), set())
        # `windows` contiene il menù (iscrizioni attive), ma non il voto di Bruno:
        # SGR, che non è più nel menù, non deve comparire; nessuna scelta svelata.
        sgr = self.entry(self.race, 'SGR').pk
        self.assertIn(sgr, secret)
        self.assertNotIn(sgr, entries_in(response.context['windows']))
        race_group = next(g for g in response.context['windows'] if not g['is_closed'])
        for item in race_group['sessions']:
            self.assertEqual(item['revealed'], [])
            self.assertEqual([f['pick'] for f in item['fields']], [None, None, None])
        race_segment = response.context['league']['segments'][1]
        self.assertFalse(race_segment['revealed'])
        for row in response.context['league']['rows']:
            self.assertTrue(row['segments'][1].get('locked'))

    def test_monaco_nothing_before_q1_everything_after(self):
        monaco, pole, race = self.gp(2, 'Monaco', monaco=True)
        self.vote_monaco(self.bruno, pole, race, 'BBB', ['CCC', 'DDD', 'EEE'])
        self.vote_monaco(self.carla, pole, race, 'AAA', ['BBB', 'CCC', 'DDD'])
        self.weekend = monaco
        response = self.weekend_page('carla', monaco)
        self.assertIsNone(response.context['league'])
        for viewer in ('carla', 'ada'):
            self.assert_same_after(viewer, lambda: self.vote_monaco(
                self.bruno, pole, race, 'FFF', ['GGG', 'AAA', 'BBB'],
            ))
        self.close(pole)  # finestra comune: chiude entrambe
        html = self.weekend_page('carla', monaco).content.decode()
        row = self.league_row(html, 'bruno')
        self.assertEqual([cell.split()[0] for cell in row[:4]], ['FFF', 'GGG', 'AAA', 'BBB'])

    def test_monaco_manual_closure_reveals_both(self):
        monaco, pole, race = self.gp(2, 'Monaco', monaco=True)
        self.vote_monaco(self.bruno, pole, race, 'BBB', ['CCC', 'DDD', 'EEE'])
        self.client.force_login(self.users['ada'])
        response = self.client.post(reverse('close_window', args=[pole.window_id]))
        self.assertEqual(response.status_code, 302)
        html = self.weekend_page('carla', monaco).content.decode()
        row = self.league_row(html, 'bruno')
        self.assertEqual([cell.split()[0] for cell in row[:4]], ['BBB', 'CCC', 'DDD', 'EEE'])

    def test_manual_closure_by_manager_reveals_podium(self):
        self.vote(self.bruno, self.pole, 'BBB')
        self.vote(self.bruno, self.race, 'CCC', 'DDD', 'EEE')
        self.close(self.pole)
        # Un giocatore non gestore non può chiudere.
        self.client.force_login(self.users['bruno'])
        response = self.client.post(reverse('close_window', args=[self.race.window_id]))
        self.assertEqual(response.status_code, 403)
        html = self.weekend_page('carla', self.weekend).content.decode()
        self.assertNotIn('CCC Ciampi', self.league_row(html, 'bruno')[1])
        # Chiusura manuale del gestore.
        self.client.force_login(self.users['ada'])
        response = self.client.post(reverse('close_window', args=[self.race.window_id]))
        self.assertEqual(response.status_code, 302)
        html = self.weekend_page('carla', self.weekend).content.decode()
        row = self.league_row(html, 'bruno')
        self.assertEqual([cell.split()[0] for cell in row[:4]], ['BBB', 'CCC', 'DDD', 'EEE'])

    def test_outsider_and_anonymous_cannot_read_table(self):
        self.vote(self.bruno, self.pole, 'BBB')
        self.close(self.pole)
        url = reverse('weekend', args=[self.weekend.pk])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])
        outsider = get_user_model().objects.create_user('estraneo', password='x')
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 403)


# =============================================================================
# Riga Risultato e colonna Punti (weekend campione)
# =============================================================================
class ChampionWeekend(UIBase):
    """Weekend campione: A pole, arrivo B, C, D (A=AAA ... E=EEE)."""

    def setUp(self):
        super().setUp()
        self.weekend, self.pole, self.race = self.gp(1, 'Monza')
        self.vote(self.ada, self.pole, 'AAA')
        self.vote(self.ada, self.race, 'BBB', 'CCC', 'DDD')
        self.vote(self.bruno, self.pole, 'BBB')
        self.vote(self.bruno, self.race, 'BBB', 'CCC', 'DDD')
        self.vote(self.carla, self.pole, 'AAA')
        self.vote(self.carla, self.race, 'BBB', 'DDD', 'CCC')
        self.close(self.pole)
        self.close(self.race)

    def points(self, html):
        return {name: cells[-1] for name, cells in self.league_rows(html)[1:]}

    def breakdown_totals(self, member, weekend):
        data = report(member, self.season)
        gp = next(gp for gp in data['breakdown'] if gp['weekend'].pk == weekend.pk)
        return {row['name']: row['total'] for row in gp['rows']}


class ResultRowTests(ChampionWeekend):
    def test_result_row_first_dash_until_official_then_rectified(self):
        rows = self.league_rows(self.weekend_page('bruno', self.weekend).content.decode())
        self.assertEqual(rows[0][0], 'Risultato')
        self.assertEqual(rows[0][1][:4], ['—', '—', '—', '—'])

        self.publish(self.pole, 'AAA')
        rows = self.league_rows(self.weekend_page('bruno', self.weekend).content.decode())
        self.assertEqual(rows[0][0], 'Risultato')
        self.assertEqual(rows[0][1][0], 'AAA Zorzi')
        self.assertEqual(rows[0][1][1:4], ['—', '—', '—'])

        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        rows = self.league_rows(self.weekend_page('bruno', self.weekend).content.decode())
        self.assertEqual(rows[0][1][:4], ['AAA Zorzi', 'BBB Bianchi', 'CCC Ciampi', 'DDD Doria'])

        # Rettifica: D squalificato, il podio diventa B, C, E.
        self.publish(self.race, 'BBB', 'CCC', 'EEE')
        rows = self.league_rows(self.weekend_page('bruno', self.weekend).content.decode())
        self.assertEqual(rows[0][0], 'Risultato')
        self.assertEqual(rows[0][1][:4], ['AAA Zorzi', 'BBB Bianchi', 'CCC Ciampi', 'EEE Esposito'])
        # Chi guarda (bruno) subito dopo il Risultato, poi gli altri.
        self.assertEqual([name for name, _ in rows[1:]], ['bruno', 'ada', 'carla'])

    def test_cancelled_session_in_result_row(self):
        self.publish(self.pole, 'AAA')
        services.cancel_session(self.ada, self.race)
        rows = self.league_rows(self.weekend_page('carla', self.weekend).content.decode())
        self.assertEqual(rows[0][0], 'Risultato')
        self.assertEqual(rows[0][1][1], 'Annullata')


class PointsColumnTests(ChampionWeekend):
    def test_points_are_weekend_totals_consistent_with_standings(self):
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        html = self.weekend_page('carla', self.weekend).content.decode()
        expected = {'ada': '25', 'bruno': '15', 'carla': '7'}
        self.assertEqual(self.points(html), expected)
        self.assertEqual(
            {k: str(v) for k, v in self.breakdown_totals(self.carla, self.weekend).items()}, expected,
        )
        # Rettifica di gara: D squalificato.
        self.publish(self.race, 'BBB', 'CCC', 'EEE')
        html = self.weekend_page('carla', self.weekend).content.decode()
        expected = {'ada': '10', 'bruno': '5', 'carla': '7'}
        self.assertEqual(self.points(html), expected)
        self.assertEqual(
            {k: str(v) for k, v in self.breakdown_totals(self.carla, self.weekend).items()}, expected,
        )
        # Rettifica di qualifica indipendente sul podio originale: Ada 15, Bruno 25.
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        self.publish(self.pole, 'BBB')
        html = self.weekend_page('ada', self.weekend).content.decode()
        self.assertEqual(self.points(html), {'ada': '15', 'bruno': '25', 'carla': '2'})


class LateRevisionConsistencyTests(ChampionWeekend):
    """Limite corretto all'indietro dopo gli invii (game_rules, procedura punto 3).

    Gli invii successivi al limite corretto perdono validità; vale l'ultima
    versione inviata prima del limite; senza versioni valide il pronostico è
    assente («Assente», che vale 0 punti ma non è un errore).
    """

    @staticmethod
    def as_points(cell):
        """Punti della colonna Punti: il numero in testa, «Assente» vale 0."""
        head = cell.split()[0] if cell else ''
        if head.isdigit():
            return int(head)
        if cell == 'Assente':
            return 0
        raise AssertionError(f'Cella Punti inattesa: {cell!r}')

    def table_points(self, viewer, weekend):
        html = self.weekend_page(viewer, weekend).content.decode()
        return {name: self.as_points(cells[-1]) for name, cells in self.league_rows(html)[1:]}

    def test_points_column_matches_standings_when_deadline_moved_earlier(self):
        # Tutti gli invii del weekend campione risultano successivi al nuovo limite.
        VotingWindow.objects.filter(pk__in=[self.pole.window_id, self.race.window_id]).update(
            closes_at=self.now - timedelta(minutes=1),
        )
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        html = self.weekend_page('carla', self.weekend).content.decode()
        cells = {name: cells[-1] for name, cells in self.league_rows(html)[1:]}
        self.assertEqual(cells, {'ada': 'Assente', 'bruno': 'Assente', 'carla': 'Assente'})
        expected = {'ada': 0, 'bruno': 0, 'carla': 0}
        self.assertEqual(self.table_points('carla', self.weekend), expected)
        self.assertEqual(self.breakdown_totals(self.carla, self.weekend), expected)
        ranking = {p['name']: p['total'] for p in report(self.carla, self.season)['ranking']}
        self.assertEqual(ranking, expected)

    def test_previous_valid_revision_counts_after_deadline_moved_earlier(self):
        """GP Spa. Limite corretto a T-5 min; versioni a T-10 min (valide) e a T (non valide).

        Ada:   pole AAA e podio BBB, CCC, DDD prima; poi BBB e EEE, FFF, GGG dopo.
               Contano AAA e BBB, CCC, DDD: 5 + 9 + 6 + 5 = 25.
        Bruno: vota solo dopo il limite -> assente in entrambe: 0.
        Carla: pole AAA prima; podio solo dopo -> 5, podio assente.
        Risultati: pole AAA, arrivo BBB, CCC, DDD.
        """
        from .models import Revision

        weekend, pole, race = self.gp(2, 'Spa')
        before = self.now - timedelta(minutes=10)

        def backdate(member, session):
            Revision.objects.filter(
                prediction__member=member, prediction__session=session, current=True,
            ).update(submitted_at=before)

        self.vote(self.ada, pole, 'AAA')
        self.vote(self.ada, race, 'BBB', 'CCC', 'DDD')
        backdate(self.ada, pole)
        backdate(self.ada, race)
        self.vote(self.carla, pole, 'AAA')
        backdate(self.carla, pole)
        # Invii dopo il limite corretto (ora reale del server).
        self.vote(self.ada, pole, 'BBB')
        self.vote(self.ada, race, 'EEE', 'FFF', 'GGG')
        self.vote(self.bruno, pole, 'AAA')
        self.vote(self.bruno, race, 'BBB', 'CCC', 'DDD')
        self.vote(self.carla, race, 'BBB', 'CCC', 'DDD')
        VotingWindow.objects.filter(pk__in=[pole.window_id, race.window_id]).update(
            closes_at=self.now - timedelta(minutes=5),
        )
        self.publish(pole, 'AAA')
        self.publish(race, 'BBB', 'CCC', 'DDD')

        expected = {'ada': 25, 'bruno': 0, 'carla': 5}
        html = self.weekend_page('carla', weekend).content.decode()
        rows = dict(self.league_rows(html)[1:])
        # La tabella mostra le versioni che contano, non le ultime inviate.
        self.assertEqual([c.split()[0] for c in rows['ada'][:4]], ['AAA', 'BBB', 'CCC', 'DDD'])
        self.assertEqual(rows['bruno'][-1], 'Assente')
        self.assertEqual(rows['carla'][0].split()[0], 'AAA')
        self.assertEqual(rows['carla'][1:4], ['—', '—', '—'])
        self.assertEqual(self.table_points('carla', weekend), expected)
        self.assertEqual(self.breakdown_totals(self.carla, weekend), expected)
        data = report(self.ada, self.season)
        self.assertEqual({p['name']: p['total'] for p in data['ranking']}, expected)
        self.assertEqual(data['my_totals']['points'], 25)
        # Pagina personale di Ada: solo i piloti delle versioni valide.
        mine = {p['code']: p['points'] for p in data['my_drivers']}
        self.assertEqual(mine, {'AAA': 7, 'BBB': 5, 'CCC': 6, 'DDD': 7})


# =============================================================================
# Classifica: Pole + Gara + Bonus = Totale, rettifica e sessione annullata
# =============================================================================
class StandingsTests(ChampionWeekend):
    def check_rows(self, viewer, expected):
        html = self.page(viewer, reverse('standings')).content.decode()
        self.assertNotIn('(tu)', html)
        rows = self.standings_rows(html)
        for row in rows:
            self.assertEqual(row['pole'] + row['race'] + row['bonus'], row['total'], row)
            self.assertEqual(row['personal'], row['name'] == viewer, row)
        # Anche il dettaglio per weekend: Pole + Gara + Bonus = Totale dove ci sono numeri.
        response = self.client.get(reverse('standings'))
        for gp in response.context['breakdown']:
            for row in gp['rows']:
                parts = [row[k] for k in ('pole', 'race', 'bonus')]
                numbers = [p for p in parts if isinstance(p, int)]
                if gp['scored']:
                    self.assertEqual(sum(numbers), row['total'], (gp['weekend'].name, row))
        got = {r['name']: (r['rank'], r['pole'], r['race'], r['bonus'], r['total']) for r in rows}
        self.assertEqual(got, expected)
        self.assertEqual([r['name'] for r in rows], list(expected))

    def test_columns_sum_after_rectification_and_cancellation(self):
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        self.check_rows('bruno', {
            'ada': ('1°', 5, 9, 11, 25),
            'bruno': ('2°', 0, 9, 6, 15),
            'carla': ('3°', 5, 2, 0, 7),
        })
        self.publish(self.race, 'BBB', 'CCC', 'EEE')
        self.check_rows('carla', {
            'ada': ('1°', 5, 5, 0, 10),
            'carla': ('2°', 5, 2, 0, 7),
            'bruno': ('3°', 0, 5, 0, 5),
        })
        # Monaco: pole AAA, gara annullata. Carla assente.
        _, pole, race = self.gp(2, 'Monaco', monaco=True)
        self.vote_monaco(self.ada, pole, race, 'AAA', ['BBB', 'CCC', 'DDD'])
        self.vote_monaco(self.bruno, pole, race, 'GGG', ['BBB', 'CCC', 'DDD'])
        self.close(pole)
        self.publish(pole, 'AAA')
        self.publish(race, 'BBB', 'CCC', 'DDD')
        services.cancel_session(self.ada, race)
        self.check_rows('ada', {
            'ada': ('1°', 10, 5, 0, 15),
            'carla': ('2°', 5, 2, 0, 7),
            'bruno': ('3°', 0, 5, 0, 5),
        })

    def test_shared_rank_on_ties(self):
        # Pole A, podio B, D, C: Carla 7. Ada pole A + P1 B = 7, Bruno pole B solo P1 = 2.
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'EEE', 'GGG')
        # Ada 5 + 2, Bruno 0 + 2, Carla 5 + 2.
        self.check_rows('ada', {
            'ada': ('1°', 5, 2, 0, 7),
            'carla': ('1°', 5, 2, 0, 7),
            'bruno': ('3°', 0, 2, 0, 2),
        })


class BreakdownTests(UIBase):
    def test_only_displayed_season_descending_latest_open(self):
        old = Season.objects.create(year=2025)
        old_gp, old_pole, old_race = self.gp(1, 'Vecchio', season=old)
        old.archived = True
        old.save()
        gp1, pole1, race1 = self.gp(1, 'Primo')
        gp2, pole2, race2 = self.gp(2, 'Secondo')
        gp3, pole3, race3 = self.gp(3, 'Terzo')
        gp4, _, _ = self.gp(4, 'Futuro')
        self.vote(self.ada, pole1, 'AAA')
        for session in (pole1, race1, pole2, race2, pole3):
            self.close(session)
        self.publish(pole1, 'AAA')

        def details(html):
            return re.findall(
                r'<details class="card stats-table weekend-points"( open)?>\s*<summary>(.*?)</summary>',
                html, re.S,
            )

        html = self.page('bruno', reverse('standings')).content.decode()
        found = [(bool(is_open), text(summary)) for is_open, summary in details(html)]
        self.assertEqual(found, [
            (True, 'Round 3 Terzo'), (False, 'Round 2 Secondo'), (False, 'Round 1 Primo'),
        ])
        self.assertNotIn('Vecchio', html)
        self.assertNotIn('Futuro', re.search(r'weekend-list.*', html, re.S).group(0))

        html = self.page('bruno', reverse('standings') + '?stagione=2025').content.decode()
        found = [(bool(is_open), text(summary)) for is_open, summary in details(html)]
        self.assertEqual(found, [(True, 'Round 1 Vecchio')])
        self.assertEqual(self.client.get(reverse('standings') + '?stagione=1999').status_code, 404)


# =============================================================================
# Migliori amici
# =============================================================================
class BestFriendsData(UIBase):
    """Due GP. Esiti calcolati a mano.

    GP1: pole AAA; arrivo BBB, CCC, DDD. GP2: pole CCC; arrivo EEE, BBB, FFF.
    Ada:   GP1 pole AAA (5), podio BBB, EEE, FFF (P1 2). GP2 pole DDD, podio GGG, BBB, DDD (P2 3).
           AAA 5 pt / 1 scelta, BBB 5 pt / 2 scelte -> migliore BBB (più scelte). Totale 10.
    Bruno: GP1 pole AAA (5), podio DDD, BBB, EEE (0). GP2 pole CCC (5), podio FFF, GGG, DDD (0).
           AAA Zorzi 5/1, CCC Ciampi 5/1 -> migliore Ciampi (cognome, non sigla). Totale 10.
    Carla: GP1 pole BBB (0), podio BBB, CCC, DDD (15). GP2 assente.
           BBB 2+2=4 (2 scelte), CCC 3+2=5, DDD 4+2=6 -> migliore DDD 6. Totale 15.
    """

    def setUp(self):
        super().setUp()
        _, p1, r1 = self.gp(1, 'Primo')
        _, p2, r2 = self.gp(2, 'Secondo')
        self.vote(self.ada, p1, 'AAA')
        self.vote(self.ada, r1, 'BBB', 'EEE', 'FFF')
        self.vote(self.ada, p2, 'DDD')
        self.vote(self.ada, r2, 'GGG', 'BBB', 'DDD')
        self.vote(self.bruno, p1, 'AAA')
        self.vote(self.bruno, r1, 'DDD', 'BBB', 'EEE')
        self.vote(self.bruno, p2, 'CCC')
        self.vote(self.bruno, r2, 'FFF', 'GGG', 'DDD')
        self.vote(self.carla, p1, 'BBB')
        self.vote(self.carla, r1, 'BBB', 'CCC', 'DDD')
        for session in (p1, r1, p2, r2):
            self.close(session)
        self.publish(p1, 'AAA')
        self.publish(r1, 'BBB', 'CCC', 'DDD')
        self.publish(p2, 'CCC')
        self.publish(r2, 'EEE', 'BBB', 'FFF')



class BestFriendsTests(BestFriendsData):
    def test_one_row_per_player_with_tiebreaks(self):
        response = self.page('bruno', reverse('dashboard'))
        friends = [
            (p['rank'], p['name'], p['code'], p['votes'], p['points'])
            for p in response.context['best_friends']
        ]
        self.assertEqual(friends, [
            (1, 'carla', 'DDD', 1, 6),
            (2, 'ada', 'BBB', 2, 5),
            (2, 'bruno', 'CCC', 1, 5),
        ])
        html = response.content.decode()
        table = re.search(r'<h2>Migliori amici</h2>.*?<tbody>(.*?)</tbody>', html, re.S).group(1)
        rows = [text(tr) for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', table, re.S)]
        self.assertEqual(rows, [
            '1° carla Doria DDD 1 6', '2° ada Bianchi BBB 2 5', '2° bruno Ciampi CCC 1 5',
        ])

    def test_pair_points_sum_to_standings_total(self):
        data = report(self.ada, self.season)
        totals = {p['name']: p['total'] for p in data['ranking']}
        self.assertEqual(totals, {'ada': 10, 'bruno': 10, 'carla': 15})
        for name, total in totals.items():
            self.assertEqual(sum(p['points'] for p in data['pairs'] if p['name'] == name), total)


# =============================================================================
# I miei piloti
# =============================================================================
class MyDriversTests(ChampionWeekend):
    """Ada dopo la squalifica di D e Monaco con gara annullata.

    GP1 (pole AAA, arrivo BBB, CCC, EEE): AAA 5, BBB 2 (P1), CCC 3 (P2), DDD 0. Totale 10.
    Monaco (pole AAA, gara annullata): AAA +5; il podio annullato non conta.
    GP3 Spa: pole chiusa senza risultato (FFF), podio aperto (EEE): esclusi.
    Attese per Ada: AAA 2 scelte 10 pt, BBB 1/2, CCC 1/3, DDD 1/0. Totale 15 = classifica.
    Bruno sceglie GGG solo lui: non deve comparire nella pagina di Ada.
    """

    def setUp(self):
        super().setUp()
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')

    def build_rest(self):
        self.publish(self.race, 'BBB', 'CCC', 'EEE')
        _, pole, race = self.gp(2, 'Monaco', monaco=True)
        self.vote_monaco(self.ada, pole, race, 'AAA', ['BBB', 'CCC', 'DDD'])
        self.vote_monaco(self.bruno, pole, race, 'GGG', ['BBB', 'CCC', 'DDD'])
        self.close(pole)
        self.publish(pole, 'AAA')
        self.publish(race, 'BBB', 'CCC', 'DDD')
        services.cancel_session(self.ada, race)
        _, spa_pole, spa_race = self.gp(3, 'Spa')
        self.vote(self.ada, spa_pole, 'FFF')
        self.vote(self.ada, spa_race, 'EEE', 'FFF', 'GGG')
        self.close(spa_pole)

    def my_rows(self, html):
        table = re.search(r'<tbody>(.*?)</tbody>.*?<tfoot>(.*?)</tfoot>', html, re.S)
        rows = [text(tr) for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', table.group(1), re.S)]
        return rows, text(table.group(2))

    def test_bonus_split_before_rectification(self):
        response = self.page('ada', reverse('my_drivers'))
        rows, total = self.my_rows(response.content.decode())
        # A: pole 5 + bonus combinato 2; B: 2+3; C: 3+3; D: 4+3. Totale 25.
        self.assertEqual(sorted(rows), sorted([
            'Zorzi AAA 1 5 2 7', 'Doria DDD 1 4 3 7', 'Ciampi CCC 1 3 3 6', 'Bianchi BBB 1 2 3 5',
        ]))
        self.assertEqual(total, 'Totale 4 14 11 25')

    def test_only_owner_official_sessions_and_sum_matches_standings(self):
        self.build_rest()
        response = self.page('ada', reverse('my_drivers'))
        html = response.content.decode()
        rows, total = self.my_rows(html)
        self.assertEqual(rows, [
            'Zorzi AAA 2 10 0 10', 'Ciampi CCC 1 3 0 3', 'Bianchi BBB 1 2 0 2', 'Doria DDD 1 0 0 0',
        ])
        self.assertEqual(total, 'Totale 5 15 0 15')
        # La prima tabella contiene solo voti propri con esito.
        main = html.split('<main', 1)[1]
        own_table = main.split('id="punti-persi"', 1)[0]
        for needle in ('FFF', 'Ferri', 'GGG', 'Gialli', 'bruno', 'carla', 'EEE', 'Esposito'):
            self.assertIsNone(re.search(rf'\b{needle}\b', own_table), needle)
        # La seconda include la griglia pubblica e solo i punti base del titolare.
        lost_rows, lost_total = self.my_rows(main.split('id="punti-persi"', 1)[1])
        self.assertIn('Esposito EEE 4 0 4', lost_rows)
        self.assertEqual(lost_rows, ['Esposito EEE 4 0 4'])
        self.assertEqual(lost_total, 'Totale stagione 19 15 4')
        self.assertNotRegex(main, r'\b(bruno|carla)\b')
        standings = report(self.ada, self.season)['ranking']
        self.assertEqual(next(p['total'] for p in standings if p['me']), 15)

        # Nessun parametro o header permette di vedere un altro giocatore.
        baseline = normalize(html)
        for query in (
            f'?member={self.bruno.pk}', f'?user={self.users["bruno"].pk}', '?utente=bruno',
            f'?giocatore={self.bruno.pk}', f'?pk={self.bruno.pk}', f'?iscrizione={self.bruno.pk}',
        ):
            got = self.client.get(reverse('my_drivers') + query)
            self.assertEqual(normalize(got.content.decode()), baseline, query)
        got = self.client.get(
            reverse('my_drivers'), HTTP_X_USER='bruno', HTTP_X_MEMBER=str(self.bruno.pk),
            HTTP_REMOTE_USER='bruno',
        )
        self.assertEqual(normalize(got.content.decode()), baseline)
        # Pagina di Bruno: i suoi risultati, Ada non compare.
        bruno_html = self.page('bruno', reverse('my_drivers')).content.decode()
        bruno_main = bruno_html.split('<main', 1)[1]
        self.assertIn('Gialli', bruno_main)
        self.assertIsNone(re.search(r'\bada\b', bruno_main))
        bruno_total = next(p['total'] for p in report(self.bruno, self.season)['ranking'] if p['me'])
        self.assertIn(f'<strong>{bruno_total}</strong>', bruno_html.split('<tfoot>')[1])
        self.assertEqual(self.my_rows(bruno_main.split('id="punti-persi"', 1)[1])[1],
                         'Totale stagione 19 5 14')

    def test_archived_season_param_shows_only_own_data(self):
        self.build_rest()
        old = Season.objects.create(year=2025)
        _, op, orace = self.gp(1, 'Vecchio', season=old)
        self.vote(self.bruno, op, 'GGG')
        self.vote(self.ada, op, 'AAA')
        self.close(op)
        self.close(orace)
        self.publish(op, 'GGG')
        old.archived = True
        old.save()
        html = self.page('ada', reverse('my_drivers') + '?stagione=2025').content.decode()
        rows, total = self.my_rows(html)
        self.assertEqual(rows, ['Zorzi AAA 1 0 0 0'])
        self.assertEqual(total, 'Totale 1 0 0 0')
        own_table, lost_table = html.split('<main', 1)[1].split('id="punti-persi"', 1)
        self.assertNotIn('Gialli', own_table)
        lost_rows, lost_total = self.my_rows(lost_table)
        self.assertIn('Gialli GGG 5 0 5', lost_rows)
        self.assertEqual(lost_total, 'Totale stagione 5 0 5')
        self.assertEqual(self.client.get(reverse('my_drivers') + '?stagione=1999').status_code, 404)

    def test_access_control(self):
        url = reverse('my_drivers')
        self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])

        User = get_user_model()
        outsider = User.objects.create_user('estraneo', password='x')
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(url).status_code, 403)

        # Iscrizione disattivata.
        Membership.objects.filter(pk=self.carla.pk).update(active=False)
        self.client.force_login(self.users['carla'])
        self.assertEqual(self.client.get(url).status_code, 403)

        # Account disattivato: la sessione non autentica più e nessun dato è mostrato.
        self.client.force_login(self.users['bruno'])
        User.objects.filter(pk=self.users['bruno'].pk).update(is_active=False)
        response = self.client.get(url)
        self.assertIn(response.status_code, (302, 403))
        self.assertNotIn(b'Zorzi', response.content)

        # Solo GET e HEAD.
        self.client.force_login(self.users['ada'])
        self.assertEqual(self.client.post(url, {'member': self.carla.pk}).status_code, 405)



# =============================================================================
# Richieste del proprietario: riga personale, ordinamenti, medaglie, medie
# =============================================================================
class OwnRowFirstTests(UIBase):
    """Ognuno vede la propria riga subito dopo il Risultato, unica con classe personal."""

    def test_each_viewer_sees_own_row_first_and_no_open_session_data(self):
        weekend, pole, race = self.gp(1, 'Monza')
        for member, code in ((self.ada, 'AAA'), (self.bruno, 'BBB'), (self.carla, 'CCC')):
            self.vote(member, pole, code)
            self.vote(member, race, 'DDD', 'EEE', 'FFF')
        self.close(pole)
        for viewer, others in (
            ('ada', ['bruno', 'carla']), ('bruno', ['ada', 'carla']), ('carla', ['ada', 'bruno']),
        ):
            response = self.weekend_page(viewer, weekend)
            html = response.content.decode()
            rows = self.league_rows(html)
            self.assertEqual([name for name, _ in rows], ['Risultato', viewer, *others])
            tbody = re.search(r'<section class="card league".*?<tbody>(.*?)</tbody>', html, re.S).group(1)
            personal = re.findall(r'<tr class="[^"]*personal[^"]*">\s*<th[^>]*>(.*?)</th>', tbody, re.S)
            self.assertEqual([text(name) for name in personal], [viewer])
            self.assertEqual(len(re.findall(r'personal', tbody)), 1)
            # Nessun dato del podio aperto, nemmeno il proprio, nella tabella.
            league = response.context['league']
            self.assertFalse(league['segments'][1]['revealed'])
            for row in league['rows']:
                self.assertTrue(row['segments'][1].get('locked'))
            for name, cells in rows[1:]:
                self.assertNotIn('DDD', ' '.join(cells))
                self.assertNotIn('Esposito', ' '.join(cells))

    def test_viewer_without_vote_gets_no_extra_row(self):
        weekend, pole, _ = self.gp(1, 'Monza')
        self.vote(self.bruno, pole, 'BBB')
        self.close(pole)
        html = self.weekend_page('carla', weekend).content.decode()
        rows = self.league_rows(html)
        names = [name for name, _ in rows]
        self.assertEqual(names[0], 'Risultato')
        self.assertEqual(names.count('carla'), 1)  # carla (assente) compare una sola volta
        self.assertEqual(names[1], 'carla')


class WeekendOrderAndMedalTests(ChampionWeekend):
    def breakdown_names(self, html, weekend):
        table = re.search(
            r'<table aria-label="Punti a %s">.*?<tbody>(.*?)</tbody>' % weekend.name, html, re.S,
        ).group(1)
        return [text(name) for name in re.findall(r'<th scope="row">(.*?)</th>', table, re.S)]

    def medals(self, html):
        table = re.search(
            r'<table aria-label="Classifica della stagione">.*?<tbody>(.*?)</tbody>', html, re.S,
        ).group(1)
        out = {}
        for attrs, body in re.findall(r'<tr([^>]*)>(.*?)</tr>', table, re.S):
            name = text(re.search(r'<th[^>]*>(.*?)</th>', body, re.S).group(1))
            found = re.findall(r'medal-(gold|silver|bronze)', attrs)
            out[name] = found[0] if found else ''
        return out

    def test_weekend_rows_by_points_then_name(self):
        # Prima del risultato: tutti a 0, ordine per nome.
        html = self.page('carla', reverse('standings')).content.decode()
        self.assertEqual(self.breakdown_names(html, self.weekend), ['ada', 'bruno', 'carla'])
        self.assertEqual(self.medals(html), {'ada': '', 'bruno': '', 'carla': ''})
        # 25 / 15 / 7.
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        html = self.page('carla', reverse('standings')).content.decode()
        self.assertEqual(self.breakdown_names(html, self.weekend), ['ada', 'bruno', 'carla'])
        self.assertEqual(self.medals(html), {'ada': 'gold', 'bruno': 'silver', 'carla': 'bronze'})
        # Rettifica di qualifica: Bruno 25, Ada 15, Carla 2.
        self.publish(self.pole, 'BBB')
        html = self.page('carla', reverse('standings')).content.decode()
        self.assertEqual(self.breakdown_names(html, self.weekend), ['bruno', 'ada', 'carla'])
        self.assertEqual(self.medals(html), {'bruno': 'gold', 'ada': 'silver', 'carla': 'bronze'})

    def test_ties_share_medal_and_zero_has_none(self):
        # Pole A; arrivo B, E, G: Ada 5+2, Bruno 0+2, Carla 5+2 -> 7, 2, 7 (1, 3, 1).
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'EEE', 'GGG')
        html = self.page('bruno', reverse('standings')).content.decode()
        self.assertEqual(self.breakdown_names(html, self.weekend), ['ada', 'carla', 'bruno'])
        self.assertEqual(self.medals(html), {'ada': 'gold', 'carla': 'gold', 'bruno': 'bronze'})
        # Arrivo E, F, G: Ada 5, Carla 5, Bruno 0 -> 3° ma senza medaglia.
        self.publish(self.race, 'EEE', 'FFF', 'GGG')
        html = self.page('bruno', reverse('standings')).content.decode()
        self.assertEqual(self.medals(html), {'ada': 'gold', 'carla': 'gold', 'bruno': ''})
        self.assertEqual([r['rank'] for r in self.standings_rows(html)], ['1°', '1°', '3°'])

    def test_fourth_player_has_no_medal(self):
        dario = self.users['dario'] = get_user_model().objects.create_user('dario', password='x')
        member = Membership.objects.create(user=dario, league=self.league)
        _, pole, race = self.gp(2, 'Spa')
        self.vote(member, pole, 'AAA')
        self.close(pole)
        self.publish(pole, 'AAA')  # dario 5 in Spa
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')  # 25 / 15 / 7
        html = self.page('dario', reverse('standings')).content.decode()
        self.assertEqual(
            self.medals(html), {'ada': 'gold', 'bruno': 'silver', 'carla': 'bronze', 'dario': ''},
        )

    def test_sort_attributes(self):
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        html = self.page('ada', reverse('standings')).content.decode()
        self.assertIn('data-sortable', html)
        table = re.search(r'<table aria-label="Classifica della stagione">(.*?)</table>', html, re.S).group(1)
        heads = re.findall(r'<th ([^>]*)>(.*?)</th>', re.search(r'<thead>(.*?)</thead>', table, re.S).group(1))
        self.assertEqual([text(label) for _, label in heads],
                         ['Pos.', 'Giocatore', 'Pole', 'Gara', 'Bonus', 'Totale'])
        types = [re.search(r'data-sort-type="(\w+)"', attrs).group(1) for attrs, _ in heads]
        self.assertEqual(types, ['number', 'text', 'number', 'number', 'number', 'number'])
        self.assertEqual(sum('aria-sort=' in attrs for attrs, _ in heads), 1)
        self.assertIn('aria-sort="ascending"', heads[0][0])
        body = re.search(r'<tbody>(.*?)</tbody>', table, re.S).group(1)
        for row in re.findall(r'<tr[^>]*>(.*?)</tr>', body, re.S):
            values = re.findall(r'data-sort="([^"]*)"', row)
            self.assertEqual(len(values), 6)
            cells = [text(c) for c in re.findall(r'<t[hd][^>]*>(.*?)</t[hd]>', row, re.S)]
            self.assertEqual(values[0] + '°', cells[0])
            self.assertEqual(values[1:], cells[1:])
            self.assertEqual(int(values[2]) + int(values[3]) + int(values[4]), int(values[5]))
        # Ordine iniziale del server: per posizione.
        self.assertEqual([r['name'] for r in self.standings_rows(html)], ['ada', 'bruno', 'carla'])


class PerChoiceTests(BestFriendsData):
    """Stessi dati di BestFriendsTests. Media = punti / scelte, calcolata a mano.

    Coppie: Ada AAA 5/1, BBB 5/2, DDD 0/2, EEE 0/1, FFF 0/1, GGG 0/1.
            Bruno AAA 5/1, CCC 5/1, DDD 0/2, BBB 0/1, EEE 0/1, FFF 0/1, GGG 0/1.
            Carla BBB 4/2, CCC 5/1, DDD 6/1.
    Migliore per media: Ada AAA 5.0 (1); Bruno CCC 5.0 (1, Ciampi prima di Zorzi);
    Carla DDD 6.0. Righe: carla, ada, bruno (ada e bruno pari media e scelte -> nome).
    Piloti: AAA 10/2, BBB 9/5, CCC 10/2, DDD 6/5, EEE 0/2, FFF 0/2, GGG 0/2.
    Ordine: CCC, AAA (5.0, 2 scelte, Ciampi < Zorzi), BBB 1.8, DDD 1.2, poi
    EEE, FFF, GGG a 0 per cognome (Esposito, Ferri, Gialli).
    """

    def test_best_friend_by_average(self):
        response = self.page('ada', reverse('dashboard'))
        got = [(p['name'], p['code'], p['votes'], p['points'], p['avg'])
               for p in response.context['best_friends_avg']]
        self.assertEqual(got, [
            ('carla', 'DDD', 1, 6, 6.0), ('ada', 'AAA', 1, 5, 5.0), ('bruno', 'CCC', 1, 5, 5.0),
        ])
        html = response.content.decode()
        block = re.search(r'<div class="mode-avg">\s*<table>.*?<tbody>(.*?)</tbody>',
                          html, re.S).group(1)
        rows = [text(tr) for tr in re.findall(r'<tr[^>]*>(.*?)</tr>', block, re.S)]
        self.assertEqual([r.split()[1:3] for r in rows], [['carla', 'Doria'], ['ada', 'Zorzi'], ['bruno', 'Ciampi']])

    def test_drivers_by_average(self):
        data = report(self.ada, self.season)
        got = [(d['code'], d['votes'], d['points']) for d in data['productive_avg']]
        self.assertEqual(got, [
            ('CCC', 2, 10), ('AAA', 2, 10), ('BBB', 5, 9), ('DDD', 5, 6),
            ('EEE', 2, 0), ('FFF', 2, 0), ('GGG', 2, 0),
        ])
        for d in data['productive_avg']:
            self.assertEqual(d['avg'], d['points'] / d['votes'])

    def test_no_division_by_zero_for_players_without_choices(self):
        # dario iscritto senza scelte; erik con il solo voto in una sessione annullata.
        User = get_user_model()
        for name in ('dario', 'erik'):
            self.users[name] = User.objects.create_user(name, password='x')
        dario = Membership.objects.create(user=self.users['dario'], league=self.league)
        SeasonMembership.objects.create(season=self.season, member=dario)
        erik = Membership.objects.create(user=self.users['erik'], league=self.league)
        _, pole, _ = self.gp(3, 'Terzo')
        self.vote(erik, pole, 'AAA')
        self.close(pole)
        services.cancel_session(self.ada, pole)
        for name in ('dario', 'erik'):
            response = self.page(name, reverse('dashboard'))
            listed = {p['name'] for p in response.context['best_friends_avg']}
            self.assertEqual(listed, {'ada', 'bruno', 'carla'})
            self.page(name, reverse('my_drivers'))
            self.page(name, reverse('standings'))
        self.assertIsNotNone(dario)

    def test_rounded_equal_averages_keep_exact_order(self):
        """Medie diverse ma uguali a una cifra (10/3 = 3,33 e 13/4 = 3,25 -> «3,3»).

        La specifica ordina per media: vale il valore esatto, quindi 10/3 precede
        13/4 anche se a schermo leggono uguali. Questioni di presentazione per il Lead.
        """
        pairs = [
            dict(pk=1, name='x', avg=13 / 4, votes=4, surname='Alfa', code='AAA'),
            dict(pk=1, name='x', avg=10 / 3, votes=3, surname='Beta', code='BBB'),
        ]
        from .analytics import _per_choice_order
        self.assertEqual([p['code'] for p in sorted(pairs, key=_per_choice_order)], ['BBB', 'AAA'])
        # Pari media esatta da frazioni diverse (6/3 e 4/2): spareggio sulle scelte.
        pairs = [
            dict(avg=4 / 2, votes=2, surname='Alfa', code='AAA'),
            dict(avg=6 / 3, votes=3, surname='Zeta', code='ZZZ'),
        ]
        self.assertEqual([p['code'] for p in sorted(pairs, key=_per_choice_order)], ['ZZZ', 'AAA'])


class EmptyDashboardTests(UIBase):
    def test_empty_league_dashboard(self):
        self.gp(1, 'Vuoto')
        response = self.page('ada', reverse('dashboard'))
        self.assertEqual(response.context['productive_avg'], [])
        self.assertEqual(response.context['best_friends_avg'], [])
        self.assertEqual(response.context['best_friends'], [])


class VersusTests(ChampionWeekend):
    """Confronto di precisione (?versus=<pk>) sulla dashboard. Esiti calcolati a mano.

    GP1 Monza: pole AAA; arrivo BBB, CCC, DDD (poi rettifica: BBB, CCC, EEE).
    GP2 Monaco: pole AAA; gara annullata. Ada vota AAA, Bruno GGG, Carla assente.
    GP3 Spa: pole chiusa senza risultato, podio aperto: non contano.

    Precisione (centri/giocate, giocate/occasioni) prima della rettifica:
      Ada   pole 2/2 (2/2), P1 1/1, P2 1/1, P3 1/1.
      Bruno pole 0/2 (2/2), P1 1/1, P2 1/1, P3 1/1; dopo la rettifica P3 0/1.
      Carla pole 1/1 (1/2), P1 1/1, P2 0/1, P3 0/1.
    """

    def setUp(self):
        super().setUp()
        self.publish(self.pole, 'AAA')
        self.publish(self.race, 'BBB', 'CCC', 'DDD')
        _, pole, race = self.gp(2, 'Monaco', monaco=True)
        self.vote_monaco(self.ada, pole, race, 'AAA', ['BBB', 'CCC', 'DDD'])
        self.vote_monaco(self.bruno, pole, race, 'GGG', ['BBB', 'CCC', 'DDD'])
        self.close(pole)
        self.publish(pole, 'AAA')
        services.cancel_session(self.ada, race)
        _, self.spa_pole, self.spa_race = self.gp(3, 'Spa')
        self.vote(self.bruno, self.spa_pole, 'FFF')
        self.vote(self.bruno, self.spa_race, 'EEE', 'FFF', 'GGG')
        self.close(self.spa_pole)

    def dashboard(self, viewer, query=''):
        return self.page(viewer, reverse('dashboard') + query)

    def versus_rows(self, html, cls):
        """Testi delle righe vs-me / vs-other, nell'ordine pole, P1, P2, P3."""
        return [text(dd) for dd in re.findall(
            r'<div class="%s"[^>]*><dt>.*?</dt><dd>(.*?)</dd></div>' % cls, html, re.S,
        )]

    def self_rows(self, html):
        out = []
        for block in re.findall(r'<div class="stat-metric">(.*?)</small>', html.split('id="precisione"')[1], re.S):
            out.append(text(block))
        return out

    @staticmethod
    def numbers(accuracy):
        return [(a['hits'], a['played'], a['chances']) for a in accuracy]

    def test_versus_matches_rival_self_view_and_follows_rectification(self):
        url = f'?versus={self.bruno.pk}'
        html = self.dashboard('ada', url).content.decode()
        self.assertEqual(self.versus_rows(html, 'vs-other'), [
            '0/2 · 0% · 2/2 giocate', '1/1 · 100% · 1/1 giocate',
            '1/1 · 100% · 1/1 giocate', '1/1 · 100% · 1/1 giocate',
        ])
        self.assertEqual(self.versus_rows(html, 'vs-me'), [
            '2/2 · 100% · 2/2 giocate', '1/1 · 100% · 1/1 giocate',
            '1/1 · 100% · 1/1 giocate', '1/1 · 100% · 1/1 giocate',
        ])
        # Coincide con ciò che Bruno vede di sé.
        own = self.self_rows(self.dashboard('bruno').content.decode())
        self.assertEqual(own, [
            'Pole Q3 0/2 · 0% 2/2 occasioni giocate',
            'P1 1/1 · 100% 1/1 occasioni giocate',
            'P2 1/1 · 100% 1/1 occasioni giocate',
            'P3 1/1 · 100% 1/1 occasioni giocate',
        ])
        versus = report(self.ada, self.season, versus=str(self.bruno.pk))['versus']
        self.assertEqual(self.numbers(versus['accuracy']),
                         self.numbers(report(self.bruno, self.season)['accuracy']))
        # Carla, con un'assenza: occasioni 2, giocate 1.
        versus = report(self.ada, self.season, versus=str(self.carla.pk))['versus']
        self.assertEqual(self.numbers(versus['accuracy']), [(1, 1, 2), (1, 1, 1), (0, 1, 1), (0, 1, 1)])
        self.assertEqual(self.numbers(versus['accuracy']),
                         self.numbers(report(self.carla, self.season)['accuracy']))
        # Rettifica dopo la scelta del versus: stesso URL, P3 di Bruno diventa 0/1.
        self.publish(self.race, 'BBB', 'CCC', 'EEE')
        html = self.dashboard('ada', url).content.decode()
        self.assertEqual(self.versus_rows(html, 'vs-other')[3], '0/1 · 0% · 1/1 giocate')
        self.assertEqual(self.numbers(report(self.ada, self.season, versus=str(self.bruno.pk))['versus']['accuracy']),
                         self.numbers(report(self.bruno, self.season)['accuracy']))

    def test_open_session_votes_change_nothing(self):
        url = f'?versus={self.bruno.pk}'
        before = normalize(self.dashboard('ada', url).content.decode())
        self.vote(self.bruno, self.spa_race, 'AAA', 'BBB', 'CCC')
        after = normalize(self.dashboard('ada', url).content.decode())
        self.assertEqual(before, after)
        # Chi ha votato solo in sessioni aperte non è selezionabile.
        User = get_user_model()
        self.users['nuovoqz'] = User.objects.create_user('nuovoqz', password='x')
        nuovo = Membership.objects.create(user=self.users['nuovoqz'], league=self.league)
        self.vote(nuovo, self.spa_race, 'AAA', 'BBB', 'CCC')
        baseline = normalize(self.dashboard('ada').content.decode())
        got = normalize(self.dashboard('ada', f'?versus={nuovo.pk}').content.decode())
        self.assertEqual(got, baseline)
        self.assertNotIn('nuovoqz', got.split('<main', 1)[1])

    def test_invalid_versus_ignored_page_identical(self):
        User = get_user_model()

        def member(name, league=None, voted=True, **flags):
            self.users[name] = User.objects.create_user(name, password='x')
            m = Membership.objects.create(user=self.users[name], league=league or self.league)
            if voted:
                # Voto in una sessione poi chiusa (pole di un GP nuovo).
                _, pole, _ = self.gp(10 + len(self.users), f'GP {name}')
                self.vote(m, pole, 'AAA')
                self.close(pole)
            if 'active' in flags:
                Membership.objects.filter(pk=m.pk).update(active=flags['active'])
            if 'user_active' in flags:
                User.objects.filter(pk=m.user_id).update(is_active=flags['user_active'])
            return m

        other_league = League.objects.create(name='Altra lega')
        ivo = member('ivoqz', active=False)          # iscrizione disattivata
        zoe = member('zoeqz', user_active=False)     # account disattivato
        olga = member('olgaqz', league=other_league)  # altra lega
        dario = member('darioqz', voted=False)        # iscritto senza voti
        baseline = normalize(self.dashboard('ada').content.decode())
        values = [
            str(self.ada.pk), str(ivo.pk), str(zoe.pk), str(olga.pk), str(dario.pk), '0', '-1',
            'abc', '', ' %d' % self.bruno.pk, '%d.0' % self.bruno.pk, '1e3', '9' * 30,
            '\uff11', '\u0663', '%d%%00' % self.bruno.pk,
        ]
        for value in values:
            response = self.client.get(reverse('dashboard'), {'versus': value})
            self.assertEqual(response.status_code, 200, repr(value))
            self.assertIsNone(response.context['versus'], repr(value))
            self.assertEqual(normalize(response.content.decode()), baseline, repr(value))
        main = baseline.split('<main', 1)[1]
        for name in ('ivoqz', 'zoeqz', 'olgaqz', 'darioqz'):
            self.assertNotIn(name, main)
        options = [r['name'] for r in report(self.ada, self.season)['versus_options']]
        self.assertEqual(options, ['bruno', 'carla'])

    def test_rival_whose_only_session_is_cancelled(self):
        """Ugo vota solo la pole di Spa, poi annullata: resta tra chi ha un pronostico chiuso.

        Occasioni: le sessioni ufficiali non annullate (pole di Monza e Monaco, podio di
        Monza) senza voti: pole 0/2, P1-P3 0/1, «Nessun dato». Uguale a ciò che vede di sé.
        """
        self.users['ugoqz'] = get_user_model().objects.create_user('ugoqz', password='x')
        ugo = Membership.objects.create(user=self.users['ugoqz'], league=self.league)
        _, pole, _ = self.gp(4, 'Ugo GP')
        self.vote(ugo, pole, 'AAA')
        self.close(pole)
        services.cancel_session(self.ada, pole)
        versus = report(self.ada, self.season, versus=str(ugo.pk))['versus']
        self.assertIsNotNone(versus)
        self.assertEqual(self.numbers(versus['accuracy']), [(0, 0, 2), (0, 0, 1), (0, 0, 1), (0, 0, 1)])
        self.assertEqual(self.numbers(versus['accuracy']),
                         self.numbers(report(ugo, self.season)['accuracy']))
        html = self.dashboard('ada', f'?versus={ugo.pk}').content.decode()
        self.assertEqual(self.versus_rows(html, 'vs-other'), [
            'Nessun dato · 0/2 giocate', 'Nessun dato · 0/1 giocate',
            'Nessun dato · 0/1 giocate', 'Nessun dato · 0/1 giocate',
        ])

    def test_archived_season_versus(self):
        old = Season.objects.create(year=2025)
        _, op, _ = self.gp(1, 'Vecchio', season=old)
        self.vote(self.bruno, op, 'AAA')
        self.close(op)
        self.publish(op, 'AAA')
        old.archived = True
        old.save()
        response = self.dashboard('ada', f'?stagione=2025&versus={self.bruno.pk}')
        self.assertEqual(self.numbers(response.context['versus']['accuracy']),
                         [(1, 1, 1), (0, 0, 0), (0, 0, 0), (0, 0, 0)])
        self.assertEqual(self.versus_rows(response.content.decode(), 'vs-other')[0],
                         '1/1 · 100% · 1/1 giocate')
        # Carla non ha giocato nel 2025: ignorata, pagina uguale a quella senza versus.
        baseline = normalize(self.dashboard('ada', '?stagione=2025').content.decode())
        got = normalize(self.dashboard('ada', f'?stagione=2025&versus={self.carla.pk}').content.decode())
        self.assertEqual(got, baseline)
        self.assertNotIn('carla', got.split('<main', 1)[1])


class ManagerNonVoterVersusTests(UIBase):
    def test_manager_without_votes_sees_only_rival(self):
        _, pole, race = self.gp(1, 'Monza')
        self.vote(self.bruno, pole, 'AAA')
        self.vote(self.bruno, race, 'BBB', 'CCC', 'DDD')
        self.vote(self.carla, pole, 'BBB')
        self.close(pole)
        self.close(race)
        self.publish(pole, 'AAA')
        self.publish(race, 'BBB', 'EEE', 'DDD')
        response = self.page('ada', reverse('dashboard') + f'?versus={self.bruno.pk}')
        html = response.content.decode()
        self.assertNotIn('class="vs-me"', html)
        self.assertNotIn('vs-key-item vs-me', html)
        self.assertIn('Nessun pronostico in questa stagione', html)
        rows = [text(dd) for dd in re.findall(
            r'<div class="vs-other"[^>]*><dt>bruno</dt><dd>(.*?)</dd>', html, re.S)]
        self.assertEqual(rows, [
            '1/1 · 100% · 1/1 giocate', '1/1 · 100% · 1/1 giocate',
            '0/1 · 0% · 1/1 giocate', '1/1 · 100% · 1/1 giocate',
        ])
        self.assertEqual([r['name'] for r in response.context['versus_options']], ['bruno', 'carla'])


class ColorRuleTests(UIBase):
    """Colore = COLORS[indice per pk tra tutti gli iscritti della lega]; nei grafici solo i votanti.

    Iscritti in ordine: ada (0), bruno (1), carla (2), poi aaron (3).
    """

    def colors(self, member, query=None, season=None):
        data = report(member, season or self.season, versus=query)
        return {p['name']: p['color'] for p in data['profiles']}

    def round_with(self, round_no, *members):
        _, pole, _ = self.gp(round_no, f'R{round_no}')
        for m in members:
            self.vote(m, pole, 'AAA')
        self.close(pole)
        self.publish(pole, 'AAA')

    def test_colors_stable_across_first_vote_deactivation_new_member_and_viewers(self):
        self.round_with(1, self.bruno, self.carla)
        expected = {'bruno': COLORS[1], 'carla': COLORS[2]}
        for viewer in (self.ada, self.bruno, self.carla):
            self.assertEqual(self.colors(viewer), expected)
        # Ada vota per la prima volta: prende il suo colore, gli altri non cambiano.
        self.round_with(2, self.ada)
        expected = {'ada': COLORS[0], 'bruno': COLORS[1], 'carla': COLORS[2]}
        for viewer in (self.ada, self.bruno, self.carla):
            self.assertEqual(self.colors(viewer), expected)
        # Carla diventa inattiva: esce dai grafici, gli altri non cambiano.
        Membership.objects.filter(pk=self.carla.pk).update(active=False)
        self.assertEqual(self.colors(self.ada), {'ada': COLORS[0], 'bruno': COLORS[1]})
        # Nuovo iscritto (nome alfabeticamente primo): indice 3, anche con Carla inattiva.
        self.users['aaron'] = get_user_model().objects.create_user('aaron', password='x')
        aaron = Membership.objects.create(user=self.users['aaron'], league=self.league)
        self.round_with(3, aaron)
        expected = {'aaron': COLORS[3], 'ada': COLORS[0], 'bruno': COLORS[1]}
        for viewer in (self.ada, self.bruno, aaron):
            self.assertEqual(self.colors(viewer), expected)
        # Iscritto disattivato come account: stessa regola.
        get_user_model().objects.filter(pk=self.users['bruno'].pk).update(is_active=False)
        self.assertEqual(self.colors(self.ada), {'aaron': COLORS[3], 'ada': COLORS[0]})

    def test_versus_color_equals_cumulative_color(self):
        self.round_with(1, self.ada, self.bruno, self.carla)
        for viewer, rival, rival_index, own_index in (
            (self.ada, self.carla, 2, 0), (self.carla, self.bruno, 1, 2), (self.bruno, self.ada, 0, 1),
        ):
            data = report(viewer, self.season, versus=str(rival.pk))
            self.assertEqual(data['versus']['color'], COLORS[rival_index])
            self.assertEqual(data['my_color'], COLORS[own_index])
            profiles = {p['name']: p['color'] for p in data['profiles']}
            self.assertEqual(profiles[data['versus']['name']], data['versus']['color'])
            self.assertEqual(profiles[viewer.user.username], data['my_color'])
        html = self.page('ada', reverse('dashboard') + f'?versus={self.carla.pk}').content.decode()
        legend = re.search(r'data-series="\d+" style="--series:([^"]+)">carla', html)
        self.assertEqual(legend.group(1), COLORS[2])
        # Nel confronto i colori sono fissi (rosso e blu tratteggiato), definiti nel CSS.
        self.assertIn('class="vs-key-item vs-other">carla', html)
        self.assertIn('class="vs-key-item vs-me">', html)

    def test_archived_season_uses_same_palette(self):
        old = Season.objects.create(year=2025)
        _, op, _ = self.gp(1, 'Vecchio', season=old)
        self.vote(self.carla, op, 'AAA')
        self.close(op)
        self.publish(op, 'AAA')
        old.archived = True
        old.save()
        self.assertEqual(self.colors(self.ada, season=old), {'carla': COLORS[2]})
        html = self.page('bruno', reverse('dashboard') + '?stagione=2025').content.decode()
        self.assertRegex(html, r'style="--series:%s">carla' % re.escape(COLORS[2]))
