import gzip
import json
import pickle
import tempfile
import unittest
import os
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import app as advisor
import training
from live_config import now_ist
from live_data import normalize_daily, quote, review_daily_rows, save_json, monthly_records
from price_policy import sensitivity
import test_app as base_tests


class FixtureClassifier:
    def __init__(self, probabilities):
        self.classes_=np.arange(len(advisor.encoders['crop'].classes_))
        self.feature_names_in_=np.array(advisor.stage1_features)
        self.probabilities=probabilities
    def predict_proba(self, frame):
        return np.array([self.probabilities])


def distribution(**scores):
    values=np.zeros(len(advisor.encoders['crop'].classes_))
    for crop, score in scores.items():
        values[advisor.encoders['crop'].transform([crop])[0]]=score
    return values


def recommend(district='Kodagu', duration='Perennial'):
    p=advisor.DISTRICT_PROFILES[district]
    return advisor.recommend_and_rank(district,'Kharif',p['soil_type'],p['water_source'],p['agro_zone'],
        *[p[k] for k in ['soil_ph','nitrogen','phosphorus','potassium','organic_carbon','avg_temp','rainfall','humidity','irrigation_avail','elevation']],
        crop_type=duration)


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.patches=[patch('app.quote',return_value=None),patch('app.quote_issues',return_value=[]),
                      patch('app.predict_month',return_value=None),patch('training.active_folder',return_value=None)]
        for p in self.patches:p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(self.patches)])

    def test_kodagu_rejects_four_and_one_percent_crops(self):
        fake=FixtureClassifier(distribution(Coffee=.91,Coconut=.04,Arecanut=.01,Rice=.04))
        with patch('app.stage1_model',fake): result=recommend()
        self.assertEqual(list(result.crop),['Coffee'])
        self.assertAlmostEqual(result.iloc[0].suitability_score,94.8,places=1)
        self.assertEqual({r['crop'] for r in result.attrs['excluded']},{'Arecanut','Coconut'})

    def test_zero_and_low_fit_are_not_renormalized_into_eligibility(self):
        fake=FixtureClassifier(distribution(Rice=1))
        with patch('app.stage1_model',fake): result=recommend()
        self.assertTrue(result.empty)
        fake=FixtureClassifier(distribution(Coffee=.01,Rice=.99))
        with patch('app.stage1_model',fake): result=recommend()
        self.assertTrue(result.empty)

    def test_profit_weighting_and_separate_basis_and_duration(self):
        fake=FixtureClassifier(distribution(Rice=.2,Maize=.4,Onion=.25,Coffee=.15))
        def daily(crop,district):
            if crop=='Onion': return None
            return {'price':5000 if crop!='Coffee' else 25000,'price_kind':'Reported daily mandi price',
                    'price_source':'Fixture','price_basis':'Reported market prices'}
        with patch('app.stage1_model',fake),patch('app.quote',side_effect=daily):
            result=recommend('Udupi','All')
        groups=advisor.result_groups(result.to_dict('records'))
        self.assertEqual(len(groups),3)
        for group in groups:
            rows=group['results']
            self.assertEqual(len({r['crop_type'] for r in rows}),1)
            self.assertEqual(len({r['price_basis'] for r in rows}),1)
            self.assertEqual([r['net_profit'] for r in rows],sorted([r['net_profit'] for r in rows]))
        annual=next(g for g in groups if g['duration']=='Annual' and g['basis']=='Reported market prices')
        self.assertEqual(annual['results'][0]['crop'],'Rice')
        self.assertEqual(max(annual['results'],key=lambda r:r['ranking_score'])['crop'],'Maize')

    def test_low_profit_is_flagged_not_inflated_and_displayed_math_agrees(self):
        ref={'expected_yield_quintal_per_ha':10,'cost_of_cultivation_per_ha':10000,'transport_cost_per_quintal':100}
        result=advisor.calculate_profitability(ref,1131.4)
        self.assertEqual(result['net_profit'],314)
        result.update(crop='Rice',crop_type='Annual',price_basis='Bundled model estimates')
        row=advisor.result_groups([result])[0]['results'][0]
        self.assertTrue(row['near_break_even'])
        self.assertEqual(row['break_even_price'],1100)
        self.assertEqual(row['net_profit'],314)
        ref['expected_yield_quintal_per_ha']=23.892
        result=advisor.calculate_profitability(ref,2113.55467)
        self.assertEqual(result['gross_revenue'],round(result['predicted_price']*result['expected_yield'],2))
        self.assertEqual(result['net_profit'],round(result['gross_revenue']-result['total_cost'],2))

    def test_saved_group_sort_does_not_mutate_snapshot(self):
        records=[dict(crop='Maize',crop_type='Annual',price_basis='Model',net_profit=2000,total_cost=50000,expected_yield=10),
                 dict(crop='Rice',crop_type='Annual',price_basis='Model',net_profit=314,total_cost=50000,expected_yield=10)]
        group=advisor.result_groups(records)[0]
        self.assertEqual([row['crop'] for row in group['results']],['Rice','Maize'])
        self.assertEqual(records[0]['crop'],'Maize')
        self.assertNotIn('near_break_even',records[0])

    def test_loss_stays_visible_for_review_and_invalid_prices_are_excluded(self):
        fake=FixtureClassifier(distribution(Coffee=1))
        with patch('app.stage1_model',fake),patch.object(advisor.stage2_model,'predict',return_value=[5000]):
            result=recommend()
        self.assertEqual(list(result.crop),['Coffee'])
        self.assertLess(result.iloc[0].net_profit,0)
        self.assertTrue(result.iloc[0].financial_review)
        self.assertTrue(advisor.result_groups(result.to_dict('records'))[0]['review_required'])
        with patch('app.stage1_model',fake),patch.object(advisor.stage2_model,'predict',return_value=[999999]):
            result=recommend()
        self.assertTrue(result.empty)
        self.assertIn('No usable price',result.attrs['excluded'][-1]['reason'])

    def test_current_year_reaches_price_model(self):
        captured=[]
        def predict(frame):captured.append(int(frame.iloc[0]['year']));return [25000]
        with patch('app.now_ist',return_value=datetime(2027,1,1,tzinfo=timezone.utc)),patch.object(advisor.stage2_model,'predict',side_effect=predict):
            result=recommend()
        self.assertEqual(captured,[2027])
        self.assertIn('(2027)',result.iloc[0].price_kind)
        self.assertTrue(any('exceeds' in note for note in result.iloc[0].price_warnings))

    def test_transport_and_joint_sensitivity(self):
        ref={'expected_yield_quintal_per_ha':10,'cost_of_cultivation_per_ha':10000,'transport_cost_per_quintal':100}
        result=advisor.calculate_profitability(ref,2000)
        self.assertEqual(result['transport_cost'],1000)
        self.assertEqual(result['total_cost'],11000)
        self.assertEqual(result['net_profit'],9000)
        self.assertEqual(result['benefit_cost_ratio'],1.818)
        self.assertEqual(result['profit_low'],2000)
        self.assertEqual(result['profit_high'],17600)


