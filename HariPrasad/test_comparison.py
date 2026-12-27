import copy
import json
import unittest
from unittest.mock import patch

import pandas as pd
import comparison
import test_app as helpers


class ComparisonTests(unittest.TestCase):
    setUp=helpers.CropAdvisorTests.setUp
    tearDown=helpers.CropAdvisorTests.tearDown
    token=helpers.CropAdvisorTests.token
    post=helpers.CropAdvisorTests.post
    register=helpers.CropAdvisorTests.register

    def test_routes_require_sign_in_and_training_requires_csrf(self):
        self.assertEqual(self.client.get('/comparison').status_code,302)
        self.assertEqual(self.client.get('/comparison/download').status_code,302)
        self.assertEqual(self.client.get('/comparison/status').status_code,401)
        self.register()
        self.assertEqual(self.client.post('/comparison/train').status_code,400)

    def test_empty_page_and_authenticated_job_request(self):
        self.register()
        with patch('comparison.latest_report',return_value=None):
            response=self.client.get('/comparison')
            self.assertEqual(response.status_code,200)
            self.assertIn(b'No comparison has been trained yet',response.data)
            self.assertEqual(self.client.get('/comparison/download').status_code,404)
        with patch('comparison.start_training',return_value=True) as start:
            self.assertEqual(self.post('/comparison/train',{'fetch_history':'yes'}).status_code,302)
            start.assert_called_once_with(fetch_history=True)

    def test_chronological_folds_and_test_are_disjoint(self):
        frame=pd.DataFrame({'year':[2020,2021,2022,2023,2024,2025,2026]})
        development,test,folds,last=comparison.temporal_splits(frame)
        self.assertEqual(last,2026)
        self.assertTrue(development.year.max()<test.year.min())
        self.assertEqual([y for _,_,y in folds],[2023,2024,2025])
        for train,validation,year in folds:
            self.assertLess(train.year.max(),validation.year.min())
            self.assertLess(year,last)

    def test_metrics_use_predictions_not_constants(self):
        metric=comparison.scores(['Rice','Rice','Maize','Maize'],['Rice','Maize','Maize','Maize'],['Maize','Rice'])
        self.assertEqual(metric['accuracy_pct'],75)
        self.assertAlmostEqual(metric['recall_pct'],75)
        self.assertAlmostEqual(metric['f1_pct'],73.3333333333)

    def test_concurrent_job_does_not_start_another_thread(self):
        comparison._lock.acquire()
        try:
            with patch('comparison.threading.Thread') as thread:
                self.assertFalse(comparison.start_training())
                thread.assert_not_called()
        finally:
            comparison._lock.release()

    def test_downloads_and_available_report_render(self):
        self.register()
        report=comparison.latest_report()
        if report is None:
            self.skipTest('No locally trained evaluation artifact')
        with patch('comparison.latest_report',return_value=report):
            response=self.client.get('/comparison')
            self.assertEqual(response.status_code,200)
            self.assertIn(b'comparisonData',response.data)
            exported=self.client.get('/comparison/download').get_json()
            self.assertEqual(exported['run_id'],report['run_id'])
            self.assertEqual(self.client.get('/comparison/download?format=csv').status_code,200)
        unavailable=copy.deepcopy(report)
        unavailable['market']={'state':'unavailable','message':'Need more completed months.'}
        with patch('comparison.latest_report',return_value=unavailable):
            response=self.client.get('/comparison')
            self.assertIn(b'More price history is needed',response.data)
            self.assertNotIn(b'id="marketErrors"',response.data)


if __name__=='__main__': unittest.main()
