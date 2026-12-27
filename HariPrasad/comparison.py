"""Reproducible benchmarks; evaluation artifacts are separate from active releases."""
import csv
import gzip
import hashlib
import io
import json
import pickle
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
from flask import g, jsonify, redirect, render_template, request, Response, url_for
from sklearn.compose import ColumnTransformer
from sklearn.base import clone
from sklearn.impute import SimpleImputer
from sklearn.ensemble import ExtraTreesClassifier
from boosted_models import BoostedClassifier
from rice_evaluation import rice_benchmark
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, FunctionTransformer

from live_config import BASE, DATA, MODELS, now_ist
from live_data import read_json, save_json
from training import train_market
from dataset_audit import audit_dataset, CATEGORIES, NUMBERS
from live_evaluation import original_features, snapshot_inputs, evaluate_live
from model_io import load_model

BENCHMARKS = MODELS / 'comparisons'
MODEL_NAMES = ['Logistic Regression','Random Forest','Extra Trees','XGBoost','CatBoost']
_lock = threading.Lock()
_job = {'state':'idle','message':'Ready to train and compare.'}


def temporal_splits(frame):
    years = sorted(int(y) for y in frame.year.unique())
    if len(years) < 5:
        raise ValueError('At least five labelled years are needed for chronological comparison.')
    test_year = years[-1]
    folds = [(frame[frame.year < year], frame[frame.year == year], year) for year in years[-4:-1]]
    return frame[frame.year < test_year], frame[frame.year == test_year], folds, test_year


def classifier(name):
    # Refit the original architecture for honest held-out evaluation. The saved
    # production forest's original training split is unknown; do not score its
    # training observations as an independent accuracy test.
    if name == 'Random Forest':
        original=clone(load_model(BASE/'stage1_crop_model.pkl')).set_params(n_jobs=2)
        return make_pipeline(FunctionTransformer(original_features,validate=False),
                             SimpleImputer(strategy='median',keep_empty_features=True).set_output(transform='pandas'),original)
    prep = ColumnTransformer([('category',OneHotEncoder(handle_unknown='ignore',sparse_output=False),CATEGORIES),
                              ('numeric',make_pipeline(SimpleImputer(strategy='median',keep_empty_features=True),StandardScaler()),NUMBERS)])
    models = {
        'Logistic Regression': lambda: LogisticRegression(max_iter=2000, C=1.0),
        'XGBoost': lambda: BoostedClassifier('XGBoost'),
        'CatBoost': lambda: BoostedClassifier('CatBoost'),
        'Extra Trees': lambda: ExtraTreesClassifier(n_estimators=180,max_depth=24,min_samples_leaf=2,random_state=42,n_jobs=2)
    }
    return make_pipeline(prep, models[name]())


def district_scores(development, predictions):
    counts = development.district.value_counts()
    rows = []
    for district in sorted(set(counts.index) | set(predictions.district)):
        group = predictions[predictions.district == district]
        correct = int((group.crop == group.prediction).sum())
        rows.append(dict(district=district, train_rows=int(counts.get(district, 0)),
                         test_rows=len(group), correct=correct,
                         accuracy_pct=100*correct/len(group) if len(group) else None))
    return rows


def scores(actual, predicted, labels):
    p,r,f,_ = precision_recall_fscore_support(actual,predicted,labels=labels,average='macro',zero_division=0)
    return dict(accuracy_pct=float(accuracy_score(actual,predicted)*100),
                precision_pct=float(p*100),recall_pct=float(r*100),f1_pct=float(f*100))


def supplemental_training(path, base, folder):
    """Admit reviewed field observations only to training, never scoring rows."""
    columns = ['record_id','year','crop'] + CATEGORIES + NUMBERS
    extra = pd.read_csv(path)
    if set(extra.columns)!=set(columns) or extra.empty or extra.isna().any().any():
        raise ValueError('Fill the field training template with complete, de-identified observations.')
    ids = extra.record_id.astype(str)
    if (not ids.str.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}').all()
            or ids.duplicated().any() or ids.isin(base.record_id.astype(str)).any()):
        raise ValueError('Additional records require unique, non-overlapping record IDs.')
    audited, details = audit_dataset(path, folder/'additional_training')
    if len(audited)!=len(extra) or not audited.year.isin(base.year.unique()).all() or audited.year.max()>=base.year.max():
        raise ValueError('Only distinct, valid observations from existing pre-test years are allowed.')
    for field in NUMBERS:
        if not np.isfinite(audited[field]).all():
            raise ValueError('Field measurements must be finite.')
    features = pd.concat([base,audited],ignore_index=True)[CATEGORIES+NUMBERS]
    if features.duplicated().iloc[len(base):].any():
        raise ValueError('An additional observation repeats a field input vector.')
    return audited[columns], dict(rows=len(audited),sha256=details['source_sha256'])