class PriceTests(unittest.TestCase):
    def row(self,**overrides):
        return dict(date=now_ist().date().isoformat(),state='Karnataka',district='Kodagu',market='Test market',
                    commodity='Arecanut',variety='Chali',grade='FAQ',unit='INR/quintal',min_price=20000,
                    modal_price=25000,max_price=30000,**overrides)

    def normalize(self,**overrides):
        row=self.row();row.update(overrides)
        return normalize_daily({'records':[row]})[0][0]

    def test_mass_units_convert_but_nut_counts_do_not(self):
        row=self.normalize(unit='INR/kg',min_price=200,modal_price=250,max_price=300)
        self.assertEqual(row['modal_price'],25000)
        self.assertTrue(row['quality']['eligible'])
        row=self.normalize(unit='INR/1000 nuts',commodity='Coconut',variety='Without Husk',min_price=15000,modal_price=20000,max_price=25000)
        self.assertFalse(row['quality']['eligible'])
        self.assertNotEqual(row['unit'],'INR/quintal')

    def test_husk_low_arecanut_and_high_coconut_excluded(self):
        for variety in ['Arecanut-Husk','Hannadike']:
            row=self.normalize(variety=variety,min_price=4500,modal_price=4500,max_price=4500)
            self.assertFalse(row['quality']['eligible'])
        row=self.normalize(commodity='Coconut',variety='Without Husk',min_price=20000,modal_price=20000,max_price=20000)
        self.assertFalse(row['quality']['eligible'])
        row=self.normalize(commodity='Coconut',variety='Without Husk',min_price=4000,modal_price=5000,max_price=6000)
        self.assertTrue(row['quality']['eligible'])

    def test_legacy_cache_does_not_bypass_product_rules(self):
        row=self.normalize();row.pop('unit_origin');row['quality']={'eligible':True}
        self.assertFalse(review_daily_rows([row])[0]['quality']['eligible'])

    def test_varieties_and_grades_are_not_mixed(self):
        rows=[self.normalize(variety='Chali'),self.normalize(variety='Chali'),self.normalize(variety='Rashi',min_price=45000,modal_price=50000,max_price=55000)]
        with tempfile.TemporaryDirectory() as folder:
            save_json(Path(folder)/'daily_prices.json',{'records':rows,'source':'Fixture','source_url':'https://example.test','fetched_at':now_ist().isoformat()})
            result=quote('Arecanut','Kodagu',root=folder)
        self.assertEqual(result['price'],25000)
        self.assertEqual(result['price_variety'],'Chali')
        self.assertEqual(result['quote_count'],2)

    def test_unknown_explicit_unit_overrides_provider_default(self):
        row=self.row();row['unit']='per bag'
        rows,_=normalize_daily({'records':[row]},provider_unit='INR/quintal')
        self.assertFalse(rows[0]['quality']['eligible'])

    def test_monthly_ambiguous_products_not_ingested(self):
        report={'crop':'Coconut','source':'Fixture','fetched_at':now_ist().isoformat(),
                'payload':{'rows':[{'district':'Kodagu','prices_November_2026':20000}]}}
        self.assertEqual(monthly_records(report),[])


