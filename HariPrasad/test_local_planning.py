import tempfile
import unittest
from unittest.mock import patch
from datetime import timedelta
from pathlib import Path

import pandas as pd

import app
import comparison
import live_data
from live_config import BASE, now_ist


class LocalPlanningTests(unittest.TestCase):
    def test_climate_and_local_budget(self):
        climate = app.SEASON_CLIMATE['Udupi']
        self.assertEqual(climate['Kharif']['rainfall'],2028)
        self.assertEqual(climate['Rabi']['rainfall'],334)
        budget = app.DISTRICT_BUDGETS['Udupi','Rice','Kharif']
        self.assertEqual((budget['scope'],budget['season_rows'],budget['used']),('all seasons',4,10))
        self.assertEqual((budget['yield_q'],budget['cost']),(22.38,51246.13))
        self.assertNotIn(('Udupi','Ragi','Kharif'),app.DISTRICT_BUDGETS)

    def test_archived_local_quote_beats_statewide_then_expires(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            now=now_ist()
            record=dict(commodity='Onion',state='Karnataka',market='District APMC',
                        district='Udupi',variety='Onion',min_price=1000,modal_price=1500,
                        max_price=2200,unit='INR/quintal',date=(now.date()-timedelta(days=3)).isoformat())
            elsewhere=dict(record,district='Belagavi',modal_price=1800,date=now.date().isoformat())
            rows,_=live_data.normalize_daily({'data':[elsewhere]})
            live_data.save_json(root/'daily_prices.json',dict(source='Example',source_url='example',
                                fetched_at=now.isoformat(),records=rows))
            path=root/'raw'/now.strftime('daily_%Y%m%d_%H%M%S.json')
            live_data.save_json(path,{'data':[record]})
            quote=live_data.quote('Onion','Udupi',root)
            self.assertEqual((quote['price'],quote['quote_age_days']),(1500,3))
            with patch('live_data.now_ist',return_value=now+timedelta(days=5)):
                self.assertEqual(live_data.quote('Onion','Udupi',root)['price'],1800)

    def test_district_accuracy_carries_support(self):
        rows = comparison.district_scores(pd.DataFrame({'district':['Udupi','Kolar']}),
            pd.DataFrame({'district':['Udupi','Udupi'],'crop':['Rice','Urad'],'prediction':['Rice','Rice']}))
        self.assertIsNone(rows[0]['accuracy_pct'])
        self.assertEqual((rows[1]['correct'],rows[1]['test_rows'],rows[1]['accuracy_pct']),(1,2,50))

    def test_supplements_do_not_repeat_source_or_test_year(self):
        base = pd.read_csv(BASE/'crop.csv',nrows=80)
        extra = base.iloc[[0]][pd.read_csv(BASE/'field_training_template.csv').columns].copy()
        extra['record_id']='OBS1'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'new.csv'
            def check():
                extra.to_csv(path,index=False)
                return comparison.supplemental_training(path,base,Path(folder))
            with self.assertRaises(ValueError): check()
            extra['soil_ph']=6.722
            extra['year']=base.year.max()
            with self.assertRaises(ValueError): check()
            extra['year']=base.year.min()
            self.assertEqual(check()[1]['rows'],1)
