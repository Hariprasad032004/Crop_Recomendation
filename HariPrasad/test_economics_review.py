import unittest
from unittest.mock import patch

import app as advisor
from msp import BENCHMARKS, comparison
from test_correctness import recommend, FixtureClassifier, distribution
from live_data import normalize_daily, monthly_records
from live_config import now_ist


class EconomicsReviewTests(unittest.TestCase):
    def test_rice_market_products_require_verified_yield_basis(self):
        rows,_=normalize_daily({'records':[dict(commodity='Rice',state='Karnataka',district='Udupi',
            date=now_ist().date().isoformat(),unit='INR/quintal',variety='Sona',
            min_price=4000,modal_price=5000,max_price=6000)]})
        self.assertFalse(rows[0]['quality']['eligible'])
        self.assertIn('paddy or milled rice',' '.join(rows[0]['quality']['issues']))
        self.assertEqual(monthly_records(dict(crop='Rice',source='Fixture',fetched_at=now_ist().isoformat(),
            payload={'rows':[{'district':'Udupi','prices_November_2026':5000}]})),[])

    def test_paddy_scenario_is_conditional_and_does_not_replace_model_price(self):
        ref=advisor.crop_reference.set_index('crop').loc['Rice']
        model=advisor.calculate_profitability(ref,2051.85)
        msp=comparison('Rice',2051.85,model['expected_yield'],model['total_cost'])
        self.assertAlmostEqual(model['net_profit'],-844.01)
        self.assertAlmostEqual(msp['conditional_net_per_ha'],8452.78)
        self.assertFalse(msp['product_verified'])
        self.assertIn('UNVERIFIED',msp['note'])
        self.assertEqual(model['predicted_price'],2051.85)

    def test_non_msp_crops_do_not_get_dataset_placeholder_msp(self):
        for crop in ['Onion','Tomato','Coconut','Coffee','Arecanut','Sugarcane','Horse Gram','Potato']:
            self.assertFalse(comparison(crop,5003.23,10,1000)['available'])
        self.assertEqual(BENCHMARKS['Cotton'][1],8267)
        self.assertEqual(BENCHMARKS['Maize'][1],2410)

    def test_onion_unit_arithmetic_high_return_flag_and_scope(self):
        fake=FixtureClassifier(distribution(Onion=1))
        with patch('app.stage1_model',fake),patch('app.quote',return_value=None),patch('app.quote_issues',return_value=[]),patch('app.predict_month',return_value=None):
            row=recommend('Belagavi','Annual').iloc[0]
        self.assertAlmostEqual(row.expected_yield/10,13.214)
        self.assertAlmostEqual(row.cultivation_cost,74238.88)
        self.assertAlmostEqual(row.net_profit,round(row.predicted_price*row.expected_yield,2)-row.total_cost)
        self.assertTrue(row.high_return_review)
        self.assertEqual(row.price_confidence,'Low confidence')
        self.assertIn('Statewide',row.economics_scope)
        self.assertFalse(row.msp_comparison['available'])


if __name__=='__main__': unittest.main()
