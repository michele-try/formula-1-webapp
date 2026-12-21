"""Collaudo del calendario multistagione in Chromium."""
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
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
