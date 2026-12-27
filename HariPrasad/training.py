"""Chronological evaluation and versioned, atomic model releases."""
import hashlib
import json
import os
import pickle
import time
import uuid
import gzip
import logging
import threading
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error, root_mean_squared_error, r2_score, top_k_accuracy_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

from live_config import BASE, DATA, MODELS, now_ist
from live_data import read_json, save_json
from price_policy import price_problem, STRICT_PRODUCTS, UNVERIFIED_YIELD_PRODUCTS

NUMERIC=['last_price','lag_2','lag_3','rolling_3','month_sin','month_cos']
FEATURES=['crop','district']+NUMERIC

def market_samples(records, today=None):
    """Month t input -> month t+1 target. No future target price enters X."""
    today=today or now_ist().strftime('%Y-%m')
    frame=pd.DataFrame(records)
    if frame.empty: raise ValueError('Fetch monthly prices before training.')
    frame=frame[frame.period<today].copy()  # Never fit on an unfinished month.
    frame=frame[frame.apply(lambda row: row['crop'] not in STRICT_PRODUCTS | UNVERIFIED_YIELD_PRODUCTS and not price_problem(row['crop'],row['price']),axis=1)]
    frame=frame.sort_values('fetched_at').drop_duplicates(['crop','district','period'],keep='last')
    rows=[]
    for (crop,district),group in frame.groupby(['crop','district']):
        series=group.set_index('period').price.to_dict()
        for period,price in series.items():
            target=pd.Period(period,freq='M')
            past=[series.get(str(target-i)) for i in (1,2,3)]
            if any(v is None or not np.isfinite(v) or v<=0 for v in past): continue
            rows.append({'crop':crop,'district':district,'period':period,'last_price':past[0],
                         'lag_2':past[1],'lag_3':past[2],'rolling_3':float(np.mean(past)),
                         'month_sin':float(np.sin(2*np.pi*target.month/12)),
                         'month_cos':float(np.cos(2*np.pi*target.month/12)),'target':price})
    return pd.DataFrame(rows)

def regression_metrics(y,p):
    return {'mae_inr_quintal':float(mean_absolute_error(y,p)),
            'rmse_inr_quintal':float(root_mean_squared_error(y,p)),
            'mape_pct':float(np.mean(np.abs((np.asarray(y)-np.asarray(p))/np.asarray(y)))*100),
            'r2':float(r2_score(y,p))}

def train_market(run_dir, root=DATA):
    data=read_json(Path(root)/'monthly_prices.json',{})
    frame=market_samples(data.get('records',[]))
    if frame.empty or len(frame)<150: raise ValueError('At least 150 valid consecutive-month training examples are required.')
    periods=sorted(frame.period.unique())
    if len(periods)<10: raise ValueError('At least ten target months are required for time-based evaluation.')
    # Validation selects model; a separate later test remains untouched during selection.
    validation_periods=periods[-6:-3]; test_periods=periods[-3:]
    train=frame[frame.period<validation_periods[0]]
    val=frame[frame.period.isin(validation_periods)]
    test=frame[frame.period.isin(test_periods)]
    if min(len(train),len(val),len(test))<30: raise ValueError('Insufficient records in a chronological split.')
    def new_model():
        preprocess=ColumnTransformer([('category',OneHotEncoder(handle_unknown='ignore',sparse_output=False),['crop','district']),('numeric','passthrough',NUMERIC)])
        return make_pipeline(preprocess,RandomForestRegressor(n_estimators=180,min_samples_leaf=3,max_depth=20,random_state=42,n_jobs=2))
    model=new_model(); started=time.perf_counter(); model.fit(train[FEATURES],train.target)
    val_rf=regression_metrics(val.target,model.predict(val[FEATURES]));val_base=regression_metrics(val.target,val.last_price)
    selected='random_forest' if val_rf['mae_inr_quintal']<val_base['mae_inr_quintal'] else 'last_month_baseline'
    development=frame[frame.period<test_periods[0]]
    evaluated=new_model(); evaluated.fit(development[FEATURES],development.target)
    test_rf=regression_metrics(test.target,evaluated.predict(test[FEATURES]));test_base=regression_metrics(test.target,test.last_price)
    predictions=evaluated.predict(test[FEATURES]) if selected=='random_forest' else test.last_price.to_numpy()
    test_predictions=test[['crop','district','period','target','last_price']].copy();test_predictions['prediction']=predictions
    test_predictions.to_csv(run_dir/'market_test_predictions.csv',index=False)
    frame[['crop','district','period']].assign(split=np.where(frame.period.isin(test_periods),'test',np.where(frame.period.isin(validation_periods),'validation','train'))).to_csv(run_dir/'market_split.csv',index=False)
    # Fit production RF on all complete months only after reporting the held-out experiment.
    production=new_model();production.fit(frame[FEATURES],frame.target)
    bundle={'model':production,'selected':selected,'features':FEATURES,'training_period_max':max(periods),
            'known_pairs':sorted(set(zip(frame.crop,frame.district))),'trained_at':now_ist().isoformat()}
    with gzip.open(run_dir/'market_model.pkl.gz','wb',compresslevel=3) as stream: pickle.dump(bundle,stream)
    report={'model':'RandomForestRegressor vs last-month persistence','selected':selected,
            'target':'Next calendar month district wholesale average, INR/quintal',
            'source':'Official Agmarknet monthly reports fetched over the API',
            'rows':len(frame),'crops':int(frame.crop.nunique()),'districts':int(frame.district.nunique()),
            'period_min':min(periods),'period_max':max(periods),
            'train_rows':len(train),'validation_rows':len(val),'test_rows':len(test),
            'validation_periods':validation_periods,'test_periods':test_periods,
            'validation_rf':val_rf,'validation_baseline':val_base,'test_rf':test_rf,'test_baseline':test_base,
            'test_selected':regression_metrics(test.target,predictions),'seconds':time.perf_counter()-started,
            'protocol':'Expanding time split; select on validation MAE; test on final three complete months. Production refit includes test months after evaluation.',
            'limitations':'Historical reports may be revised. No point-in-time vintage archive, uncertainty calibration or farm-yield model. Monthly averages are not daily price forecasts.'}
    save_json(run_dir/'market_metrics.json',report)
    return report

