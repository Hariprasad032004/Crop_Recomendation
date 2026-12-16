import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from live_data import weather


class LiveDataTests(unittest.TestCase):
    def test_weather_archive_keeps_one_row_per_district_timestamp(self):
        payload = {
            'current': {
                'time': '2026-12-16T09:00',
                'temperature_2m': 25.0,
                'relative_humidity_2m': 70,
                'precipitation': 0.0,
                'wind_speed_10m': 4.0
            },
            'current_units': {'temperature_2m': 'C'},
            'daily': {
                'time': ['2026-12-16'],
                'temperature_2m_mean': [25.0],
                'precipitation_sum': [0.0],
                'precipitation_probability_max': [10]
            },
            'daily_units': {}
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch('live_data.fetch_json', return_value=payload):
                first = weather('Udupi', force=True, root=directory)
                weather('Udupi', force=True, root=directory)

            archive = json.loads((Path(directory) / 'weather_observations.json').read_text())

        self.assertEqual(first['source'], 'Open-Meteo')
        self.assertEqual(len(archive), 1)
        self.assertEqual(archive[0]['district'], 'Udupi')
        self.assertEqual(archive[0]['temperature_2m'], 25.0)
        self.assertIn('not station observations', archive[0]['data_kind'])


if __name__ == '__main__':
    unittest.main()
