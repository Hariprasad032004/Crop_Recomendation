"""Conservative, traceable cleaning of an evaluation copy of the selected dataset."""
import hashlib
import pickle
from pathlib import Path

import numpy as np
import pandas as pd

from live_config import BASE, COMMODITY_NAMES, key
from live_data import save_json

CATEGORIES = ['district','agro_climatic_zone','season','soil_type','water_source']
NUMBERS = ['soil_ph','nitrogen_n_kg_ha','phosphorus_p_kg_ha','potassium_k_kg_ha',
           'organic_carbon_pct','avg_temperature_c','rainfall_mm','humidity_pct',
           'irrigation_availability_pct','elevation_m']
# Physical plausibility guards, not crop-specific suitability labels.
BOUNDS = {'soil_ph':(0,14),'nitrogen_n_kg_ha':(0,10000),'phosphorus_p_kg_ha':(0,10000),
          'potassium_k_kg_ha':(0,10000),'organic_carbon_pct':(0,100),
          'avg_temperature_c':(-60,65),'rainfall_mm':(0,15000),'humidity_pct':(0,100),
          'irrigation_availability_pct':(0,100),'elevation_m':(-500,9000)}


def audit_dataset(source, destination):
    source,destination=Path(source),Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    original=pd.read_csv(source)
    required=['record_id','year','crop']+CATEGORIES+NUMBERS
    absent=[c for c in required if c not in original.columns]
    if absent: raise ValueError('Dataset is missing required columns: '+', '.join(absent))
    data=original.copy()
    changes=[];issues=[]
    with (BASE/'label_encoders.pkl').open('rb') as stream: encoders=pickle.load(stream)
    reasons={i:[] for i in data.index}
    for column in CATEGORIES+['crop']:
        allowed={key(v):str(v) for v in encoders[column].classes_}
        if column=='crop':
            allowed.update({k:v for k,v in COMMODITY_NAMES.items() if v in encoders['crop'].classes_})
        for i,value in data[column].items():
            canonical=allowed.get(key(value)) if pd.notna(value) else None
            if canonical is None:
                reasons[i].append('Missing or unrecognized '+column)
            elif str(value)!=canonical:
                changes.append({'row':int(i)+2,'record_id':str(data.at[i,'record_id']),
                                'field':column,'before':str(value),'after':canonical,'reason':'Exact known name/alias normalization'})
                data.at[i,column]=canonical
    for column in NUMBERS:
        parsed=pd.to_numeric(data[column],errors='coerce')
        malformed=data[column].notna() & parsed.isna()
        for i in data.index[malformed]: reasons[i].append('Non-numeric '+column)
        low,high=BOUNDS[column]
        invalid=parsed.notna() & (~np.isfinite(parsed) | (parsed<low) | (parsed>high))
        for i in data.index[invalid]: reasons[i].append('Outside physical guard: '+column)
        data[column]=parsed
    years=pd.to_numeric(data.year,errors='coerce')
    invalid_year=years.isna() | ~np.isfinite(years) | (years%1!=0) | (years<1900) | (years>2100)
    for i in data.index[invalid_year]: reasons[i].append('Invalid year')
    data['year']=years
    # Same feature vector with different targets requires source verification,
    # not relabelling according to the current model's guess.
    input_fields=CATEGORIES+NUMBERS
    complete=data[input_fields].notna().all(axis=1)
    conflicting=data.loc[complete].groupby(input_fields,dropna=False).crop.transform('nunique').gt(1)
    conflicts=set(conflicting.index[conflicting])
    for i in conflicts: reasons[i].append('Conflicting crop labels for identical inputs; source review needed')
    invalid={i for i,items in reasons.items() if items}
    eligible=data.drop(index=list(invalid)).sort_values(['year','record_id'],kind='stable')
    # Keep earliest occurrence so repeated observations cannot cross time folds.
    duplicate=eligible.duplicated(input_fields+['crop'],keep='first')
    duplicate_indices=set(eligible.index[duplicate])
    for i in duplicate_indices: reasons[i].append('Repeated feature/label record; earliest occurrence retained')
    cleaned=eligible.loc[~duplicate].copy()
    cleaned['year']=cleaned.year.astype(int)
    for i,items in reasons.items():
        if items: issues.append({'row':int(i)+2,'record_id':str(data.at[i,'record_id']),'reasons':'; '.join(items)})
    cleaned.to_csv(destination/'cleaned_crop.csv',index=False)
    pd.DataFrame(changes,columns=['row','record_id','field','before','after','reason']).to_csv(destination/'dataset_corrections.csv',index=False)
    pd.DataFrame(issues,columns=['row','record_id','reasons']).to_csv(destination/'dataset_review.csv',index=False)
    data.loc[sorted(invalid|duplicate_indices)].to_csv(destination/'quarantined_crop.csv',index=False)
    missing={c:int(n) for c,n in original.isna().sum().items() if n}
    result=dict(source=source.name,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                cleaned_sha256=hashlib.sha256((destination/'cleaned_crop.csv').read_bytes()).hexdigest(),
                original_rows=len(original),cleaned_rows=len(cleaned),normalized_cells=len(changes),
                quarantined_rows=len(invalid),duplicates_removed=len(duplicate_indices),conflicting_label_rows=len(conflicts),
                missing_by_column=missing,missing_training_cells=int(original[CATEGORIES+NUMBERS+['crop','year']].isna().sum().sum()),
                remaining_missing_numeric_cells=int(cleaned[NUMBERS].isna().sum().sum()),
                rules=['Only known spelling/case/spacing aliases are corrected; no label is changed because a model disagrees.',
                       'Unknown labels, malformed required values, impossible measurements and exact input/label conflicts are quarantined.',
                       'Repeated input/label records retain the earliest year to prevent overlap between time splits.',
                       'Missing numeric training inputs use medians fitted only within each training fold.',
                       'Unused missing columns, including MSP, remain unknown; no official price is invented.'],
                label_verification='Mechanical checks passed for retained rows; agronomic correctness of labels still needs verified field outcomes.',
                source_unchanged=True)
    save_json(destination/'dataset_audit.json',result)
    return cleaned,result