def train_crop(run_dir):
    raw=pd.read_csv(BASE/'crop.csv')
    with (BASE/'label_encoders.pkl').open('rb') as stream: enc=pickle.load(stream)
    features=read_json(BASE/'feature_config.json')['stage1_features']
    for name in ['district','agro_climatic_zone','season','soil_type','water_source','crop']:
        raw[name+'_encoded']=enc[name].transform(raw[name])
    last_year=int(raw.year.max());train=raw[raw.year<last_year];test=raw[raw.year==last_year]
    if train.empty or test.empty: raise ValueError('Need separate years for crop evaluation.')
    model=RandomForestClassifier(n_estimators=200,random_state=42,n_jobs=2)
    model.fit(train[features],train.crop_encoded)
    probs=model.predict_proba(test[features]);pred=model.classes_[probs.argmax(axis=1)]
    report={'model':'RandomForestClassifier','source':'Supplied labelled crop.csv (provenance not independently verified)',
            'live_labels':False,'train_rows':len(train),'test_rows':len(test),'test_year':last_year,
            'accuracy_pct':float(accuracy_score(test.crop_encoded,pred)*100),
            'macro_f1':float(f1_score(test.crop_encoded,pred,average='macro')),
            'top5_accuracy_pct':float(top_k_accuracy_score(test.crop_encoded,probs,k=5,labels=model.classes_)*100),
            'trained_at':now_ist().isoformat(),'protocol':'Train earlier years; evaluate latest supplied year; production refit on all labelled rows.',
            'limitations':'Live weather and prices do not provide agronomic crop-success labels. New field-labelled outcomes are needed to claim live crop-suitability training.'}
    model.fit(raw[features],raw.crop_encoded)
    with gzip.open(run_dir/'crop_model.pkl.gz','wb',compresslevel=3) as stream: pickle.dump(model,stream)
    save_json(run_dir/'crop_metrics.json',report)
    return report

def train_all(progress=lambda message:None):
    MODELS.mkdir(parents=True,exist_ok=True)
    run_id=now_ist().strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]
    folder=MODELS/run_id;folder.mkdir()
    progress('Training price model with chronological validation and test months...')
    market=train_market(folder)
    progress('Training crop classifier and evaluating the latest labelled year...')
    crop=train_crop(folder)
    manifest={'run_id':run_id,'trained_at':now_ist().isoformat(),'market':market,'crop':crop,
              'encoder_sha256':hashlib.sha256((BASE/'label_encoders.pkl').read_bytes()).hexdigest(),
              'stage1_features':read_json(BASE/'feature_config.json')['stage1_features'],
              'dataset_sha256':hashlib.sha256((DATA/'monthly_prices.json').read_bytes()).hexdigest()}
    save_json(folder/'manifest.json',manifest)
    # A failed partial run never replaces the last complete release.
    save_json(MODELS/'active.json',{'run_id':run_id})
    progress('Training complete. Evaluation results and model release saved.')
    return manifest

