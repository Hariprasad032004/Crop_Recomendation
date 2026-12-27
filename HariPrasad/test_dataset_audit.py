import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from dataset_audit import audit_dataset, NUMBERS
from live_config import BASE
from live_data import save_json, read_json
from live_evaluation import snapshot_inputs
from comparison import classifier


class DatasetAuditTests(unittest.TestCase):
    def audit(self,frame):
        temporary=tempfile.TemporaryDirectory(dir=BASE)
        self.addCleanup(temporary.cleanup)
        root=Path(temporary.name);source=root/'source.csv'
        frame.to_csv(source,index=False)
        before=source.read_bytes()
        cleaned,report=audit_dataset(source,root/'run')
        self.assertEqual(source.read_bytes(),before)
        return cleaned,report,root/'run'

    def test_known_names_corrected_and_duplicate_keeps_earliest_year(self):
        data=pd.read_csv(BASE/'crop.csv').head(2).copy()
        data.loc[0,'crop']=' sunflower '
        duplicate=data.iloc[[0]].copy();duplicate['record_id']='duplicate';duplicate['year']=2026
        data.loc[0,'year']=2020
        cleaned,report,folder=self.audit(pd.concat([duplicate,data],ignore_index=True))
        self.assertEqual(report['normalized_cells'],2)
        self.assertEqual(report['duplicates_removed'],1)
        self.assertEqual(len(cleaned),2)
        self.assertEqual(cleaned.loc[cleaned.crop=='Sunflower','year'].iloc[0],2020)
        self.assertTrue((folder/'dataset_corrections.csv').exists())

    def test_unknown_labels_and_impossible_measurements_are_quarantined(self):
        data=pd.read_csv(BASE/'crop.csv').head(3).copy()
        data.loc[0,'crop']='Unknown crop'
        data.loc[1,'soil_ph']=99
        cleaned,report,_=self.audit(data)
        self.assertEqual(len(cleaned),1)
        self.assertEqual(report['quarantined_rows'],2)

    def test_conflicting_labels_are_flagged_not_guessed(self):
        data=pd.read_csv(BASE/'crop.csv').head(1).copy()
        conflict=data.copy();conflict['crop']='Rice';conflict['record_id']='conflict'
        cleaned,report,_=self.audit(pd.concat([data,conflict],ignore_index=True))
        self.assertTrue(cleaned.empty)
        self.assertEqual(report['conflicting_label_rows'],2)
        self.assertEqual(report['normalized_cells'],0)

    def test_missing_numeric_values_use_training_medians_only(self):
        frame=pd.read_csv(BASE/'crop.csv').head(60).copy()
        frame.loc[0,'soil_ph']=np.nan
        cleaned,report,_=self.audit(frame)
        self.assertEqual(report['remaining_missing_numeric_cells'],1)
        model=classifier('Random Forest')
        model[-1].set_params(n_estimators=2)
        train=cleaned.iloc[:40];test=cleaned.iloc[40:].copy()
        model.fit(train,train.crop)
        stats=model[1].statistics_.copy()
        test['soil_ph']=13.9
        model.predict(test)
        np.testing.assert_array_equal(stats,model[1].statistics_)
        feature=list(model[1].feature_names_in_).index('soil_ph')
        self.assertAlmostEqual(stats[feature],train.soil_ph.median())

    def test_original_forest_configuration_is_used(self):
        model=classifier('Random Forest')[-1]
        self.assertEqual(model.n_estimators,200)
        self.assertEqual(model.min_samples_leaf,1)
        self.assertIsNone(model.max_depth)

    def test_api_refresh_writes_only_isolated_snapshot(self):
        with tempfile.TemporaryDirectory(dir=BASE) as temporary:
            root=Path(temporary);production=root/'production';run=root/'run'
            save_json(production/'daily_prices.json',{'records':[],'source':'Original'})
            before=(production/'daily_prices.json').read_bytes()
            def fresh(force,root):
                self.assertNotEqual(Path(root),production)
                save_json(Path(root)/'daily_prices.json',{'records':[],'source':'Fresh'})
            with patch('live_evaluation.DATA',production),patch('live_evaluation.refresh_daily',side_effect=fresh),patch('live_evaluation.weather',return_value={'stale':False}):
                snapshot,status=snapshot_inputs(run,refresh=True)
            self.assertEqual(status['daily'],'fresh fetch')
            self.assertEqual((production/'daily_prices.json').read_bytes(),before)
            self.assertEqual(read_json(snapshot/'daily_prices.json')['source'],'Fresh')


if __name__=='__main__': unittest.main()