def train_comparison(progress=lambda message: None, destination=None, refresh_live=False, extra_training=None):
    started = time.perf_counter()
    folder = Path(destination) if destination else BENCHMARKS / (now_ist().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6])
    folder.mkdir(parents=True,exist_ok=True)
    progress('Auditing the original dataset and creating a separate cleaned evaluation copy…')
    raw, dataset_audit = audit_dataset(BASE/'crop.csv',folder)
    snapshot,refresh_status=snapshot_inputs(folder,refresh=refresh_live,progress=progress)
    development,test,folds,test_year = temporal_splits(raw)
    additional = None
    if extra_training:
        extra, additional = supplemental_training(extra_training,raw,folder)
        development = pd.concat([development,extra],ignore_index=True)
        folds = [(pd.concat([train,extra[extra.year<year]],ignore_index=True),val,year)
                 for train,val,year in folds]
    labels = sorted(raw.crop.unique().tolist())
    reports = []
    for name in MODEL_NAMES:
        start = time.perf_counter()
        validation = []
        validation_predictions = []
        for train,val,year in folds:
            progress(f'{name}: training on years before {year}; validating {year}…')
            model = classifier(name)
            model.fit(train[CATEGORIES+NUMBERS],train.crop)
            val_predicted=model.predict(val[CATEGORIES+NUMBERS])
            validation.append(dict(year=year,train_rows=len(train),validation_rows=len(val),
                                   **scores(val.crop,val_predicted,labels)))
            val_rows=val[['record_id','year','district','crop']].copy()
            val_rows['prediction']=val_predicted
            validation_predictions.append(val_rows)
        progress(f'{name}: evaluating untouched {test_year} test records…')
        model = classifier(name)
        model.fit(development[CATEGORIES+NUMBERS],development.crop)
        predicted = model.predict(test[CATEGORIES+NUMBERS])
        p,r,f,support = precision_recall_fscore_support(test.crop,predicted,labels=labels,zero_division=0)
        report = dict(name=name,**scores(test.crop,predicted,labels),
                      cv_accuracy_pct=float(np.mean([v['accuracy_pct'] for v in validation])),
                      cv_std_pct=float(np.std([v['accuracy_pct'] for v in validation])),folds=validation,
                      seconds=round(time.perf_counter()-start,2),confusion=confusion_matrix(test.crop,predicted,labels=labels).tolist(),
                      per_crop=[dict(crop=c,precision_pct=float(p[i]*100),recall_pct=float(r[i]*100),
                                     f1_pct=float(f[i]*100),support=int(support[i])) for i,c in enumerate(labels)])
        reports.append(report)
        predictions=test[['record_id','year','district','crop']].copy()
        predictions['prediction']=predicted
        report['districts']=district_scores(development,predictions)
        slug=name.lower().replace(' ','_')
        predictions.to_csv(folder/(slug+'_test_predictions.csv'),index=False)
        validation_rows=pd.concat(validation_predictions,ignore_index=True)
        if set(validation_rows.record_id) & set(predictions.record_id):
            raise ValueError('Validation and test record IDs overlap.')
        validation_rows.to_csv(folder/(slug+'_validation_predictions.csv'),index=False)
        report['metric_calculations'] = dict(
            validation='Unweighted mean of per-year validation accuracy percentages.',
            test_f1='Macro F1 computed from final held-out test predictions only.',
            validation_prediction_file=slug+'_validation_predictions.csv',
            test_prediction_file=slug+'_test_predictions.csv',
            validation_test_disjoint=True)
        with gzip.open(folder/(slug+'.pkl.gz'),'wb',compresslevel=3) as stream:
            pickle.dump(model,stream)
    selected = max(reports,key=lambda row:row['cv_accuracy_pct'])['name']
    pd.DataFrame([dict(model=m['name'],**row) for m in reports for row in m['districts']]).to_csv(
        folder/'district_scores.csv',index=False)
    crop = dict(extra_training=additional,models=reports,selected=selected,labels=labels,rows=len(raw),train_rows=len(development),
                test_rows=len(test),test_year=test_year,train_year_min=int(development.year.min()),
                train_year_max=int(development.year.max()),validation_years=[year for _,_,year in folds],
                source='Audited evaluation copy of supplied crop.csv; provenance not independently verified',live_labels=False,
                dataset_sha256=hashlib.sha256((BASE/'crop.csv').read_bytes()).hexdigest(),
                protocol='Three expanding-year validation folds select a model by mean accuracy. Final models train on all earlier years and are tested on the latest year. Missing numeric inputs are imputed inside each training fold. Random Forest uses the original bundled architecture and category encoders; other classifiers use one-hot categories. All use the same source features and split rows.',
                limitation='These scores measure agreement with supplied crop labels, not field success or guaranteed profit. Live weather and mandi prices contain no crop-success labels.')
    progress('Training monthly price model and testing it against the last-month baseline…')
    try:
        market = dict(state='ready',report=train_market(folder,root=snapshot))
        predicted = pd.read_csv(folder/'market_test_predictions.csv')
        market['predictions'] = json.loads(predicted.to_json(orient='records'))
    except ValueError as exc:
        market = dict(state='unavailable',message=str(exc),predictions=[])
    progress('Testing the original models against the isolated API snapshot…')
    live_checks=evaluate_live(snapshot,refresh_status)
    fetched = read_json(snapshot/'last_fetch.json',{})
    history_fetch = dict(ok=fetched.get('monthly_reports_ok',0),requested=fetched.get('monthly_reports_requested',0),
                         issues=len(fetched.get('errors',[])),rate_limited=any('429' in e for e in fetched.get('errors',[])))
    report = dict(run_id=folder.name,trained_at=now_ist().isoformat(),seconds=round(time.perf_counter()-started,2),history_fetch=history_fetch,
                  crop=crop,market=market,dataset_audit=dataset_audit,live_checks=live_checks,
                  original_model=dict(website_model='Original bundled crop classifier',evaluation='Fresh earlier-year fit of the original 200-tree Random Forest; production model file unchanged.',
                                      model_sha256=hashlib.sha256((BASE/'stage1_crop_model.pkl.gz').read_bytes()).hexdigest()),
                  monthly_rows=len(read_json(snapshot/'monthly_prices.json',{}).get('records',[])),
                  monthly_dataset_sha256=hashlib.sha256((snapshot/'monthly_prices.json').read_bytes()).hexdigest() if (snapshot/'monthly_prices.json').exists() else None,
                  purpose='Isolated evaluation; original website models, reference costs, yields and production API cache remain unchanged.')
    progress('Testing Rice price models against earlier years…')
    report['rice_prices'] = rice_benchmark(raw,folder)
    save_json(folder/'comparison.json',report)
    if destination is None:
        save_json(BENCHMARKS/'latest.json',dict(run_id=folder.name))
    progress('Training and evaluation completed. Graphs are ready.')
    return report


