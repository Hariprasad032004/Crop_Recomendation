import unittest
from unittest.mock import patch

import app as advisor
from test_correctness import recommend
import test_app as helpers


class DistrictVisibilityTests(unittest.TestCase):
    def test_udupi_rice_is_visible_with_fallback_in_every_season(self):
        p=advisor.DISTRICT_PROFILES['Udupi']
        with patch('app.quote',return_value=None),patch('app.predict_month',return_value=None):
            for season in advisor.SEASONS:
                for duration in ['Annual','All']:
                    result=advisor.recommend_and_rank('Udupi',season,p['soil_type'],p['water_source'],p['agro_zone'],
                        *[p[k] for k in ['soil_ph','nitrogen','phosphorus','potassium','organic_carbon','avg_temp','rainfall','humidity','irrigation_avail','elevation']],crop_type=duration)
                    rice=result[result.crop=='Rice'].iloc[0]
                    self.assertGreaterEqual(rice.raw_fit_score,5)
                    self.assertEqual(bool(rice.financial_review),rice.net_profit<=0)
                    self.assertTrue(any(r['crop']=='Rice' for r in result.attrs['field_fit']))

    def test_market_price_changes_economics_not_rice_fit(self):
        with patch('app.quote',return_value=None),patch('app.predict_month',return_value=None):
            low=recommend('Udupi','Annual')
        with patch('app.quote',return_value={'price':5000,'price_kind':'Reported daily mandi price','price_source':'Fixture'}):
            high=recommend('Udupi','Annual')
        a=low[low.crop=='Rice'].iloc[0];b=high[high.crop=='Rice'].iloc[0]
        self.assertEqual(a.raw_fit_score,b.raw_fit_score)
        self.assertTrue(a.financial_review)
        self.assertFalse(b.financial_review)

    def test_financial_review_is_separate_from_positive_profit_groups(self):
        records=[dict(crop='Rice',crop_type='Annual',price_basis='Model',net_profit=-100,total_cost=200,expected_yield=2),
                 dict(crop='Maize',crop_type='Annual',price_basis='Model',net_profit=200,total_cost=200,expected_yield=2)]
        groups=advisor.result_groups(records)
        self.assertEqual(len(groups),2)
        self.assertFalse(groups[0]['review_required'])
        self.assertTrue(groups[1]['review_required'])
        self.assertEqual(groups[1]['results'][0]['crop'],'Rice')


class DistrictPageTests(unittest.TestCase):
    setUp=helpers.CropAdvisorTests.setUp
    tearDown=helpers.CropAdvisorTests.tearDown
    token=helpers.CropAdvisorTests.token
    post=helpers.CropAdvisorTests.post
    register=helpers.CropAdvisorTests.register
    field=helpers.CropAdvisorTests.field

    def test_udupi_page_discloses_loss_without_hiding_rice(self):
        self.register()
        with patch('app.refresh_daily'),patch('app.quote',return_value=None),patch('app.predict_month',return_value=None):
            response=self.post('/predict',self.field('Udupi','Annual'))
        self.assertEqual(response.status_code,200)
        self.assertIn(b'data-crop="Rice"',response.data)
        self.assertIn(b'Estimated loss',response.data)
        self.assertIn(b'field-fit shortlist',response.data)
        self.assertIn(b'Price/cost review needed',response.data)
