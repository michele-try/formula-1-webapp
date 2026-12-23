"""Collaudo del calendario multistagione in Chromium."""
import re

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.urls import reverse
from playwright.sync_api import sync_playwright

from .models import League, Membership, Season, SeasonMembership, Session, Weekend
from .services import close_window, publish, vote


def contrast(first, second):
    """Rapporto di contrasto WCAG 2 tra due colori RGB (canali 0-255)."""
    def luminance(color):
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                  for c in (channel / 255 for channel in color)]
        return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]
    dark, light = sorted((luminance(first), luminance(second)))
    return (light + .05) / (dark + .05)


class SeasonBrowserTest(StaticLiveServerTestCase):
    def test_scoring_rules_navigation_on_mobile_and_desktop(self):
        call_command('demo')
        Season.objects.create(year=2025, archived=True, scoring_rules='2025')
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', 'ada')
                    page.fill('#id_password', 'monza25')
                    page.locator('.login-form button[type=submit]').click()
                    page.get_by_role('link', name='Statistiche').click()
                    self.assertEqual(page.locator('#scoring-rule-select').input_value(), '2026')
                    with page.expect_navigation():
                        page.locator('#scoring-rule-select').select_option('2025')
                    self.assertIn('regole=2025', page.url)
                    self.assertEqual(page.locator('#season-select').input_value(), '2027')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    page.get_by_role('link', name='Classifica').click()
                    self.assertEqual(page.locator('#scoring-rule-select').input_value(), '2025')
                    page.locator('.language-switch button[value=en]').click()
                    self.assertEqual(page.locator('html').get_attribute('lang'), 'en')
                    self.assertEqual(page.locator('#scoring-rule-select').input_value(), '2025')
                    self.assertEqual(page.locator('#scoring-rule-select option:checked').inner_text(), '2025')
                    page.get_by_role('link', name='Statistics').click()
                    self.assertEqual(page.locator('#scoring-rule-select').input_value(), '2025')
                    with page.expect_navigation():
                        page.locator('#season-select').select_option('2025')
                    self.assertEqual(page.locator('#scoring-rule-select option:checked').inner_text(), '2025 (default)')
                    self.assertNotIn('regole=', page.url)
                    with page.expect_navigation():
                        page.locator('#season-select').select_option('2027')
                    self.assertEqual(page.locator('#scoring-rule-select').input_value(), '2026')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    page.close()
            browser.close()

    def settle(self, page):
        """Attende due fotogrammi: gli eventi scroll arrivano in modo asincrono."""
        page.evaluate('() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))')

    def tip(self, page):
        """Titolo e righe della finestra aperta, dopo averne verificato unicità e posizione."""
        tip = page.locator('body > .plot-tip')
        tip.wait_for(state='visible', timeout=3000)
        self.assertEqual(page.locator('.plot-tip').count(), 1)
        box = tip.evaluate('''element => {
            const r = element.getBoundingClientRect();
            const root = document.documentElement;
            return {left: r.left, top: r.top, right: r.right, bottom: r.bottom,
                    width: root.clientWidth, height: root.clientHeight};
        }''')
        self.assertGreaterEqual(box['left'], 0, box)
        self.assertGreaterEqual(box['top'], 0, box)
        self.assertLessEqual(box['right'], box['width'], box)
        self.assertLessEqual(box['bottom'], box['height'], box)
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
        rows = [row.locator('span').all_inner_texts() for row in tip.locator('.plot-tip-row').all()]
        return tip.locator('.plot-tip-title').inner_text(), rows

    def assert_tip_closed(self, page):
        page.wait_for_function("() => [...document.querySelectorAll('.plot-tip')].every(tip => tip.hidden)", timeout=3000)
        self.assertFalse(page.locator('.plot-tip').is_visible())

    def test_account_changes_on_mobile_and_desktop(self):
        league = League.objects.create(name='Lega test')
        Season.objects.create(year=2027)
        users = {}
        for width in (375, 1340):
            user = get_user_model().objects.create_user(f'giocatore{width}', password='Password-test-2027')
            Membership.objects.create(league=league, user=user)
            users[width] = user
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    name = f'giocatore{width}'
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', name)
                    page.fill('#id_password', 'Password-test-2027')
                    page.locator('.login-form button[type=submit]').click()
                    page.get_by_role('link', name=f'Profilo personale di {name}').click()
                    page.wait_for_load_state('load')
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    self.assertIn(name, page.locator('main').inner_text())
                    self.assertEqual(page.locator('input[name="username"]:not([readonly]):not([disabled])').count(), 0)
                    self.assertEqual(page.get_by_role('button', name='Salva nome utente').count(), 0)
                    page.locator('#id_old_password').fill('Password-test-2027')
                    page.locator('#id_new_password1').fill('Nuova-Password-27!')
                    page.locator('#id_new_password2').fill('Nuova-Password-27!')
                    page.get_by_role('button', name='Cambia password').click()
                    self.assertIn('Password aggiornata', page.locator('.notice').inner_text())
                    page.close()
            browser.close()
        for width, user in users.items():
            user.refresh_from_db()
            self.assertEqual(user.username, f'giocatore{width}')
            self.assertTrue(user.check_password('Nuova-Password-27!'))

    def test_calendar_scroll_stays_on_screen_after_navigation(self):
        league = League.objects.create(name='Lega test')
        user = get_user_model().objects.create_user('giocatore', password='Password-test-2027')
        Membership.objects.create(league=league, user=user)
        seasons = [Season.objects.create(year=2026, archived=True), Season.objects.create(year=2027)]
        for season in seasons:
            for number in range(1, 25):
                Weekend.objects.create(season=season, round_no=number, name=f'Gran Premio {number}')

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', user.username)
                    page.fill('#id_password', 'Password-test-2027')
                    page.locator('.login-form button[type=submit]').click()
                    page.wait_for_load_state('load')
                    self.assertFalse(page.get_by_role('button', name='Vai').is_visible())
                    with page.expect_navigation():
                        page.locator('#season-select').select_option('2026')
                    page.wait_for_load_state('load')
                    calendar = page.locator('.calendar')
                    self.assertEqual(calendar.get_attribute('data-calendar-season'), '2026')
                    calendar.evaluate('(element) => { element.scrollLeft = 1000; }')
                    # Seleziona un collegamento interamente visibile dopo lo scroll.
                    link = calendar.locator('a').evaluate_all('''links => links.find(link => {
                      const r = link.getBoundingClientRect();
                      const parent = link.parentElement.getBoundingClientRect();
                      return r.left >= parent.left && r.right <= parent.right;
                    }).getAttribute('href')''')
                    offset = calendar.evaluate('element => element.scrollLeft')
                    calendar.locator(f'a[href="{link}"]').click()
                    page.wait_for_load_state('load')
                    self.assertAlmostEqual(page.locator('.calendar').evaluate('element => element.scrollLeft'), offset, delta=1)
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    page.get_by_role('link', name='Statistiche').click()
                    page.wait_for_load_state('load')
                    self.assertEqual(page.locator('#season-select').input_value(), '2026')
                    page.close()
            browser.close()

    def test_potential_chart_personal_losses_and_independent_guides(self):
        call_command('demo')
        ada = Membership.objects.get(user__username='ada')
        bruno = Membership.objects.get(user__username='bruno')
        pole = Session.objects.filter(kind='pole').order_by('weekend__round_no').first()
        race = Session.objects.filter(kind='race').order_by('weekend__round_no').first()
        qualification = {'pole': str(pole.entries.get(driver__code='NOR').pk)}
        podium = {slot: str(race.entries.get(driver__code=code).pk)
                  for slot, code in [('P1', 'NOR'), ('P2', 'LEC'), ('P3', 'VER')]}
        own = {slot: str(race.entries.get(driver__code=code).pk)
               for slot, code in [('P1', 'HAM'), ('P2', 'LEC'), ('P3', 'NOR')]}
        vote(ada, pole.window, qualification)
        vote(ada, race.window, podium)
        vote(bruno, race.window, own)
        close_window(ada, pole.window)
        close_window(ada, race.window)
        publish(ada, pole, qualification)
        publish(ada, race, podium)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', 'bruno')
                    page.fill('#id_password', 'monaco15')
                    page.locator('.login-form button[type=submit]').click()
                    page.get_by_role('link', name='Statistiche').click()
                    page.wait_for_load_state('load')
                    point_plot = page.locator('#punti-potenziali [data-potential-panel].potential-points')
                    tick_plot = page.locator('#punti-potenziali [data-potential-panel].potential-ticks')
                    self.assertTrue(point_plot.is_visible())
                    self.assertFalse(tick_plot.is_visible())
                    self.assertIn('NOR', page.locator('#punti-potenziali').inner_text())

                    def measure(plot):
                        measures = plot.locator('.potential-column').evaluate_all('''columns => columns.map(column => {
                            const bar = column.querySelector('.potential-bar');
                            const meanBar = column.querySelector('.potential-mean');
                            const mean = meanBar.getBoundingClientRect();
                            const meanStyle = getComputedStyle(meanBar);
                            const channels = color => color.match(/[\\d.]+/g).map(Number);
                            const marker = column.querySelector('.potential-personal');
                            const personal = marker ? marker.getBoundingClientRect() : null;
                            const rect = bar.getBoundingClientRect();
                            return {
                                code: column.querySelector('.potential-code').textContent.trim(),
                                height: rect.height, width: rect.width,
                                fill: getComputedStyle(bar).fill,
                                left: rect.left, meanLeft: mean.left, meanWidth: mean.width,
                                team: channels(getComputedStyle(bar).fill), meanFill: channels(meanStyle.fill),
                                meanAlpha: Number(meanStyle.fillOpacity) * Number(meanStyle.opacity),
                                meanStroke: meanStyle.stroke,
                                bottom: rect.bottom, meanBottom: mean.bottom, meanHeight: mean.height,
                                personalHeight: personal ? rect.bottom - personal.y : 0,
                                personalWidth: personal ? personal.width : 0,
                            };
                        })''')
                        return {row['code']: row for row in measures}

                    def check_means(rows):
                        composed = {}
                        for code, row in rows.items():
                            if row['meanHeight'] <= 0:
                                continue
                            with self.subTest(width=width, driver=code):
                                self.assertAlmostEqual(row['meanWidth'], row['width'], delta=1)
                                self.assertAlmostEqual(row['meanLeft'], row['left'], delta=1)
                                self.assertEqual(row['meanStroke'], 'none')
                                fill, team = row['meanFill'], row['team'][:3]
                                self.assertEqual(row['meanAlpha'] * (fill[3] if len(fill) > 3 else 1), 1)
                                composed[code] = fill[:3]
                                # Distinguibile dalla barra della squadra sovrapposta.
                                self.assertGreaterEqual(contrast(fill[:3], team), 2, (fill, team))
                        self.assertLessEqual({'NOR', 'LEC'}, set(composed))
                        self.assertGreater(max(abs(a - b) for a, b in zip(composed['NOR'], composed['LEC'])), 20)

                    bars = measure(point_plot)
                    check_means(bars)
                    self.assertGreater(bars['NOR']['height'], 30)
                    self.assertGreater(bars['NOR']['width'], 0)
                    self.assertNotIn(bars['NOR']['fill'], ('none', 'transparent', 'rgba(0, 0, 0, 0)'))
                    self.assertAlmostEqual(bars['VER']['height'] / bars['NOR']['height'], 4 / 7, delta=.02)
                    self.assertAlmostEqual(bars['LEC']['height'] / bars['NOR']['height'], 3 / 7, delta=.02)
                    self.assertEqual(bars['HAM']['height'], 0)
                    self.assertAlmostEqual(bars['NOR']['meanHeight'] / bars['NOR']['height'], .5, delta=.02)
                    self.assertAlmostEqual(bars['NOR']['bottom'], bars['NOR']['meanBottom'], delta=1)
                    self.assertAlmostEqual(bars['NOR']['personalHeight'], 0, delta=1)
                    self.assertGreater(bars['LEC']['personalWidth'], 0)
                    self.assertAlmostEqual(bars['LEC']['personalHeight'], bars['LEC']['height'], delta=1)
                    norris = point_plot.get_by_role('button', name='NOR · Norris — Potenziale: 7 · Media gruppo: 3,5 · Tu: 0')
                    self.assertTrue(norris.is_visible())
                    self.assertEqual(page.locator('.potential-readout').count(), 0)
                    norris_tip = ('NOR · Norris', [['Potenziale', '7'], ['Media gruppo', '3,5'], ['Tu', '0']])
                    norris.scroll_into_view_if_needed()
                    self.settle(page)
                    norris.focus()
                    self.assertEqual(self.tip(page), norris_tip)
                    norris.blur()
                    self.assert_tip_closed(page)
                    norris.hover()
                    self.assertEqual(self.tip(page), norris_tip)
                    page.mouse.move(1, 1)
                    self.assert_tip_closed(page)
                    norris.hover()
                    self.tip(page)
                    page.keyboard.press('Escape')
                    self.assert_tip_closed(page)
                    page.mouse.move(1, 1)
                    norris.hover()
                    self.tip(page)
                    page.evaluate('window.scrollBy(0, 40)')
                    self.assert_tip_closed(page)
                    # Ultima colonna: su mobile sta oltre il bordo del riquadro a scorrimento.
                    last = point_plot.locator('.potential-driver').last
                    page.mouse.move(1, 1)
                    # Lo scorrimento causato dal focus non deve chiudere la finestra appena aperta.
                    last.focus()
                    self.settle(page)
                    self.assertTrue(last.get_attribute('aria-label').startswith(self.tip(page)[0]))
                    page.locator('#vista-potenziale-tick').evaluate('element => element.click()')
                    self.assert_tip_closed(page)
                    page.locator('#vista-potenziale-punti').evaluate('element => element.click()')
                    self.assertIn('Media gruppo', page.locator('#punti-potenziali .potential-legend').inner_text())
                    page.locator('label[for="vista-potenziale-tick"]').click()
                    self.assertFalse(point_plot.is_visible())
                    self.assertTrue(tick_plot.is_visible())
                    tick_bars = measure(tick_plot)
                    check_means(tick_bars)
                    self.assertEqual(list(tick_bars)[:3], ['NOR', 'LEC', 'VER'])
                    self.assertAlmostEqual(tick_bars['NOR']['meanHeight'] / tick_bars['NOR']['height'], .5, delta=.02)
                    self.assertAlmostEqual(tick_bars['LEC']['meanHeight'] / tick_bars['NOR']['height'], 1.5 / 4, delta=.02)
                    self.assertAlmostEqual(tick_bars['LEC']['personalHeight'] / tick_bars['NOR']['height'], 1 / 4, delta=.02)
                    lec = tick_plot.get_by_role('button', name='LEC · Leclerc — Potenziale: 2 · Media gruppo: 1,5 · Tu: 1')
                    lec.scroll_into_view_if_needed()
                    self.settle(page)
                    lec.click()
                    self.assertEqual(self.tip(page), (
                        'LEC · Leclerc', [['Potenziale', '2'], ['Media gruppo', '1,5'], ['Tu', '1']]))
                    page.locator('label[for="vista-potenziale-punti"]').click()
                    self.assertTrue(point_plot.is_visible())
                    if width == 1340:
                        popular = page.locator('section.card').filter(
                            has=page.get_by_role('heading', name='Piloti più scelti', exact=True))
                        productive = page.locator('section.card').filter(
                            has=page.get_by_role('heading', name='Punti per pilota', exact=True))
                        left = popular.locator('.stat-bar').first.bounding_box()
                        right = productive.locator('.mode-total .stat-bar').first.bounding_box()
                        self.assertAlmostEqual(left['y'], right['y'], delta=1)
                        for mode, selector in [('media', '.mode-avg'), ('hit-rate', '.mode-hit-rate')]:
                            productive.locator(f'label[for="vista-piloti-{mode}"]').click()
                            left = popular.locator('.stat-bar').first.bounding_box()
                            right = productive.locator(f'{selector} .stat-bar').first.bounding_box()
                            self.assertAlmostEqual(left['y'], right['y'], delta=1)
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    guides = page.locator('.stat-guide')
                    self.assertGreaterEqual(guides.count(), 7)
                    self.assertEqual(page.locator('.stats-guide').count(), 0)
                    first, second = guides.nth(0), guides.nth(1)
                    first.locator('summary').focus()
                    first.locator('summary').press('Enter')
                    self.assertTrue(first.evaluate('element => element.open'))
                    self.assertFalse(second.evaluate('element => element.open'))
                    first.locator('summary').press('Enter')
                    self.assertFalse(first.evaluate('element => element.open'))
                    page.goto(self.live_server_url + reverse('my_drivers'))
                    self.assertTrue(page.locator('#migliori-amici-personali').get_by_role(
                        'heading', name='Migliori amici', exact=True).is_visible())
                    self.assertTrue(page.locator('#punti-persi').is_visible())
                    points = page.locator('#punti-persi .lost-points')
                    ticks = page.locator('#punti-persi .lost-ticks')
                    self.assertTrue(points.is_visible())
                    self.assertFalse(ticks.is_visible())
                    self.assertEqual(points.locator('tbody .pilot-code').all_inner_texts(), ['NOR', 'VER'])
                    self.assertIn('14', points.locator('tfoot').inner_text())
                    self.assertIn('11', points.locator('tfoot').inner_text())
                    page.locator('label[for="vista-persi-tick"]').click()
                    self.assertTrue(ticks.is_visible())
                    self.assertFalse(points.is_visible())
                    self.assertEqual(ticks.locator('tbody .pilot-code').all_inner_texts(), ['NOR', 'VER', 'LEC'])
                    self.assertEqual(ticks.locator('tfoot td').all_inner_texts(), ['8', '1', '7'])
                    page.locator('label[for="vista-persi-punti"]').click()
                    self.assertTrue(points.is_visible())
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    page.close()
            browser.close()

    def test_cumulative_points_tip(self):
        call_command('demo')
        ada = Membership.objects.get(user__username='ada')
        bruno = Membership.objects.get(user__username='bruno')
        carlo = Membership.objects.create(
            league=ada.league, user=get_user_model().objects.create_user('carlo', password='Password-test-2027'))
        SeasonMembership.objects.create(member=carlo, season=Season.objects.get(year=2027))

        def pick(session, *codes):
            slots = ['pole'] if session.kind == 'pole' else ['P1', 'P2', 'P3']
            return {slot: str(session.entries.get(driver__code=code).pk) for slot, code in zip(slots, codes)}

        monza, monaco = Weekend.objects.order_by('round_no')
        pole, race = monza.sessions.get(kind='pole'), monza.sessions.get(kind='race')
        # Monza: Ada tutto esatto = 25; Bruno e Carlo solo P2 = 3, in pareggio.
        vote(ada, pole.window, pick(pole, 'NOR'))
        vote(ada, race.window, pick(race, 'NOR', 'LEC', 'VER'))
        for member in (bruno, carlo):
            vote(member, race.window, pick(race, 'HAM', 'LEC', 'NOR'))
        # Monaco: Ada solo P3 = 4; Bruno pole e P2 = 8; Carlo solo P1 = 2.
        pole2, race2 = monaco.sessions.get(kind='pole'), monaco.sessions.get(kind='race')
        for member, first, podium in [
            (ada, 'HAM', ('HAM', 'RUS', 'VER')),
            (bruno, 'NOR', ('HAM', 'LEC', 'PIA')),
            (carlo, 'HAM', ('NOR', 'RUS', 'PIA')),
        ]:
            vote(member, pole2.window, pick(pole2, first) | pick(race2, *podium))
        for window in (pole.window, race.window, pole2.window):
            close_window(ada, window)
        for first, second in ((pole, race), (pole2, race2)):
            publish(ada, first, pick(first, 'NOR'))
            publish(ada, second, pick(second, 'NOR', 'LEC', 'VER'))
        expected = {'ada': [0, 25, 29], 'bruno': [0, 3, 11], 'carlo': [0, 3, 5]}

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    errors = []
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', 'bruno')
                    page.fill('#id_password', 'monaco15')
                    page.locator('.login-form button[type=submit]').click()
                    page.get_by_role('link', name='Statistiche').click()
                    page.wait_for_load_state('load')
                    plot = page.locator('svg[data-plot="cumulati"]')
                    lines = plot.locator('polyline[data-name]')
                    self.assertEqual({line.get_attribute('data-name'): [int(value) for value in re.findall(
                        r'\d+', line.get_attribute('data-values'))] for line in lines.all()}, expected)

                    def point(name, index):
                        """Posizione sullo schermo del punto disegnato."""
                        return plot.locator(f'polyline[data-name="{name}"]').evaluate('''(line, index) => {
                            const p = line.points[index];
                            const at = new DOMPoint(p.x, p.y).matrixTransform(line.getScreenCTM());
                            return [at.x, at.y];
                        }''', index)

                    def place(name, index, top):
                        """Porta il punto all'altezza indicata del viewport, con il puntatore altrove."""
                        page.mouse.move(1, 1)
                        page.evaluate('delta => window.scrollBy(0, delta)', point(name, index)[1] - top)
                        self.settle(page)
                        return point(name, index)

                    def hover(name, index, top=425, dx=0, dy=0):
                        x, y = place(name, index, top)
                        page.mouse.move(x + dx, y + dy)
                        return x, y

                    labels = ['Via', 'R1 · Monza', 'R2 · Monaco']
                    for name, index in [('ada', 1), ('ada', 2), ('bruno', 2), ('carlo', 2)]:
                        with self.subTest(width=width, player=name, round=index):
                            # Scarto verso l'interno: il puntatore non deve centrare il punto.
                            x, y = hover(name, index, dx=-6, dy=4)
                            title, rows = self.tip(page)
                            self.assertEqual(title, name)
                            text = page.locator('.plot-tip').inner_text()
                            self.assertIn(labels[index], text)
                            self.assertIn(['Punti', str(expected[name][index])], rows)
                            for other in set(expected) - {name}:
                                self.assertNotIn(other, text)
                            dot = page.locator('.plot-dot:visible')
                            self.assertEqual(dot.count(), 1)
                            box = dot.bounding_box()
                            self.assertAlmostEqual(box['x'] + box['width'] / 2, x, delta=1.5)
                            self.assertAlmostEqual(box['y'] + box['height'] / 2, y, delta=1.5)

                    with self.subTest(width=width, case='pareggio'):
                        hover('ada', 0, dx=4, dy=-4)
                        title, rows = self.tip(page)
                        self.assertEqual(title, 'Via')
                        self.assertCountEqual(rows, [['ada', '0'], ['bruno', '0'], ['carlo', '0']])
                        hover('bruno', 1)
                        title, rows = self.tip(page)
                        self.assertEqual(title, 'R1 · Monza')
                        self.assertCountEqual(rows, [['bruno', '3'], ['carlo', '3']])

                    with self.subTest(width=width, case='serie nascosta'):
                        legend = page.locator('.plot-key[data-legend="cumulati"]')
                        for name in ('carlo', 'ada'):
                            legend.get_by_role('button', name=name).click()
                        hover('bruno', 1)
                        self.assertEqual(self.tip(page)[0], 'bruno')
                        self.assertNotIn('carlo', page.locator('.plot-tip').inner_text())
                        hover('bruno', 2, dx=-6)
                        self.tip(page)
                        # Il punto di Ada dista oltre 40 px da ogni serie ancora visibile.
                        # Un elemento con display:none non ha matrice: si usa quella dello svg.
                        x, y = plot.evaluate('''svg => {
                            const p = svg.querySelector('polyline[data-name="ada"]').points[2];
                            const at = new DOMPoint(p.x, p.y).matrixTransform(svg.getScreenCTM());
                            return [at.x, at.y];
                        }''')
                        page.mouse.move(x - 6, y + 2)
                        self.assert_tip_closed(page)
                        legend.get_by_role('button', name='Mostra tutti').click()
                        hover('ada', 2, dx=-6)
                        self.assertEqual(self.tip(page)[0], 'ada')

                    with self.subTest(width=width, case='chiusura'):
                        hover('ada', 1)
                        self.tip(page)
                        page.keyboard.press('Escape')
                        self.assert_tip_closed(page)
                        self.assertEqual(page.locator('.plot-dot:visible').count(), 0)
                        hover('ada', 1)
                        self.tip(page)
                        page.mouse.move(1, 1)
                        self.assert_tip_closed(page)
                        self.assertEqual(page.locator('.plot-dot:visible').count(), 0)

                    # Punti a ridosso dei bordi: tip() verifica che la finestra resti nel viewport.
                    for name, index, inward in [('ada', 0, 4), ('ada', 2, -4), ('bruno', 2, -4)]:
                        with self.subTest(width=width, edge='alto', player=name, round=index):
                            _, y = hover(name, index, top=6, dx=inward)
                            self.assertAlmostEqual(y, 6, delta=2)
                            self.tip(page)
                        with self.subTest(width=width, edge='basso', player=name, round=index):
                            # Il viewport si accorcia fin sotto il punto: la pagina può non scorrere abbastanza.
                            _, y = place(name, index, 425)
                            page.set_viewport_size({'width': width, 'height': round(y) + 6})
                            self.settle(page)
                            x, y = point(name, index)
                            page.mouse.move(x + inward, y)
                            self.tip(page)
                        page.set_viewport_size({'width': width, 'height': 850})

                    # Il primo e l'ultimo round stanno sul bordo del disegno: il raggio vale anche fuori.
                    for name, index, outward in [('ada', 0, -6), ('ada', 2, 6)]:
                        with self.subTest(width=width, case='oltre il bordo del disegno', round=index):
                            hover(name, index, dx=outward)
                            self.tip(page)
                    self.assertFalse(errors)
                    page.close()
            browser.close()

    def test_driver_menus_show_team_colour_and_bold_name(self):
        call_command('stagione_2027')
        call_command('compile_test')
        league = League.objects.create(name='Lega test')
        user = get_user_model().objects.create_user('giocatore', password='Password-test-2027')
        Membership.objects.create(league=league, user=user, manager=True)
        test_gp = Season.objects.get(key='compile_test').weekend_set.get(round_no=1)
        real_gp = Season.objects.get(year=2027).weekend_set.get(round_no=1)

        errors = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in (375, 1340):
                with self.subTest(width=width):
                    touch = width == 375
                    page = browser.new_page(
                        viewport={'width': width, 'height': 850},
                        has_touch=touch,
                        is_mobile=touch,
                    )
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(self.live_server_url + reverse('login'))
                    page.fill('#id_username', user.username)
                    page.fill('#id_password', 'Password-test-2027')
                    page.locator('.login-form button[type=submit]').click()
                    page.goto(self.live_server_url + reverse('weekend', args=[test_gp.pk]))
                    self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))
                    choices = {
                        'pole': 22 if touch else 21,
                        'P1': 20,
                        'P2': 19,
                        'P3': 18,
                    }
                    saved = {}
                    for slot, index in choices.items():
                        field = page.locator(f'.ballot select[name={slot}]')
                        menu = field.locator('xpath=following-sibling::div')
                        box, option = menu.locator('.ds-box'), menu.locator('[role=option]').nth(index)
                        self.assertEqual(menu.locator('[role=option]').count(), 23)
                        (box.tap if touch else box.click)()
                        source = field.locator('option').nth(index)
                        for target in (option, box):  # in elenco e, dopo la scelta, nella casella
                            name = target.locator('.ds-name')
                            self.assertEqual(name.inner_text(), source.get_attribute('data-name'))
                            self.assertEqual(name.evaluate('e => getComputedStyle(e).fontWeight'), '700')
                            self.assertEqual(
                                target.locator('.swatch').evaluate("e => e.style.getPropertyValue('--c')"),
                                source.get_attribute('data-color'))
                            if target is option:
                                (option.tap if touch else option.click)()
                        saved[slot] = source.get_attribute('value')
                        self.assertEqual(field.input_value(), saved[slot])
                        if slot in ('pole', 'P3'):
                            form = field.locator('xpath=ancestor::form')
                            form.locator('button[type=submit]').click()
                            self.assertIn('salvato', page.locator('.notice').inner_text())
                            for saved_slot, value in saved.items():
                                self.assertEqual(page.locator(
                                    f'.ballot select[name={saved_slot}]'
                                ).input_value(), value)
                    page.goto(self.live_server_url + reverse('weekend', args=[real_gp.pk]))
                    # I controlli del gestore sono disponibili anche prima dell'apertura.
                    self.assertGreater(page.locator('.ds-box').count(), 0)
                    self.assertGreater(page.locator('select.ds-native').count(), 0)
                    page.close()
            browser.close()
        self.assertFalse(errors)
