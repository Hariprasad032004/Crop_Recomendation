import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import app, DISTRICT_PROFILES, SEASONS, recommend_and_rank
from auth import get_db
from live_data import DataUnavailable


class CropAdvisorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.original_database = app.config['DATABASE']
        self.database = str(Path(self.temp.name) / 'test.sqlite3')
        with sqlite3.connect(self.original_database) as source:
            with sqlite3.connect(self.database) as target:
                source.backup(target)
                target.execute('DELETE FROM users')
                target.execute('DELETE FROM auth_attempts')
        source.close()
        target.close()
        app.config.update(TESTING=True, DATABASE=self.database)
        self.client = app.test_client()

    def tearDown(self):
        app.config['DATABASE'] = self.original_database
        self.temp.cleanup()

    def token(self, path='/'):
        self.client.get(path)
        with self.client.session_transaction() as session:
            return session['csrf_token']

    def post(self, path, data=None):
        return self.client.post(path, data={**(data or {}), 'csrf_token': self.token()})

    def register(self):
        return self.post('/register', {'name': 'Field Tester', 'email': 'farmer@example.com',
                                     'password': 'Strong harvest 2026', 'confirm_password': 'Strong harvest 2026'})

    def field(self, district='Udupi', crop_type='Annual'):
        return {**DISTRICT_PROFILES[district], 'district': district,
                'season': 'Kharif', 'crop_type': crop_type}

    def test_public_pages_and_protected_report(self):
        for path in ['/', '/login', '/register']:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get('/predict').status_code, 302)
        self.assertEqual(self.client.post('/predict').location, '/login')

    def test_register_logout_login_and_password_storage(self):
        old_token = self.token()
        self.assertEqual(self.register().status_code, 302)
        self.assertNotEqual(old_token, self.token())
        with app.app_context():
            password = get_db().execute('SELECT password_hash FROM users').fetchone()[0]
            self.assertTrue(password.startswith('scrypt:'))
            self.assertNotIn('Strong harvest', password)
        self.assertEqual(self.post('/logout').status_code, 302)
        self.assertEqual(self.client.get('/logout').status_code, 405)
        self.assertEqual(self.post('/login', {'email': 'farmer@example.com', 'password': 'wrong'}).status_code, 401)
        self.assertEqual(self.post('/login', {'email': 'FARMER@example.com', 'password': 'Strong harvest 2026'}).status_code, 302)

    def test_duplicate_account_and_validation(self):
        self.register()
        self.post('/logout')
        self.assertEqual(self.register().status_code, 400)
        self.assertEqual(self.post('/register', {'name': 'A', 'email': 'bad', 'password': 'short'}).status_code, 400)

    def test_csrf_and_security_headers(self):
        self.assertEqual(self.client.post('/register', data={}).status_code, 400)
        self.register()
        self.assertEqual(self.client.post('/logout').status_code, 400)
        response = self.client.get('/')
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')

    def test_login_throttle(self):
        for _ in range(15):
            self.assertEqual(self.post('/login', {'email': 'none@example.com', 'password': 'wrong'}).status_code, 401)
        self.assertEqual(self.post('/login', {'email': 'none@example.com', 'password': 'wrong'}).status_code, 429)

    def test_real_predictions_all_durations_and_restore(self):
        self.register()
        with patch('app.refresh_daily'):
            for crop_type in ['Annual', 'Perennial', 'All']:
                response = self.post('/predict', self.field(crop_type=crop_type))
                self.assertEqual(response.status_code, 200)
                self.assertIn(b'crop-result-card', response.data)
                if crop_type != 'All':
                    types = re.findall(rb'data-crop-type="([^"]+)"', response.data)
                    self.assertTrue(types)
                    self.assertTrue(all(value.decode() == crop_type.lower() for value in types))
        with self.client.session_transaction() as session:
            self.assertEqual(session['field_inputs']['district'], 'Udupi')

    def test_invalid_prediction_inputs(self):
        self.register()
        for key, value in [('district', 'Unknown'), ('soil_ph', 'NaN'), ('rainfall', 'inf'),
                           ('humidity', '-1'), ('nitrogen', ''), ('crop_type', 'Unknown')]:
            response = self.post('/predict', {**self.field(), key: value})
            self.assertEqual(response.status_code, 400, (key, response.data[:200]))

    def test_model_failure_is_not_exposed(self):
        self.register()
        with patch('app.refresh_daily'), \
             patch('app.recommend_and_rank', side_effect=RuntimeError('private model path')):
            response = self.post('/predict', self.field())
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b'private model path', response.data)

    def test_live_data_page_requires_login_and_refreshes_sources(self):
        self.assertEqual(self.client.get('/data').status_code, 302)
        self.register()
        weather_data = {
            'district': 'Udupi', 'observed_at': '2026-12-16T09:00',
            'cache_status': 'fetched', 'data_kind': 'Modelled weather',
            'source': 'Open-Meteo', 'source_url': 'https://open-meteo.com/',
            'location_note': 'District centre', 'current': {
                'temperature_2m': 25.0, 'relative_humidity_2m': 70,
                'precipitation': 0, 'wind_speed_10m': 4
            }, 'forecast': [], 'stale': False
        }
        with patch('app.weather', return_value=weather_data), patch('app.refresh_daily') as auto_fetch:
            page = self.client.get('/data')
        auto_fetch.assert_called_once_with()
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Live data &amp; training', page.data)

        with patch('app.weather', return_value=weather_data) as weather_fetch, \
             patch('app.refresh_daily') as price_fetch:
            response = self.post('/data/refresh', {'district': 'Udupi'})
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Live data refresh completed.', response.data)
        weather_fetch.assert_called_once_with('Udupi', force=True)
        price_fetch.assert_called_once_with(force=True)

    def test_stale_weather_does_not_report_a_successful_refresh(self):
        self.register()
        with patch('app.weather',return_value={'stale':True,'current':{},'warning':'Earlier weather only'}), \
             patch('app.refresh_daily',return_value={'refresh_status':'no_matches'}):
            page=self.post('/data/refresh',{'district':'Udupi'})
        self.assertNotIn(b'Live data refresh completed.',page.data)
        self.assertIn(b'No new eligible prices',page.data)
        self.assertIn(b'Old weather data',page.data)

    def test_live_market_quote_is_used_for_profit_estimate(self):
        profile = DISTRICT_PROFILES['Udupi']
        market_quote = {
            'price': 5234.5, 'price_kind': 'Reported daily mandi price',
            'price_source': 'Agmarknet', 'price_date': '2026-12-15',
            'price_scope': 'Udupi'
        }
        with patch('app.quote', return_value=market_quote):
            results = recommend_and_rank(
                'Udupi', 'Kharif', profile['soil_type'], profile['water_source'],
                profile['agro_zone'], profile['soil_ph'], profile['nitrogen'],
                profile['phosphorus'], profile['potassium'], profile['organic_carbon'],
                profile['avg_temp'], profile['rainfall'], profile['humidity'],
                profile['irrigation_avail'], profile['elevation'], top_n=1
            )
        self.assertEqual(results.iloc[0]['predicted_price'], 5234.5)
        self.assertEqual(results.iloc[0]['price_kind'], 'Reported daily mandi price')

    def test_prediction_survives_live_feed_failure_and_discloses_fallback(self):
        self.register()
        with patch('app.refresh_daily', side_effect=DataUnavailable('provider unavailable')), \
             patch('app.quote', return_value=None), \
             patch('app.predict_month', return_value=None):
            response = self.post('/predict', self.field())
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Live mandi refresh failed: provider unavailable', response.data)
        self.assertIn(b'Bundled price-model estimate', response.data)

    def test_all_districts_and_seasons_model_smoke(self):
        for district, profile in DISTRICT_PROFILES.items():
            for season in SEASONS:
                results = recommend_and_rank(district, season, profile['soil_type'], profile['water_source'],
                                             profile['agro_zone'], profile['soil_ph'], profile['nitrogen'],
                                             profile['phosphorus'], profile['potassium'], profile['organic_carbon'],
                                             profile['avg_temp'], profile['rainfall'], profile['humidity'],
                                             profile['irrigation_avail'], profile['elevation'])
                if results.empty:
                    self.assertTrue(results.attrs['excluded'])
                    continue
                self.assertTrue((results.raw_fit_score >= 5).all())
                self.assertTrue((results.financial_review == (results.net_profit <= 0)).all())
                self.assertTrue((results.crop_type == 'Annual').all())
                for _, group in results.groupby(['crop_type','price_basis']):
                    self.assertTrue(group.net_profit.is_monotonic_increasing)


if __name__ == '__main__':
    unittest.main()