def active_folder():
    ref=read_json(MODELS/'active.json',{})
    name=ref.get('run_id','')
    if not name or name in ('.','..') or Path(name).name!=name: return None
    folder=MODELS/name
    if folder.resolve().parent != MODELS.resolve(): return None
    return folder if (folder/'manifest.json').exists() else None

_loaded={}
_load_lock=threading.Lock()


def load_release_model(folder, name):
    compressed=folder/(name+'.pkl.gz')
    if compressed.exists():
        with gzip.open(compressed,'rb') as stream: return pickle.load(stream)
    with (folder/(name+'.pkl')).open('rb') as stream: return pickle.load(stream)


def active_bundle():
    folder=active_folder()
    if folder is None: return None
    with _load_lock:
        if _loaded.get('folder')!=folder:
            try:
                manifest=read_json(folder/'manifest.json',{})
                expected=manifest.get('encoder_sha256')
                if expected and expected!=hashlib.sha256((BASE/'label_encoders.pkl').read_bytes()).hexdigest():
                    raise ValueError('Release category encoders do not match the application.')
                crop=load_release_model(folder,'crop_model')
                market=load_release_model(folder,'market_model')
                features=read_json(BASE/'feature_config.json')['stage1_features']
                if list(getattr(crop,'feature_names_in_',[]))!=features:
                    raise ValueError('Release crop feature schema does not match the application.')
                with (BASE/'label_encoders.pkl').open('rb') as stream: crop_count=len(pickle.load(stream)['crop'].classes_)
                if set(crop.classes_) != set(range(crop_count)):
                    raise ValueError('Release crop classes do not match the application.')
                if market.get('features')!=FEATURES or market.get('selected') not in ('random_forest','last_month_baseline'):
                    raise ValueError('Release market schema does not match the application.')
                _loaded.clear()
                _loaded.update(folder=folder,market=market,crop=crop)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, EOFError, pickle.UnpicklingError) as exc:
                logging.getLogger(__name__).warning('Active model release unavailable: %s',exc)
                return None
        return dict(_loaded)


def crop_classifier(fallback):
    bundle=active_bundle()
    if bundle:
        return bundle['crop'], 'Trained crop release '+bundle['folder'].name, None
    warning='Active release unavailable or incompatible; using bundled crop classifier.' if active_folder() else None
    return fallback, 'Bundled crop classifier', warning

def predict_month(crop,district,root=DATA):
    if crop in STRICT_PRODUCTS | UNVERIFIED_YIELD_PRODUCTS: return None
    active=active_bundle()
    if not active: return None
    bundle=active['market']
    if (crop,district) not in bundle['known_pairs']: return None
    records=read_json(Path(root)/'monthly_prices.json',{}).get('records',[])
    current=pd.Period(now_ist().strftime('%Y-%m'),freq='M')
    series={r['period']:r['price'] for r in records if r['crop']==crop and r['district']==district}
    # Estimate current full month from three already-complete months, never partial current data.
    past=[series.get(str(current-i)) for i in (1,2,3)]
    if any(price_problem(crop,v) for v in past): return None
    row={'crop':crop,'district':district,'last_price':past[0],'lag_2':past[1],'lag_3':past[2],
         'rolling_3':float(np.mean(past)),'month_sin':float(np.sin(2*np.pi*current.month/12)),
         'month_cos':float(np.cos(2*np.pi*current.month/12))}
    price=float(bundle['model'].predict(pd.DataFrame([row])[FEATURES])[0]) if bundle['selected']=='random_forest' else past[0]
    if price_problem(crop,price): return None
    if bundle['selected']=='last_month_baseline':
        return dict(price=price,price_kind="Last completed month's price",price_basis='Last-month prices',
                    price_source='Agmarknet monthly wholesale average',price_confidence='Low confidence',
                    price_date=str(current-1),price_scope=district,price_status='historical',
                    price_warnings=['Historical district average. The harvest sale price may differ.'])
    return {'price':price,'price_kind':'Full-month forecast','price_source':'API-trained Random Forest' if bundle['selected']=='random_forest' else 'Validated last-month baseline',
            'price_basis':'Monthly forecasts','price_confidence':'Low confidence',
            'price_warnings':['Monthly aggregate; product/grade equivalence and forecast uncertainty are unverified.'],
            'price_source_url':'/data','price_date':str(current),'price_scope':district,'quote_count':0,
            'market_names':'Trained on official monthly district reports','price_status':'forecast','price_fetched_at':bundle['trained_at']}
