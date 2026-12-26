"""Collaudo della griglia di partenza in Chromium. Avviare con manage.py test game.browser_grid."""
from datetime import timedelta

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from .browser_season import contrast
from .models import GridPosition, Session, Team

WIDTHS = (375, 1340)  # telefono, scrivania
MISSING = 20  # nessuno parte da qui: l'ultimo dei 22 è ventitreesimo
SLOTS = '''items => items.map(item => {
  const box = item.getBoundingClientRect();
  const car = item.querySelector('.grid-car'), code = item.querySelector('.grid-code');
  const rgb = value => {
    const context = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
    context.fillStyle = value; context.fillRect(0, 0, 1, 1);
    return [...context.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const style = getComputedStyle(car), range = document.createRange();
  range.selectNodeContents(code);
  return {
    position: item.value, shown: +item.querySelector('.grid-position').innerText,
    code: code.innerText, name: item.querySelector('.sr-only').textContent, title: item.title,
    left: box.left, top: box.top, width: box.width, height: box.height,
    spare: car.getBoundingClientRect().right - range.getBoundingClientRect().right,
    team: getComputedStyle(item).getPropertyValue('--c').trim(), band: getComputedStyle(item.querySelector('.swatch')).backgroundColor,
    text: rgb(getComputedStyle(code).color), back: rgb(style.backgroundColor),
  };
})'''


class GridBrowserTest(StaticLiveServerTestCase):
    def setUp(self):
        call_command('demo')
        self.race = Session.objects.filter(kind='race').select_related('weekend').order_by('weekend__round_no').first()
        self.address = self.live_server_url + reverse('weekend', args=[self.race.weekend_id])
        # Casi limite: una squadra bianca e una nera devono restare leggibili.
        Team.objects.filter(name='Ferrari').update(color='#FFFFFF')
        Team.objects.filter(name='Williams').update(color='#000000')

    def close_pole(self):
        window = self.race.weekend.sessions.get(kind='pole').window
        window.closes_at = timezone.now() - timedelta(minutes=1)
        window.save()

    def fill_grid(self):
        entries = list(self.race.entries.select_related('driver', 'team').order_by('-number'))
        positions = [position for position in range(1, len(entries) + 2) if position != MISSING]
        # Inserite al contrario: l'ordine della pagina non deve dipendere dal database.
        GridPosition.objects.bulk_create([
            GridPosition(session=self.race, entry=entry, position=position)
            for position, entry in reversed(list(zip(positions, entries)))
        ])
        return dict(zip(positions, entries))

    def login(self, browser, user, password, width):
        page = browser.new_page(viewport={'width': width, 'height': 850})
        page.set_default_timeout(5000)
        page.goto(self.live_server_url + reverse('login'))
        page.fill('#id_username', user)
        page.fill('#id_password', password)
        page.locator('.login-form button[type=submit]').click()
        page.wait_for_url(lambda url: '/login/' not in url)
        page.goto(self.address)
        return page

    def assert_page_fits(self, page):
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'))

    def test_two_staggered_rows_in_grid_order(self):
        self.close_pole()
        expected = self.fill_grid()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in WIDTHS:
                with self.subTest(width=width):
                    page = self.login(browser, 'bruno', 'monaco15', width)
                    slots = page.locator('.grid-slots > li').evaluate_all(SLOTS)
                    self.assertEqual([slot['position'] for slot in slots], list(expected))
                    first, second = slots[0], slots[1]
                    half = first['width'] / 2
                    self.assertGreaterEqual(second['top'], first['top'] + first['height'])
                    for slot in slots:
                        entry, position = expected[slot['position']], slot['position']
                        # Ogni posizione avanza di mezza casella, anche oltre il posto mancante.
                        self.assertAlmostEqual(slot['left'], first['left'] + (position - 1) * half, delta=1)
                        self.assertAlmostEqual(slot['top'], (first if position % 2 else second)['top'], delta=1)
                        self.assertEqual((slot['shown'], slot['code']), (position, entry.driver.code))
                        self.assertEqual(slot['name'], f'{entry.driver.short_name}, {entry.team.name}')
                        self.assertEqual(slot['title'], f'{position} · {entry.driver.short_name} · {entry.team.name}')
                        self.assertEqual(slot['team'].lower(), entry.team.color.lower())
                        rgb = ', '.join(str(int(entry.team.color[i:i + 2], 16)) for i in (1, 3, 5))
                        self.assertIn(f'rgb({rgb})', slot['band'])
                        self.assertGreaterEqual(contrast(slot['text'], slot['back']), 4.5, slot)
                        self.assertGreaterEqual(slot['spare'], 0, slot)
                    self.assertGreater(second['left'], first['left'])
                    self.assert_page_fits(page)

                    scroller = page.locator('.grid-scroll')
                    overflow = scroller.evaluate('element => element.scrollWidth - element.clientWidth')
                    if width == 375:
                        self.assertGreater(overflow, 0)
                        scroller.focus()
                        page.keyboard.press('ArrowRight')
                        page.wait_for_function("() => document.querySelector('.grid-scroll').scrollLeft > 0")
                        scroller.evaluate('element => { element.scrollLeft = element.scrollWidth; }')
                        last = page.locator('.grid-slots > li').last.bounding_box()
                        self.assertLessEqual(last['x'] + last['width'], width)
                        self.assert_page_fits(page)
                    else:
                        self.assertLessEqual(overflow, 0)
                    # Il riquadro precede i pronostici della lega.
                    self.assertTrue(page.evaluate('''() => Boolean(
                        document.querySelector('.starting-grid').compareDocumentPosition(
                            document.querySelector('.league')) & Node.DOCUMENT_POSITION_FOLLOWING)'''))
                    page.close()
            browser.close()

    def visit_all(self, check):
        """Pagina del GP per gestore e giocatore, a ogni larghezza."""
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for width in WIDTHS:
                for name, password in (('ada', 'monza25'), ('bruno', 'monaco15')):
                    with self.subTest(name=name, width=width):
                        page = self.login(browser, name, password, width)
                        check(page, name)
                        self.assert_page_fits(page)
                        page.close()
            browser.close()

    def test_hidden_while_pole_is_open(self):
        def check(page, name):
            self.assertEqual(page.locator('.starting-grid').count(), 0)
            self.assertEqual(page.locator('input[value=griglia]').count(), 0)

        self.visit_all(check)

    def test_waiting_state_and_button_only_for_manager(self):
        def check(page, name):
            box = page.locator('.starting-grid')
            self.assertEqual(box.locator('.grid-waiting').inner_text(), 'Griglia in attesa')
            self.assertEqual(box.locator('li').count(), 0)
            form = page.locator('form:has(input[value=griglia])')
            self.assertEqual(form.count(), int(name == 'ada'))
            if name == 'ada':
                page.locator('.management > summary').click()
                self.assertTrue(form.get_by_role('button', name='Scarica griglia').is_visible())
                self.assertEqual(form.get_attribute('action'), reverse('publish', args=[self.race.pk]))
                self.assertEqual(form.locator('[name=csrfmiddlewaretoken], [name=lega]').count(), 2)
            self.assert_page_fits(page)
            with page.expect_navigation():
                page.locator('.language-switch button[value=en]').click()
            self.assertEqual(box.locator('h2').inner_text().strip(), 'Starting grid')
            self.assertEqual(box.locator('.grid-waiting').inner_text(), 'Awaiting the grid')

        self.close_pole()
        self.visit_all(check)