class ReleaseTests(unittest.TestCase):
    def test_release_switch_changes_classifier_and_invalid_release_falls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            models=Path(folder)
            for name,crop in [('first','Coffee'),('second','Arecanut')]:
                run=models/name;run.mkdir()
                save_json(run/'manifest.json',{'run_id':name})
                with gzip.open(run/'crop_model.pkl.gz','wb') as stream:pickle.dump(FixtureClassifier(distribution(**{crop:1})),stream)
                with gzip.open(run/'market_model.pkl.gz','wb') as stream:pickle.dump({'features':training.FEATURES,'selected':'last_month_baseline','known_pairs':[]},stream)
            with patch('training.MODELS',models),patch('app.quote',return_value=None),patch('app.quote_issues',return_value=[]):
                save_json(models/'active.json',{'run_id':'first'})
                self.assertIn('first',training.crop_classifier(advisor.stage1_model)[1])
                original=recommend().to_dict('records')
                save_json(models/'active.json',{'run_id':'second'})
                result=recommend()
                self.assertIn('second',training.crop_classifier(advisor.stage1_model)[1])
                self.assertEqual(result.to_dict('records'),original)
                self.assertEqual(result.iloc[0].crop_model_source,'Bundled crop classifier')
                bad=models/'bad';bad.mkdir();save_json(bad/'manifest.json',{'run_id':'bad'})
                save_json(models/'active.json',{'run_id':'bad'})
                result=recommend()
                self.assertEqual(list(result.crop),['Coffee'])
                self.assertIsNone(result.attrs['model_warning'])
                self.assertIsNotNone(training.crop_classifier(advisor.stage1_model)[2])


