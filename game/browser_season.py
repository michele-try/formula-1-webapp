"""Collaudo del calendario multistagione in Chromium."""
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from django.urls import reverse
from playwright.sync_api import sync_playwright

from .models import League, Membership, Season, Weekend


class SeasonBrowserTest(StaticLiveServerTestCase):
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
                    page.locator('#season-select').select_option('2026')
                    page.locator('.season-switch button').click()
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

    def test_compile_test_native_driver_selects(self):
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
                    self.assertEqual(page.locator('.ds-box, .ds-native').count(), 0)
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
                        self.assertTrue(field.is_visible())
                        self.assertEqual(field.locator('option').count(), 23)
                        if touch:
                            field.tap()
                        else:
                            field.click()
                        self.assertTrue(field.evaluate('element => document.activeElement === element'))
                        # Il popup nativo è gestito dal browser/OS e non è interrogabile
                        # via DOM: Playwright seleziona l'opzione nel controllo nativo.
                        field.select_option(index=index)
                        saved[slot] = field.locator('option').nth(index).get_attribute('value')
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
