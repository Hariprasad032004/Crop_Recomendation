"""Recompute evaluation metrics from saved predictions, without fitting models."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from comparison import BENCHMARKS, latest_report, scores
from live_data import read_json, save_json


def verify(folder):
    folder=Path(folder)
    report=read_json(folder/'comparison.json')
    crop=report['crop']; checks=[]
    for model in crop['models']:
        slug=model['name'].lower().replace(' ','_')
        test=pd.read_csv(folder/(slug+'_test_predictions.csv'))
        if set(test.year)!={crop['test_year']} or len(test)!=crop['test_rows']:
            raise ValueError('Test-year membership or row count does not match the report.')
        calculated=scores(test.crop,test.prediction,crop['labels'])
        for metric in ['accuracy_pct','precision_pct','recall_pct','f1_pct']:
            if not math.isclose(calculated[metric],model[metric],abs_tol=1e-9):
                raise ValueError(f'{model["name"]}: test {metric} does not reproduce.')
        if 'districts' in model:
            if sum(d['test_rows'] for d in model['districts']) != len(test):
                raise ValueError('District coverage mismatch.')
            for d in model['districts']:
                rows = test[test.district==d['district']]
                correct = sum(rows.crop==rows.prediction)
                if (len(rows)!=d['test_rows'] or correct!=d['correct'] or
                    d['accuracy_pct']!=(100*correct/len(rows) if len(rows) else None)):
                    raise ValueError('District accuracy mismatch.')
        folds=model['folds']
        val_path=folder/(slug+'_validation_predictions.csv')
        evidence='Stored fold scores only; historical validation prediction file unavailable.'
        if val_path.exists():
            val=pd.read_csv(val_path)
            if set(val.record_id) & set(test.record_id) or val.year.max()>=test.year.min():
                raise ValueError('Validation and test observations overlap.')
            if set(val.year)!={fold['year'] for fold in folds}:
                raise ValueError('Validation years do not match the report.')
            for fold in folds:
                rows=val[val.year==fold['year']]
                if len(rows)!=fold['validation_rows']:
                    raise ValueError('Validation row count does not match the report.')
                value=scores(rows.crop,rows.prediction,crop['labels'])['accuracy_pct']
                if not math.isclose(value,fold['accuracy_pct'],abs_tol=1e-9):
                    raise ValueError('Validation accuracy does not reproduce from predictions.')
            evidence='Recomputed from separate validation and test prediction CSVs; record IDs and years are disjoint.'
        mean=float(np.mean([f['accuracy_pct'] for f in folds]))
        if not math.isclose(mean,model['cv_accuracy_pct'],abs_tol=1e-9):
            raise ValueError('Validation mean does not reproduce from fold scores.')
        checks.append(dict(model=model['name'],validation_accuracy_pct=mean,
                           test_macro_f1_pct=calculated['f1_pct'],evidence=evidence))
    if report.get('rice_prices'):
        observations=pd.read_csv(folder/'rice_price_predictions.csv')
        prices=report['rice_prices']
        for method in prices['models']:
            errors=(observations[method['name']]-observations.market_price_per_quintal).abs()
            annual=errors.groupby(observations.year).mean()
            if (not math.isclose(annual.loc[prices['test_year']],method['test_mae']) or
                not math.isclose(annual.loc[crop['validation_years']].mean(),method['validation_mae'])):
                raise ValueError('Rice price error does not reproduce.')
    result=dict(run_id=report['run_id'],passed=True,checks=checks)
    save_json(folder/'metric_verification.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder',type=Path)
    args=parser.parse_args()
    if args.folder is None:
        report=latest_report()
        if report is None: parser.error('No completed comparison is available.')
        args.folder=BENCHMARKS/report['run_id']
    print(json.dumps(verify(args.folder),indent=2))