class ReportTests(unittest.TestCase):
    setUp=base_tests.CropAdvisorTests.setUp
    tearDown=base_tests.CropAdvisorTests.tearDown
    token=base_tests.CropAdvisorTests.token
    post=base_tests.CropAdvisorTests.post
    register=base_tests.CropAdvisorTests.register
    field=base_tests.CropAdvisorTests.field
    def test_saved_reports_are_owner_scoped_and_immutable(self):
        self.register()
        with patch('app.refresh_daily'):
            response=self.post('/predict',self.field())
        self.assertEqual(response.status_code,200)
        from auth import get_db
        with advisor.app.app_context():report_id=get_db().execute('SELECT id FROM reports ORDER BY id DESC').fetchone()[0]
        with patch('app.recommend_and_rank',side_effect=AssertionError('must not recompute')):
            self.assertEqual(self.client.get(f'/reports/{report_id}').status_code,200)
        self.post('/logout')
        self.post('/register',{'name':'Another Owner','email':'another@example.com','password':'Strong harvest 2026','confirm_password':'Strong harvest 2026'})
        self.assertEqual(self.client.get(f'/reports/{report_id}').status_code,404)
        self.assertNotIn(f'/reports/{report_id}'.encode(),self.client.get('/reports').data)

    def test_mismatched_profile_warns_without_replacing_measured_inputs(self):
        self.register()
        with patch('app.refresh_daily'):
            response=self.post('/predict',{**self.field(),'soil_type':'Black Clay','agro_zone':'Hilly'})
        self.assertEqual(response.status_code,200)
        self.assertIn(b'Selected soil type differs',response.data)
        self.assertIn(b'Selected agro-climatic zone differs',response.data)

    def test_reset_token_single_use_hashed_and_existing_sessions_revoked(self):
        self.register()
        runner=advisor.app.test_cli_runner()
        result=runner.invoke(args=['issue-reset','farmer@example.com'])
        self.assertEqual(result.exit_code,0)
        token=result.output.strip().split('#')[-1]
        from auth import get_db
        with advisor.app.app_context():
            stored=get_db().execute('SELECT token_hash FROM password_resets').fetchone()[0]
        self.assertNotEqual(stored,token)
        self.assertEqual(stored,hashlib.sha256(token.encode()).hexdigest())
        reset_client=advisor.app.test_client()
        reset_client.get('/reset-password')
        with reset_client.session_transaction() as s:csrf=s['csrf_token']
        payload={'reset_token':token,'password':'New secure harvest 2027','confirm_password':'New secure harvest 2027','csrf_token':csrf}
        self.assertEqual(reset_client.post('/reset-password',data=payload).status_code,200)
        self.assertEqual(self.client.get('/reports').status_code,302)
        reset_client.get('/reset-password')
        with reset_client.session_transaction() as s:payload['csrf_token']=s['csrf_token']
        self.assertEqual(reset_client.post('/reset-password',data=payload).status_code,400)
        self.assertEqual(self.post('/login',{'email':'farmer@example.com','password':'Strong harvest 2026'}).status_code,401)
        self.assertEqual(self.post('/login',{'email':'farmer@example.com','password':'New secure harvest 2027'}).status_code,302)

    def test_expired_reset_and_missing_csrf_rejected(self):
        self.register()
        issued=advisor.app.test_cli_runner().invoke(args=['issue-reset','farmer@example.com'])
        token=issued.output.strip().split('#')[-1]
        from auth import get_db
        with advisor.app.app_context():
            db=get_db();db.execute('UPDATE password_resets SET expires_at=0');db.commit()
        data={'reset_token':token,'password':'New secure harvest 2027','confirm_password':'New secure harvest 2027'}
        self.assertEqual(self.client.post('/reset-password',data=data).status_code,400)
        self.assertEqual(self.post('/reset-password',data).status_code,400)


class DeploymentTests(unittest.TestCase):
    def test_production_rejects_missing_https_settings(self):
        from serve import production_config
        with patch.dict(os.environ,{},clear=True):
            with self.assertRaises(ValueError):production_config()
        with patch.dict(os.environ,{'SECRET_KEY':'x'*40,'COOKIE_SECURE':'1','PUBLIC_BASE_URL':'https://crop.example.test'},clear=True):
            self.assertEqual(production_config(),'crop.example.test')

    def test_compression_is_lossless_and_loader_works_without_original(self):
        from compress_models import compress
        from model_io import load_model
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'model.pkl'
            path.write_bytes(pickle.dumps({'coefficients':[1,2,3]}))
            zipped=compress(path)
            self.assertEqual(gzip.decompress(zipped.read_bytes()),path.read_bytes())
            path.unlink()
            self.assertEqual(load_model(path),{'coefficients':[1,2,3]})


if __name__=='__main__': unittest.main()
