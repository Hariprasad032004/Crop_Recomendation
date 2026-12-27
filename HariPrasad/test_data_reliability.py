"""Regression checks for feed accounting, rate limits and resumable history."""
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError

import live_data as live
import pipeline
from live_config import now_ist


class FeedReliabilityTests(unittest.TestCase):
    def row(self, **changes):
        return dict(dict(state='Karnataka',district='Belgaum',commodity='Onion',
                         arrival_date=now_ist().date().isoformat(),market='Test',variety='Local',
                         min_price=1000,modal_price=1500,max_price=2000,unit='INR/quintal'),**changes)

    def test_every_raw_row_is_accounted_for(self):
        raw={'records':[self.row(),self.row(),self.row(commodity='Unknown'),
                        self.row(district='Unknown'),self.row(state='Kerala'),
                        self.row(arrival_date='bad'),self.row(modal_price=3000),
                        self.row(arrival_date=(now_ist().date()-timedelta(days=10)).isoformat()),None]}
        audit={}
        rows,dropped=live.normalize_daily(raw,diagnostics=audit)
        self.assertEqual(len(rows),2)
        self.assertEqual(len(raw['records']),len(rows)+dropped)
        self.assertEqual(audit['eligible_record_count'],1)
        self.assertEqual(audit['drop_reasons']['duplicate'],1)
        self.assertEqual(audit['unmatched_districts'],{'Unknown':1})
        self.assertEqual(rows[0]['district'],'Belagavi')

    def test_zero_matches_preserve_cache_and_archive_diagnostics(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'daily_prices.json'
            live.save_json(path,{'records':['existing']})
            with patch('live_data.fetch_json',return_value={'records':[self.row(commodity='Unknown')]}):
                result=live.refresh_daily(force=True,root=folder)
                self.assertEqual(result['refresh_status'],'no_matches')
            self.assertEqual(live.read_json(path),{'records':['existing']})
            self.assertEqual(live.read_json(Path(folder)/'daily_diagnostics.json')['raw_record_count'],1)
            self.assertEqual(len(list((Path(folder)/'raw').glob('daily_*.json'))),1)

    def test_keyed_provider_and_no_credential_in_saved_metadata(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict('os.environ',{'DATA_GOV_IN_API_KEY':'fixture-key'}):
            with patch('live_data.fetch_json',return_value={'records':[self.row()], 'total':1}) as fetch:
                result=live.refresh_daily(force=True,root=folder)
            self.assertIn('api.data.gov.in/resource/',fetch.call_args.args[0])
            self.assertIn('api-key=fixture-key',fetch.call_args.args[0])
            self.assertTrue(result['diagnostics']['keyed_provider'])
            self.assertNotIn('fixture-key',json.dumps(result))

    def test_unsupported_crop_is_display_only_and_keeps_the_previous_dates(self):
        with tempfile.TemporaryDirectory() as folder, patch('live_data.configured_api_key',return_value=''):
            record=self.row(commodity='Foxtail Millet(Navane)',district='Koppal')
            old=self.row(arrival_date=(now_ist().date()-timedelta(days=1)).isoformat())
            with patch('live_data.fetch_json',side_effect=[{'data':[old]},{'data':[record]}]) as fetch:
                previous=live.refresh_daily(True,folder)
                latest=live.refresh_daily(True,folder)
                live.refresh_daily(False,folder)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(latest['fetched_at'],previous['fetched_at'])
            self.assertEqual(latest['refresh_status'],'no_matches')
            self.assertEqual(live.quote('Onion','Udupi',folder)['quote_age_days'],1)
            self.assertIsNone(live.quote('Ragi','Udupi',folder))
            audit=live.read_json(Path(folder)/'daily_diagnostics.json')
            self.assertEqual(audit['other_quotes'][0]['district'],'Koppal')

    def test_no_eligible_or_invalid_feed_preserves_prices(self):
        with tempfile.TemporaryDirectory() as folder, patch('live_data.configured_api_key',return_value=''):
            with patch('live_data.fetch_json',side_effect=[{'data':[self.row()]},
                    {'data':[self.row(commodity='Rice')]},{'error':'service temporarily unavailable'}]):
                live.refresh_daily(True,folder)
                self.assertEqual(live.refresh_daily(True,folder)['refresh_status'],'no_eligible')
                with self.assertRaises(live.DataUnavailable):
                    live.refresh_daily(True,folder)
            self.assertEqual(live.quote('Onion','Belagavi',folder)['price'],1500)
            self.assertIn('failed',live.data_warnings('Udupi',folder)[0])

    def test_agmarknet_arecanut_and_paddy_are_screened_separately(self):
        records=[self.row(commodity='Arecanut',variety='Hale Chali',unit=None,
                   min_price=35000,modal_price=43500,max_price=44500),
                 self.row(commodity='Coconut',variety='Without Husk',unit=None),
                 self.row(commodity='Paddy(Dhan)(Common)'),self.row(commodity='Paddy(Common)')]
        audit={}
        raw={'data':records,'meta':{'source':{'url':live.AGMARKNET_RESOURCE},'note':'Rupees a quintal'}}
        rows,_=live.normalize_daily(raw,diagnostics=audit)
        self.assertTrue(rows[0]['quality']['eligible'])
        self.assertFalse(rows[1]['quality']['eligible'])
        self.assertEqual(audit['drop_reasons']['unverified_paddy_yield_mapping'],2)
        records[0]['unit']='per bag'
        self.assertFalse(live.normalize_daily(raw)[0][0]['quality']['eligible'])

    def test_retry_after_and_backoff(self):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"rows": []}'
        limited=HTTPError('https://example.test',429,'limited',{'Retry-After':'7'},None)
        with patch('live_data.urlopen',side_effect=[limited,response]),patch('live_data.time.sleep') as sleep:
            self.assertEqual(live.fetch_json('https://example.test'),{'rows':[]})
        sleep.assert_called_once_with(7.0)

    def test_long_retry_after_does_not_retry_early(self):
        limited=HTTPError('https://example.test',429,'limited',{'Retry-After':'3600'},None)
        with patch('live_data.urlopen',side_effect=limited) as fetch,patch('live_data.time.sleep') as sleep:
            with self.assertRaises(live.DataUnavailable): live.fetch_json('https://example.test')
        self.assertEqual(fetch.call_count,1)
        sleep.assert_not_called()

    def test_resume_fetches_only_missing_completed_reports(self):
        year,month=live.month_back(now_ist().year,now_ist().month,2)
        tasks=[('Onion',year,month),('Tomato',year,month)]
        with tempfile.TemporaryDirectory() as folder:
            raw={'rows':[]}
            with patch('live_data.fetch_json',side_effect=[raw,live.DataUnavailable('HTTP 429')]):
                first=pipeline.fetch_all(root=folder,tasks=tasks,include_live=False,request_delay=0,progress=lambda _:None)
            self.assertEqual(first['monthly_reports_ok'],1)
            with patch('live_data.fetch_json',return_value=raw) as fetch:
                second=pipeline.fetch_all(root=folder,tasks=tasks,include_live=False,request_delay=0,progress=lambda _:None)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(second['monthly_reports_missing'],0)
            self.assertEqual(second['monthly_reports_ok'],2)

    def test_repeated_failures_leave_pending_tasks_and_old_rows(self):
        old={'crop':'Onion','district':'Belagavi','period':'2025-01','price':1500}
        tasks=[('Onion',2025,m) for m in range(1,6)]
        with tempfile.TemporaryDirectory() as folder:
            live.save_json(Path(folder)/'monthly_prices.json',{'records':[old]})
            with patch('pipeline.fetch_month',side_effect=live.DataUnavailable('HTTP 429')) as fetch:
                result=pipeline.fetch_all(root=folder,tasks=tasks,include_live=False,request_delay=0,progress=lambda _:None)
            self.assertEqual(fetch.call_count,3)
            self.assertEqual([t['status'] for t in result['tasks']],['failed']*3+['pending']*2)
            self.assertEqual(live.read_json(Path(folder)/'monthly_prices.json')['records'],[old])


if __name__=='__main__': unittest.main()
