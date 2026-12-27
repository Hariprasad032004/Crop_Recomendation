"""Compare Rice price estimators without applying them to farm returns."""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error

PRICE = 'market_price_per_quintal'


def rice_benchmark(frame, folder):
    from catboost import CatBoostRegressor
    from xgboost import XGBRegressor

    if PRICE not in frame:
        return None
    rice = frame.loc[frame.crop=='Rice'].copy()
    rice[PRICE] = pd.to_numeric(rice[PRICE], errors='coerce')
    rice = rice[np.isfinite(rice[PRICE]) & (rice[PRICE]>0)]
    years = sorted(frame.year.unique())
    if len(years)<5:
        return None
    outputs, errors = [], []
    for year in years[-4:]:
        train, test = rice[rice.year<year], rice[rice.year==year]
        if train.year.nunique()<2 or test.empty or train.year.max()!=year-1:
            return None
        # No MSP, costs, realized revenue, yield or current-year market inputs.
        cols = ['year','season','district']
        X = pd.get_dummies(train[cols],dtype=float)
        Z = pd.get_dummies(test[cols],dtype=float).reindex(columns=X.columns,fill_value=0)
        target = train[PRICE]
        forecasts = {
            'Previous year median':np.full(len(test), train.loc[train.year==year-1,PRICE].median()),
            'Linear year trend':LinearRegression().fit(train[['year']],target).predict(test[['year']]),
        }
        models = {
            'Random Forest':RandomForestRegressor(n_estimators=100,min_samples_leaf=4,random_state=42,n_jobs=2),
            'XGBoost':XGBRegressor(n_estimators=60,max_depth=3,learning_rate=.1,random_state=42,n_jobs=2),
            'CatBoost':CatBoostRegressor(iterations=60,depth=4,learning_rate=.1,random_seed=42,
                                         thread_count=2,allow_writing_files=False,verbose=False),
        }
        for name,model in models.items():
            # Preserve XGBoost's full float32 values through pandas CSV export
            # so the verification pass sees the same prices as the scorer.
            forecasts[name] = np.asarray(model.fit(X,target).predict(Z), dtype=np.float64)
        rows = test[['record_id','year','season','district',PRICE]].copy()
        for name,values in forecasts.items():
            rows[name] = values
        outputs.append(rows)
        errors.append({name:float(mean_absolute_error(test[PRICE],pred)) for name,pred in forecasts.items()})
    pd.concat(outputs).to_csv(folder/'rice_price_predictions.csv',index=False)
    results = [dict(name=name,validation_mae=float(np.mean([e[name] for e in errors[:-1]])),
                    test_mae=errors[-1][name]) for name in errors[-1]]
    return dict(models=sorted(results,key=lambda r:r['validation_mae']),test_rows=len(test),
                test_year=int(years[-1]),rows=len(rice),
                udupi_kharif=int(((test.district=='Udupi') & (test.season=='Kharif')).sum()))
