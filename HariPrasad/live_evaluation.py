"""Read-only production checks using an isolated API-data snapshot."""
import hashlib
import json
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from live_config import BASE, DATA, now_ist
from live_data import read_json, save_json, refresh_daily, weather, review_daily_rows, quote
from model_io import load_model
from local_profiles import build_profiles

PROBE_DISTRICTS=['Belagavi','Udupi','Kodagu']


def original_features(frame):
    with (BASE/'label_encoders.pkl').open('rb') as stream: enc=pickle.load(stream)
    features=read_json(BASE/'feature_config.json')['stage1_features']
    result=frame.copy()
    for field in ['district','agro_climatic_zone','season','soil_type','water_source']:
        result[field+'_encoded']=enc[field].transform(result[field])
    return result[features]


def snapshot_inputs(destination, refresh=False, progress=lambda message:None):
    root=Path(destination)/'api_snapshot';root.mkdir(parents=True,exist_ok=True)
    for name in ['daily_prices.json','daily_diagnostics.json','monthly_prices.json','last_fetch.json']:
        value=read_json(DATA/name)
        if value is not None: save_json(root/name,value)
    for path in (DATA/'weather').glob('*.json'):
        value=read_json(path)
        if value is not None: save_json(root/'weather'/path.name,value)
    refresh_report={'requested':refresh,'daily':'cached','weather':{},'errors':[]}
    if refresh:
        progress('Fetching daily prices into the evaluation snapshot…')
        try:
            result=refresh_daily(force=True,root=root) or {}
            refresh_report['daily']=('No new eligible prices. Previous snapshot retained.'
                                      if result.get('refresh_status') else 'fresh fetch')
        except Exception as exc:
            refresh_report['daily']='refresh failed; cached snapshot retained'
            refresh_report['errors'].append('Daily prices: '+str(exc))
        for district in PROBE_DISTRICTS:
            progress('Fetching '+district+' weather for an isolated compatibility probe…')
            try:
                result=weather(district,force=True,root=root)
                refresh_report['weather'][district]='stale cache' if result.get('stale') else 'fresh fetch'
                if result.get('stale'): refresh_report['errors'].append(district+': '+result.get('warning','Stale weather'))
            except Exception as exc:
                refresh_report['weather'][district]='unavailable'
                refresh_report['errors'].append(district+': '+str(exc))
    save_json(root/'refresh_status.json',refresh_report)
    return root,refresh_report


