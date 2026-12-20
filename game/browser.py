"""Collaudo opzionale in Chromium. Avviare con manage.py test game.browser."""
import re

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from playwright.sync_api import sync_playwright


class BrowserTest(StaticLiveServerTestCase):
    def test_two_weekends(self):
        call_command('demo')
        errors = []

        def page_for(user, password, width):
            page = browser.new_page(viewport={'width': width, 'height': 850})
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('response', lambda r: errors.append(r.url) if r.status >= 400 else None)
            page.set_default_timeout(5000)
            page.goto(self.live_server_url)
            page.fill('[name=username]', user)
            page.fill('[name=password]', password)
            submit(page.locator('.login-form'))
            return page

        def submit(form):
            with form.page.expect_navigation():
                form.locator('button[type=submit]').click()

        def menu(field):
            return field.locator('xpath=following-sibling::div[contains(@class, "ds")][1]')

        def fill(form, pole):
            # Scelta tramite il menù accessibile; il <select> nativo riceve il valore.
            for slot, code in [('pole', pole), ('P1', 'NOR'), ('P2', 'LEC'), ('P3', 'VER')]:
                field = form.locator(f'select[name={slot}]')
                if field.count():
                    combo = menu(field).get_by_role('combobox')
                    combo.click()
                    self.assertEqual(combo.get_attribute('aria-expanded'), 'true')
                    menu(field).get_by_role('option', name=re.compile(f'^{code},')).click()
                    self.assertEqual(combo.get_attribute('aria-expanded'), 'false')
                    expected = field.locator('option', has_text=f'{code} ·').get_attribute('value')
                    self.assertEqual(field.input_value(), expected)
                    self.assertIn(code, combo.inner_text())

        def keyboard(form):
            field = form.locator('select[name=pole]')
            combo = menu(field).get_by_role('combobox')
            combo.focus()
            combo.press('ArrowDown')
            self.assertEqual(combo.get_attribute('aria-expanded'), 'true')
            combo.press('v')
            combo.press('Enter')
            expected = field.locator('option', has_text='VER ·').get_attribute('value')
            self.assertEqual(field.input_value(), expected)
            combo.press('Escape')

        def check_width(page):
            page.wait_for_load_state('load')
            self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.url)

        def manage(page, path):
            page.locator('.management summary').click()
            return page.locator(f'.management form[action^="/{path}/"]').first

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            ada = page_for('ada', 'monza25', 1340)
            bruno = page_for('bruno', 'monaco15', 375)
            for name in ['Monza', 'Monaco']:
                for page, pole in [(ada, 'NOR'), (bruno, 'LEC')]:
                    page.locator('.calendar a', has_text=name).click()
                    check_width(page)
                    self.assertEqual(page.locator('.ballot').count(), 2 if name == 'Monza' else 1)
                    for ballot in page.locator('.ballot').all():
                        if ballot.locator('select[name=pole]').count():
                            keyboard(ballot)
                        fill(ballot, pole)
                        submit(ballot)
                        self.assertIn('salvato', page.locator('.notice').inner_text())
                    self.assertEqual(page.locator('.league table').count(), 0)
                for _ in range(2 if name == 'Monza' else 1):
                    form = manage(ada, 'chiudi')
                    form.locator('input[type=checkbox]').check()
                    submit(form)
                for slot in ('pole', 'P1'):
                    ada.locator('.management summary').click()
                    result = ada.locator(f'.management form:has(select[name={slot}])')
                    fill(result, 'NOR')
                    submit(result)
                bruno.reload()
                self.assertEqual(bruno.locator('.league table').count(), 1)
                self.assertEqual(bruno.locator('.league tbody tr').first.locator('th').inner_text(), 'Risultato')
                check_width(bruno)
            for page in [ada, bruno]:
                page.get_by_text('Classifica', exact=True).first.click()
                check_width(page)
                self.assertEqual(page.locator('table').first.locator('strong').all_text_contents(), ['50', '30'])
                page.locator('.tabs a', has_text='Statistiche').click()
                check_width(page)
                self.assertEqual(page.locator('.stats-grid section').count(), 6)
                self.assertIn('6/6 invii', page.locator('main').inner_text())
                page.locator('.logout').click()
                page.locator('.login-form').wait_for()
            browser.close()
        self.assertEqual(errors, [])
