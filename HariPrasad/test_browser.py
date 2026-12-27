import sqlite3
import tempfile
import threading
import shutil
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server

from app import app
import comparison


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
        # Exercise retraining without replacing the user's saved evaluation.
        benchmark_copy=Path(temporary)/'comparisons'
        latest=comparison.latest_report()
        if latest:
            seed=benchmark_copy/latest['run_id'];seed.mkdir(parents=True)
            for name in ['comparison.json','cleaned_crop.csv','dataset_corrections.csv','dataset_review.csv']:
                artifact=comparison.BENCHMARKS/latest['run_id']/name
                if artifact.exists(): shutil.copy2(artifact,seed/name)
            comparison.save_json(benchmark_copy/'latest.json',{'run_id':latest['run_id']})
        benchmarks_patch=patch('comparison.BENCHMARKS',benchmark_copy)
        benchmarks_patch.start()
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
                page.get_by_role('link',name='Comparison & Graphs',exact=True).click()
                expect(page.locator('#modelComparison svg')).to_be_visible()
                assert page.locator('.chart svg').count() >= 4
                assert page.locator('#modelComparison rect').count() == 1+4*page.locator('#diagnosticModel option').count()
                expect(page.locator('#auditChart svg')).to_be_visible()
                assert page.get_by_text('Live crop accuracy: unavailable — no outcome labels',exact=True).is_visible()
                assert page.locator('#apiPriceChart svg').count() > 0
                page.locator('#diagnosticModel').select_option('Logistic Regression')
                assert 'Logistic Regression' in page.locator('#confusionChart svg').get_attribute('aria-label')
                page.screenshot(path=str(output / 'comparison-desktop.png'),full_page=True)
                page.screenshot(path=str(output / 'comparison-preview.png'))
                with page.expect_download() as download_info:
                    page.locator('[data-chart="modelComparison"]').click()
                download=download_info.value
                download.save_as(str(output / 'model-comparison.svg'))
                assert '<svg' in (output / 'model-comparison.svg').read_text(encoding='utf-8')
                page.set_viewport_size({'width':390,'height':844})
                page.screenshot(path=str(output / 'comparison-mobile.png'),full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                page.set_viewport_size({'width':1440,'height':1000})
                page.locator('#trainComparison').click()
                expect(page.locator('#trainComparison')).to_be_disabled()
                expect(page.locator('#trainingStatus')).to_have_attribute('data-state','complete',timeout=300000)
                expect(page.locator('#diagnosticModel option')).to_have_count(5)
                page.locator('#diagnosticModel').select_option('CatBoost')
                expect(page.locator('#districtChart svg')).to_contain_text('Udupi')
                expect(page.locator('#districtChart svg')).to_contain_text('CatBoost')
                expect(page.locator('#modelComparison svg')).to_be_visible()
                page.goto('http://127.0.0.1:5051/')
                expect(page.locator('#season')).to_be_visible()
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
                per_ha = page.locator('.per-ha-profit').first.inner_text()
                first_range = page.locator('.dynamic-range').first.inner_text()
                page.locator('#landScaleInput').fill('2')
                assert page.locator('.dynamic-profit').first.inner_text() != first_profit
                assert page.locator('.dynamic-range').first.inner_text() != first_range
                assert 'mature plantation' in page.locator('.dynamic-unit').first.inner_text()
                for area in ('100', '1000', '0.1'):
                    page.locator('#landScaleInput').fill(area)
                    assert page.locator('#landScaleInput').input_value() == area
                    assert page.locator('.per-ha-profit').first.inner_text() == per_ha
                    assert page.locator('.crop-result-card').first.evaluate('''(card, area) =>
                        card.querySelector('.dynamic-profit').textContent === '₹' +
                        (Number(card.dataset.netProfit) * Number(area)).toLocaleString('en-IN',
                          {minimumFractionDigits:2,maximumFractionDigits:2})''', area)
                page.locator('#landScaleInput').fill('1001')
                assert page.locator('#areaError').is_visible()
                page.locator('#landScaleInput').fill('')
                page.locator('#landScaleInput').press_sequentially('100')
                assert page.locator('#landScaleInput').input_value() == '100'
                assert not page.locator('#areaError').is_visible()
                page.get_by_role('button',name='Increase area by one hectare').click()
                assert page.locator('#landScaleInput').input_value() == '101'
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
                assert page.locator('#rankingView').input_value() == 'profit_asc'
                assert page.locator('.crop-ranking-group').evaluate_all('''groups => groups.every(group => {
                    const cards = [...group.querySelectorAll('.crop-result-card')];
                    return cards.every((c, i) => i === 0 || Number(cards[i-1].dataset.netProfit) <= Number(c.dataset.netProfit));
                })''')
                for view, key in [('fit','fit'),('profit_desc','netProfit'),('balanced','rankingScore')]:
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
                page.goto('http://127.0.0.1:5051/?district=Belagavi')
                expect(page.locator('#district')).to_have_value('Belagavi')
                page.locator('#btnSubmitForm').click()
                page.wait_for_url('**/predict')
                assert page.locator('.crop-ranking-group').evaluate_all('''groups => groups.every(group => {
                    const cards = [...group.querySelectorAll('.crop-result-card')];
                    return cards.every((c, i) => i === 0 || Number(cards[i-1].dataset.netProfit) <= Number(c.dataset.netProfit));
                })''')
                page.screenshot(path=str(output / 'belagavi-results-mobile.png'), full_page=True)
                page.goto('http://127.0.0.1:5051/?district=Udupi')
                page.locator('#season').select_option('Rabi')
                assert float(page.locator('#rainfall').input_value()) == 334
                page.locator('#soil_ph').fill('6.65')
                page.locator('#season').select_option('Kharif')
                assert float(page.locator('#rainfall').input_value()) == 2028
                assert page.locator('#soil_ph').input_value() == '6.65'
                page.locator('#crop_type').select_option('Annual')
                page.locator('#btnSubmitForm').click()
                page.wait_for_url('**/predict')
                rice=page.locator('.crop-result-card[data-crop="Rice"]')
                expect(rice).to_be_visible()
                expect(rice.locator('.review-badge')).to_have_text('Financial review needed')
                assert float(rice.get_attribute('data-net-profit')) < 0
                msp=rice.locator('details').filter(has=page.locator('summary',has_text='Official MSP comparison'))
                msp.locator('summary').click()
                expect(msp).to_contain_text('8,452.78')
                expect(msp).to_contain_text('Paddy basis UNVERIFIED')
                expect(rice).to_contain_text('Statewide reference estimate')
                expect(rice.locator('.confidence-badge')).to_have_text('Low confidence')
                assert page.locator('.district-fit-summary').get_by_text('Rice',exact=True).is_visible()
                page.screenshot(path=str(output / 'udupi-rice-mobile.png'),full_page=True)
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
                page.set_viewport_size({'width':1440,'height':1000})
                scenario = rice.locator('.farm-scenario')
                scenario.locator('summary').click()
                expect(scenario.locator('output')).to_contain_text('844.01')
                scenario.locator('[data-field=price]').fill('2441')
                expect(scenario.locator('output')).to_contain_text('8,452.78')
                scenario.locator('[data-reset]').click()
                scenario.locator('[data-yield]').click()
                expect(scenario.locator('output')).to_contain_text('6,401.54')
                scenario.locator('summary').click()
                rice.screenshot(path=str(output / 'udupi-rice-review.png'))
                page.get_by_role('button', name='Sign out').click()
                page.get_by_role('link', name='Sign in', exact=True).first.click()
                page.get_by_role('link',name='Forgot password?',exact=True).click()
                assert page.get_by_text('Forgot your password?',exact=True).is_visible()
                assert page.get_by_text('Automatic email recovery is not configured',exact=False).is_visible()
                page.get_by_role('link',name='Return to sign in',exact=True).click()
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
            benchmarks_patch.stop()
            price_refresh.stop()
            server.shutdown()
            thread.join()
            app.config['DATABASE'] = original_database


if __name__ == '__main__':
    run_browser_checks()