def latest_report():
    name=read_json(BENCHMARKS/'latest.json',{}).get('run_id','')
    if not name or Path(name).name != name or name in ('.','..'):
        return None
    return read_json(BENCHMARKS/name/'comparison.json')


def start_training(fetch_history=False):
    if not _lock.acquire(blocking=False):
        return False
    _job.update(state='running',message='Preparing chronological training splits…')
    def run():
        try:
            train_comparison(lambda msg:_job.update(message=msg),refresh_live=fetch_history)
            _job.update(state='complete',message='Training completed. The comparison is up to date.')
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Comparison training failed')
            _job.update(state='failed',message='Training could not finish. Previous results have been retained; review the server log.')
        finally:
            _lock.release()
    threading.Thread(target=run,daemon=True,name='comparison-training').start()
    return True


def init_comparison(app):
    @app.get('/comparison')
    def comparison_page():
        if not g.user: return redirect(url_for('login'))
        return render_template('comparison.html',report=latest_report(),job=dict(_job))

    @app.post('/comparison/train')
    def comparison_train():
        if not g.user: return redirect(url_for('login'))
        start_training(fetch_history=request.form.get('fetch_history')=='yes')
        return redirect(url_for('comparison_page'))

    @app.get('/comparison/status')
    def comparison_status():
        if not g.user: return jsonify(error='Sign in to view training status.'),401
        return jsonify(dict(_job))

    @app.get('/comparison/download')
    def comparison_download():
        if not g.user: return redirect(url_for('login'))
        report=latest_report()
        if report is None: return 'Train a comparison first.',404
        kind=request.args.get('format','json')
        artifact={'cleaned':'cleaned_crop.csv','corrections':'dataset_corrections.csv','review':'dataset_review.csv',
                  'districts':'district_scores.csv','rice':'rice_price_predictions.csv'}.get(kind)
        if kind in ('validation_predictions','test_predictions'):
            name=request.args.get('model','Random Forest')
            if name not in MODEL_NAMES: return 'Unknown model.',400
            artifact=name.lower().replace(' ','_')+'_'+kind+'.csv'
        if artifact:
            path=BENCHMARKS/report['run_id']/artifact
            if not path.exists(): return 'Run an audited comparison first.',404
            return Response(path.read_bytes(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename='+artifact})
        if kind == 'csv':
            out=io.StringIO();writer=csv.writer(out)
            writer.writerow(['model','validation_accuracy_pct','test_accuracy_pct','macro_precision_pct','macro_recall_pct','macro_f1_pct','test_year','test_rows'])
            for row in report['crop']['models']:
                writer.writerow([row['name'],row['cv_accuracy_pct'],row['accuracy_pct'],row['precision_pct'],row['recall_pct'],row['f1_pct'],report['crop']['test_year'],report['crop']['test_rows']])
            return Response(out.getvalue(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=crop-model-comparison.csv'})
        return Response(json.dumps(report,indent=2,allow_nan=False),mimetype='application/json',headers={'Content-Disposition':'attachment; filename=training-evaluation.json'})


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refresh-live',action='store_true',help='Fetch current API data into an isolated evaluation snapshot.')
    parser.add_argument('--extra-training',type=Path,help='Additional de-identified, reviewed field records for training only.')
    options=parser.parse_args()
    result=train_comparison(lambda msg:print(msg,flush=True),refresh_live=options.refresh_live,extra_training=options.extra_training)
    print(json.dumps({'run_id':result['run_id'],'models':[{k:r[k] for k in ['name','accuracy_pct','cv_accuracy_pct']} for r in result['crop']['models']],
                      'market_state':result['market']['state']},indent=2))