def evaluate_live(root, refresh_report):
    daily=read_json(Path(root)/'daily_prices.json',{})
    reviewed=review_daily_rows(daily.get('records',[]))
    eligible=[row for row in reviewed if row['quality']['eligible']]
    with (BASE/'label_encoders.pkl').open('rb') as stream: enc=pickle.load(stream)
    config=read_json(BASE/'feature_config.json')
    profiles=read_json(BASE/'district_profiles.json')
    ref=pd.read_csv(BASE/'crop_reference.csv').set_index('crop')
    model=load_model(BASE/'stage1_crop_model.pkl')
    prices=load_model(BASE/'stage2_price_model.pkl')
    daily_checks=[];skipped=[]
    for crop,district in sorted({(r['crop'],r['district']) for r in eligible}):
        if district not in profiles or crop not in ref.index:
            skipped.append({'crop':crop,'district':district,'reason':'No compatible district/reference mapping'})
            continue
        observed=quote(crop,district,root=root)
        if observed is None: continue
        base=ref.loc[crop]
        rows=[]
        for season in enc['season'].classes_:
            rows.append(dict(crop_encoded=int(enc['crop'].transform([crop])[0]),
                             district_encoded=int(enc['district'].transform([district])[0]),
                             agro_climatic_zone_encoded=int(enc['agro_climatic_zone'].transform([profiles[district]['agro_zone']])[0]),
                             season_encoded=int(enc['season'].transform([season])[0]),year=now_ist().year,
                             **{name:float(base[name]) for name in ['msp_per_quintal','market_demand_index','storage_life_days','transport_cost_per_quintal','expected_yield_quintal_per_ha']}))
        predicted=prices.predict(pd.DataFrame(rows)[config['stage2_features']])
        daily_checks.append(dict(crop=crop,district=district,observed_price=observed['price'],
                                 model_low=float(min(predicted)),model_high=float(max(predicted)),
                                 season_predictions={str(s):float(v) for s,v in zip(enc['season'].classes_,predicted)},
                                 price_date=observed['price_date'],variety=observed.get('price_variety',''),
                                 source=observed['price_source'],warnings=observed.get('price_warnings',[])))
    climate,_=build_profiles(pd.read_csv(BASE/'crop.csv'))
    probes=[]
    for district in PROBE_DISTRICTS:
        path=Path(root)/'weather'/(''.join(c.lower() for c in district if c.isalnum())+'.json')
        observed=read_json(path)
        if not observed: continue
        p=profiles[district]
        current=observed.get('current',{})
        temp=current.get('temperature_2m');humidity=current.get('relative_humidity_2m')
        if not isinstance(temp,(int,float)) or not isinstance(humidity,(int,float)) or not np.isfinite([temp,humidity]).all(): continue
        for season in enc['season'].classes_:
            p={**profiles[district],**climate.get(district,{}).get(season,{})}
            row=dict(district=district,agro_climatic_zone=p['agro_zone'],season=season,soil_type=p['soil_type'],water_source=p['water_source'],
                     soil_ph=p['soil_ph'],nitrogen_n_kg_ha=p['nitrogen'],phosphorus_p_kg_ha=p['phosphorus'],potassium_k_kg_ha=p['potassium'],
                     organic_carbon_pct=p['organic_carbon'],avg_temperature_c=p['avg_temp'],rainfall_mm=p['rainfall'],
                     humidity_pct=p['humidity'],irrigation_availability_pct=p['irrigation_avail'],elevation_m=p['elevation'])
            altered={**row,'avg_temperature_c':temp,'humidity_pct':humidity}
            probabilities=model.predict_proba(original_features(pd.DataFrame([row,altered])))
            decoded=enc['crop'].inverse_transform(model.classes_[np.argmax(probabilities,axis=1)].astype(int))
            probes.append(dict(district=district,season=str(season),profile_crop=str(decoded[0]),weather_probe_crop=str(decoded[1]),
                               temperature_c=temp,humidity_pct=humidity,observed_at=observed.get('observed_at'),
                               fetched_at=observed.get('fetched_at'),changed=bool(decoded[0]!=decoded[1]),
                               fetch_status=refresh_report['weather'].get(district,'cached snapshot')))
    report=dict(checked_at=now_ist().isoformat(),refresh=refresh_report,source=daily.get('source'),
                fetched_at=daily.get('fetched_at'),latest_date=daily.get('latest_date'),
                received_rows=len(reviewed),eligible_rows=len(eligible),excluded_rows=len(reviewed)-len(eligible),
                feed_diagnostics=daily.get('diagnostics') or read_json(Path(root)/'daily_diagnostics.json',{}),
                daily_checks=daily_checks,weather_probes=probes,skipped=skipped,
                excluded_reasons=sorted({issue for row in reviewed if not row['quality']['eligible'] for issue in row['quality']['issues']}),
                crop_accuracy_pct=None,
                limitation='Daily quotes and current weather are compatibility/scenario checks, not labelled crop-accuracy tests. Price ranges span the three season inputs, not confidence intervals; varieties and future harvests are not matched. Current weather is not the seasonal climate used in training. Soil and seasonal rainfall remain the district reference values.',
                production_data_unchanged=True,
                snapshot_sha256=hashlib.sha256((Path(root)/'daily_prices.json').read_bytes()).hexdigest() if (Path(root)/'daily_prices.json').exists() else None)
    return report
