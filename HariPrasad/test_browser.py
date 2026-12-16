import sqlite3
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from app import app


# ---------- Full account and field-planning journey in a real browser ----------
def run_browser_checks():
    output = Path(__file__).parent / 'test-artifacts'
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as temporary:
        original_database = app.config['DATABASE']
        database = str(Path(temporary) / 'browser.sqlite3')
        with sqlite3.connect(original_database) as source:
            with sqlite3.connect(database) as target:
                source.backup(target)
                target.execute('DELETE FROM users')
                target.execute('DELETE FROM auth_attempts')
        source.close()
        target.close()
        app.config['DATABASE'] = database
        server = make_server('127.0.0.1', 5051, app, threaded=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        price_refresh = patch('app.refresh_daily')
        price_refresh.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel='chrome', headless=True)
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto('http://127.0.0.1:5051/')
                page.screenshot(path=str(output / 'home-desktop.png'), full_page=True)
                page.get_by_role('link', name='Create account', exact=True).click()
                page.locator('#name').fill('Harvest Tester')
                page.locator('#email').fill('browser@example.com')
                page.locator('#password').fill('Harvest test password')
                page.locator('#confirm_password').fill('Harvest test password')
                page.screenshot(path=str(output / 'register-desktop.png'), full_page=True)
                page.get_by_role('button', name='Create my account').click()
                page.wait_for_url('http://127.0.0.1:5051/')
                assert page.get_by_text('Harvest Tester', exact=True).is_visible()
                page.locator('[data-preset="Kodagu"]').click()
                assert page.locator('#district').input_value() == 'Kodagu'
                assert page.locator('#crop_type').input_value() == 'Perennial'
                assert page.locator('#season').input_value() == 'Kharif'
                page.locator('#btnSubmitForm').click()
                page.wait_for_url('**/predict')
                assert page.locator('.crop-result-card').count() > 0
                assert page.locator('.crop-result-card').count() == 1
                assert page.locator('.crop-name').inner_text() == 'Coffee'
                assert page.locator('.crop-result-card').evaluate_all("cards => cards.every(card => card.dataset.cropType === 'perennial')")
                page.screenshot(path=str(output / 'results-desktop.png'), full_page=True)
                first_profit = page.locator('.dynamic-profit').first.inner_text()
                first_range = page.locator('.dynamic-range').first.inner_text()
                page.locator('#landScaleInput').fill('2')
                assert page.locator('.dynamic-profit').first.inner_text() != first_profit
                assert page.locator('.dynamic-range').first.inner_text() != first_range
                assert 'mature plantation' in page.locator('.dynamic-unit').first.inner_text()
                page.locator('[data-filter="annual"]').click()
                assert page.locator('#filterEmpty').is_visible()
                page.locator('[data-filter="all"]').click()
                assert not page.locator('#filterEmpty').is_visible()
                page.get_by_role('link', name='Modify Field Inputs').click()
                expect(page.locator('#district')).to_have_value('Kodagu')
                assert page.locator('#btnSubmitForm').is_enabled()
                page.locator('#btnResetForm').click()
                assert page.locator('#district').input_value() == 'Bagalkot'
                page.locator('[data-preset="Bagalkot"]').click()
                assert page.locator('#season').input_value() == 'Rabi'
                assert page.locator('#crop_type').input_value() == 'Annual'
                page.locator('#crop_type').select_option('All')
                page.set_viewport_size({'width': 390, 'height': 844})
                page.evaluate("document.documentElement.style.scrollBehavior = 'auto'; window.scrollTo(0, 0)")
                page.screenshot(path=str(output / 'home-mobile.png'), full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                page.locator('#btnSubmitForm').click()
                page.wait_for_url('**/predict')
                for view, key in [('fit','fit'),('profit','netProfit'),('balanced','rankingScore')]:
                    page.locator('#rankingView').select_option(view)
                    assert page.locator('.crop-ranking-group').evaluate_all('''(groups, key) => groups.every(group => {
                        const cards = [...group.querySelectorAll('.crop-result-card')];
                        return new Set(cards.map(c => c.dataset.cropType)).size === 1 &&
                          cards.every((c, i) => i === 0 || Number(cards[i-1].dataset[key]) >= Number(c.dataset[key]));
                    })''',key)
                page.screenshot(path=str(output / 'results-mobile.png'), full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                page.get_by_role('link',name='Saved reports',exact=True).click()
                page.get_by_role('link',name='Bagalkot · Rabi',exact=True).first.click()
                assert 'Snapshot prices have not been refreshed' in page.locator('.report-timestamp').inner_text()
                page.get_by_role('button', name='Sign out').click()
                page.get_by_role('link', name='Sign in', exact=True).first.click()
                page.locator('#email').fill('browser@example.com')
                page.locator('#password').fill('Incorrect password')
                page.get_by_role('button', name='Sign in', exact=True).click()
                assert page.get_by_role('alert').is_visible()
                page.locator('#password').fill('Harvest test password')
                page.screenshot(path=str(output / 'login-mobile.png'), full_page=True)
                page.get_by_role('button', name='Sign in', exact=True).click()
                page.wait_for_url('http://127.0.0.1:5051/')
                assert page.get_by_text('Harvest Tester', exact=True).is_visible()
                assert not errors, errors
                browser.close()
                print('PASS: registration, login, logout, presets, predictions, calculator, filters, field restore, reset, mobile overflow, and JavaScript errors.')
        finally:
            price_refresh.stop()
            server.shutdown()
            thread.join()
            app.config['DATABASE'] = original_database


if __name__ == '__main__':
    run_browser_checks()
