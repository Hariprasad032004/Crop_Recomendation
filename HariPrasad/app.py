from flask import Flask, g, render_template, request, redirect, url_for, session
import pandas as pd
import pickle
import json
import math
from pathlib import Path
from auth import init_auth
from live_config import DATA, now_ist
from live_data import (DataUnavailable, read_json, refresh_daily, quote, quote_issues,
                       status, weather, review_daily_rows, data_warnings, archived_local)
from training import active_folder, predict_month
from price_policy import price_problem, sensitivity
from reports import init_reports, store_report
from model_io import load_model
from comparison import init_comparison
from local_profiles import build_profiles, YIELD, COST
from msp import comparison as msp_comparison

BASE_DIR = Path(__file__).resolve().parent
# Keep the existing root-launch account store when imported by a WSGI server
# or launched from a different working directory. Never switch stores by cwd.
app = Flask(__name__, instance_path=str(BASE_DIR.parent / 'instance'))
init_auth(app)

print("Database location:", app.config["DATABASE"])

# ---------- Load everything once when the server starts ----------
stage1_model = load_model(BASE_DIR / "stage1_crop_model.pkl")
stage2_model = load_model(BASE_DIR / "stage2_price_model.pkl")

with open(BASE_DIR / "label_encoders.pkl", "rb") as f:
    encoders = pickle.load(f)

with open(BASE_DIR / "feature_config.json", "r") as f:
    feature_config = json.load(f)

stage1_features = feature_config["stage1_features"]
stage2_features = feature_config["stage2_features"]

crop_reference = pd.read_csv(BASE_DIR / "crop_reference.csv")

SEASON_CLIMATE, DISTRICT_BUDGETS = build_profiles(pd.read_csv(BASE_DIR/'crop.csv'))

@app.context_processor
def seasonal_form_data():
    return {'season_climate': SEASON_CLIMATE}


# Precomputed typical agronomic & climate profiles for all 31 Karnataka districts
try:
    with open(BASE_DIR / "district_profiles.json", "r") as f:
        DISTRICT_PROFILES = json.load(f)
except Exception:
    DISTRICT_PROFILES = {}

# Dropdown options for the form, pulled directly from the encoders
DISTRICTS = sorted(encoders['district'].classes_)
SEASONS = sorted(encoders['season'].classes_)
SOIL_TYPES = sorted(encoders['soil_type'].classes_)
WATER_SOURCES = sorted(encoders['water_source'].classes_)
AGRO_ZONES = sorted(encoders['agro_climatic_zone'].classes_)
MIN_RAW_FIT = 0.05  # Engineering screening rule, not a calibrated success probability.


# ---------- Core prediction logic ----------
def calculate_profitability(ref_row, predicted_price):
    # Calculate from displayed inputs and rounded monetary components so the
    # visible revenue minus visible costs reproduces the profit to the paise.
    predicted_price = round(float(predicted_price), 2)
    yield_qha = round(float(ref_row['expected_yield_quintal_per_ha']), 6)
    cost = round(float(ref_row['cost_of_cultivation_per_ha']), 2)
    transport_per_q = ref_row['transport_cost_per_quintal']
    transport_cost = round(transport_per_q * yield_qha, 2)
    total_cost = round(cost + transport_cost, 2)

    gross_revenue = round(predicted_price * yield_qha, 2)
    net_profit = round(gross_revenue - total_cost, 2)
    profit_margin = (net_profit / gross_revenue) * 100 if gross_revenue > 0 else 0
    bcr = gross_revenue / total_cost if total_cost > 0 else 0

    return {
        'predicted_price': round(predicted_price, 2),
        'expected_yield': yield_qha,
        'cultivation_cost': round(cost, 2),
        'transport_cost': round(transport_cost, 2),
        'total_cost': round(total_cost, 2),
        'gross_revenue': round(gross_revenue, 2),
        'net_profit': round(net_profit, 2),
        'profit_margin_pct': round(profit_margin, 2),
        'benefit_cost_ratio': round(bcr, 3),
        **sensitivity(predicted_price, yield_qha, cost, transport_per_q)
    }


def recommend_and_rank(district, season, soil_type, water_source, agro_climatic_zone,
                        soil_ph, nitrogen, phosphorus, potassium, organic_carbon,
                        avg_temp, rainfall, humidity, irrigation_avail, elevation,
                        top_n=5, crop_type='Annual'):

    district_enc = encoders['district'].transform([district])[0]
    season_enc = encoders['season'].transform([season])[0]
    soil_type_enc = encoders['soil_type'].transform([soil_type])[0]
    water_source_enc = encoders['water_source'].transform([water_source])[0]
    zone_enc = encoders['agro_climatic_zone'].transform([agro_climatic_zone])[0]

    stage1_input = pd.DataFrame([[district_enc, zone_enc, season_enc, soil_type_enc,
                                   soil_ph, nitrogen, phosphorus, potassium, organic_carbon,
                                   avg_temp, rainfall, humidity, irrigation_avail,
                                   water_source_enc, elevation]],
                                 columns=stage1_features)

    # Keep the original production classifier. Comparison training publishes
    # evaluation artifacts only and cannot switch crop recommendations.
    classifier, model_source, model_warning = stage1_model, 'Bundled crop classifier', None
    crop_probs = classifier.predict_proba(stage1_input)[0]
    crop_classes = classifier.classes_

    duration_lookup = crop_reference.set_index('crop_encoded')['crop_duration_type']

    durations = ['Annual', 'Perennial'] if crop_type == 'All' else [crop_type]
    top_indices, excluded, duration_totals = [], [], {}
    for duration in durations:
        indices = [i for i, c in enumerate(crop_classes) if duration_lookup.get(c) == duration]
        duration_totals[duration] = sum(float(crop_probs[i]) for i in indices)
        qualified = []
        for i in sorted(indices, key=lambda i: (-crop_probs[i], int(crop_classes[i]))):
            if crop_probs[i] < MIN_RAW_FIT:
                excluded.append({'crop':encoders['crop'].inverse_transform([crop_classes[i]])[0],
                                 'reason':f'Raw model score below {MIN_RAW_FIT:.0%} screening cutoff.'})
            else:
                qualified.append(i)
        top_indices.extend(qualified[:top_n])
    suitable_crops_encoded = crop_classes[top_indices]
    suitable_crop_names = encoders['crop'].inverse_transform(suitable_crops_encoded)

    results = []
    field_fit = []
    refresh_notes = data_warnings(district)
    current_year = now_ist().year
    for idx, crop_enc, crop_name in zip(top_indices, suitable_crops_encoded, suitable_crop_names):
        ref_row = crop_reference[crop_reference['crop_encoded'] == crop_enc].iloc[0]
        field_fit.append({'crop':crop_name,'duration':duration_lookup.get(crop_enc),
                          'raw_fit_score':round(float(crop_probs[idx])*100,2),
                          'financial_status':'Price unavailable'})

        stage2_input = pd.DataFrame([[crop_enc, district_enc, zone_enc, season_enc,
                                       current_year, ref_row['msp_per_quintal'],
                                       ref_row['market_demand_index'],
                                       ref_row['storage_life_days'],
                                       ref_row['transport_cost_per_quintal'],
                                       ref_row['expected_yield_quintal_per_ha']]],
                                     columns=stage2_features)

        price_data = quote(crop_name, district)
        price_notes = quote_issues(crop_name)
        if price_data and price_problem(crop_name, price_data.get('price')):
            price_notes.append(price_problem(crop_name, price_data.get('price')))
            price_data = None
        if price_data is None:
            price_data = predict_month(crop_name, district)
            if price_data and price_problem(crop_name, price_data.get('price')):
                price_notes.append(price_problem(crop_name, price_data.get('price')))
                price_data = None
        if price_data is None:
            predicted_price = float(stage2_model.predict(stage2_input)[0])
            price_data = {
                'price_kind': f'Bundled price-model estimate ({current_year})',
                'price_source': 'Supplied price model',
                'price_date': '',
                'price_scope': 'Karnataka estimate',
                'price_basis':'Bundled model estimates',
                'price_confidence':'Low confidence',
                'price_warnings':['Unvalidated price-model fallback; not a current market quote or harvest-price forecast.']
            }
        else:
            predicted_price = float(price_data['price'])

        problem = price_problem(crop_name, predicted_price)
        if problem:
            excluded.append({'crop':crop_name,'reason':'No usable price: '+problem})
            continue

        profit_info = calculate_profitability(ref_row, predicted_price)
        profit_info['transport_per_q'] = float(ref_row['transport_cost_per_quintal'])
        budget = DISTRICT_BUDGETS.get((district,crop_name,season),
                                      dict(rows=0,season_rows=0,available=False)).copy()
        if budget['available']:
            local = calculate_profitability({YIELD:budget['yield_q'], COST:budget['cost'],
                       'transport_cost_per_quintal':profit_info['transport_per_q']}, predicted_price)
            budget['net_profit'] = local['net_profit']
        profit_info['district_budget'] = budget
        # A price-model loss is not evidence that a crop is unsuitable for a
        # district. Keep its signed estimate visible in a separate review group.
        profit_info['financial_review'] = profit_info['net_profit'] <= 0
        field_fit[-1]['financial_status'] = 'Price/cost review needed' if profit_info['financial_review'] else 'Positive base estimate'
        profit_info['crop'] = crop_name
        profit_info['crop_type'] = duration_lookup.get(crop_enc)
        duration = duration_lookup.get(crop_enc)
        relative_fit = float(crop_probs[idx]) / duration_totals[duration]
        profit_info['raw_fit_score'] = round(float(crop_probs[idx]) * 100, 2)
        profit_info['suitability_score'] = round(relative_fit * 100, 1)
        profit_info['ranking_score'] = round(profit_info['net_profit'] * relative_fit, 4)
        profit_info['crop_model_source'] = model_source
        profit_info['image'] = crop_name.lower().replace(' ', '_') + '.jpg'
        profit_info['price_kind'] = price_data['price_kind']
        profit_info['price_source'] = price_data['price_source']
        profit_info['price_date'] = price_data.get('price_date', '')
        profit_info['price_scope'] = price_data.get('price_scope', '')
        profit_info['price_basis'] = price_data.get('price_basis', 'Reported market prices' if price_data['price_kind']=='Reported daily mandi price' else 'Model estimates')
        profit_info['price_confidence'] = price_data.get('price_confidence','Low confidence')
        profit_info['price_variety'] = price_data.get('price_variety','Unspecified')
        profit_info['price_grade'] = price_data.get('price_grade','Unspecified')
        profit_info['price_warnings'] = price_notes + price_data.get('price_warnings',[])
        profit_info['refresh_notes'] = refresh_notes
        profit_info['price_fetched_at'] = price_data.get('price_fetched_at','')
        profit_info['market_names'] = price_data.get('market_names','')
        profit_info['older_quote'] = price_data.get('quote_age_days',0)>0
        profit_info['price_warnings'] = sorted(set(profit_info['price_warnings'] + refresh_notes))
        profit_info['economics_scope'] = 'Statewide reference estimate; yield and cultivation cost are fixed per crop across districts.'
        profit_info['economics_source'] = 'Supplied crop_reference.csv; farm budgets and product basis are not independently verified.'
        profit_info['msp_comparison'] = msp_comparison(crop_name, profit_info['predicted_price'],
                                                     profit_info['expected_yield'], profit_info['total_cost'])
        if crop_name == 'Rice':
            profit_info['price_warnings'].append('Rice yield product basis is unverified: paddy and milled rice are not interchangeable.')
        profit_info['high_return_review'] = profit_info['net_profit'] > 2 * profit_info['total_cost']
        if profit_info['high_return_review']:
            profit_info['price_warnings'].append('High-return review: net return exceeds twice total cost. Verify local price, saleable yield and all cultivation costs; this is a screening rule, not evidence of achievable earnings.')
        if crop_name == 'Onion':
            profit_info['price_warnings'].append(f"Unit check: {profit_info['expected_yield']:g} quintals/ha = {profit_info['expected_yield']/10:g} tonnes/ha. Cultivation cost is a statewide reference; no district budget has been verified.")
        reference_year=feature_config.get('price_reference_last_year',current_year)
        if current_year > reference_year and profit_info['price_basis']=='Bundled model estimates':
            profit_info['price_warnings'].append(f'Inference year exceeds the supplied dataset ending in {reference_year}; trees cannot extrapolate price trends reliably.')
        profit_info['return_period'] = 'reference harvest (mature plantation)' if duration=='Perennial' else 'season'

        results.append(profit_info)

    results_df = pd.DataFrame(results)
    if not results_df.empty:
        results_df = results_df.sort_values(by=['crop_type','price_basis','net_profit','crop'],ascending=[True,True,True,True]).reset_index(drop=True)
        results_df.index += 1
    results_df.attrs.update(excluded=excluded,field_fit=field_fit,model_source=model_source,model_warning=model_warning,
                            min_raw_fit=MIN_RAW_FIT,year=current_year)
    return results_df


def result_groups(records):
    groups={}
    for row in records:
        # Add display metadata without changing financial values in saved snapshots.
        row = dict(row)
        row['near_break_even'] = 0 < row['net_profit'] < row['total_cost'] * 0.10
        row['break_even_price'] = round(row['total_cost'] / row['expected_yield'], 2) if row['expected_yield'] else 0
        row['financial_review'] = row['net_profit'] <= 0
        key=(row['crop_type'],row['price_basis'],row['financial_review'])
        groups.setdefault(key,{'duration':key[0],'basis':key[1],'review_required':key[2],'results':[]})['results'].append(row)
    for group in groups.values():
        group['results'].sort(key=lambda row: (row['net_profit'], row['crop']))
    return sorted(groups.values(),key=lambda group:(group['review_required'],group['duration'],group['basis']))


init_reports(app, result_groups)
init_comparison(app)


def render_data_page(district, weather_data=None, errors=None, message=None):
    daily = read_json(DATA / 'daily_prices.json', {})
    last_fetch = read_json(DATA / 'last_fetch.json', {})
    daily_records = daily.get('records', []) if isinstance(daily, dict) else []
    daily_records = review_daily_rows(daily_records)
    district_prices = [row for row in daily_records if row.get('district') == district]
    other_prices = sorted((row for row in daily_records if row.get('district') != district),
                          key=lambda row: row.get('date',''), reverse=True)
    district_prices = sorted(district_prices, key=lambda row: row.get('date', ''), reverse=True)

    model_folder = active_folder()
    model_metrics = read_json(model_folder / 'market_metrics.json', {}) if model_folder else {}
    data_status = status()
    return render_template(
        'data.html',
        districts=DISTRICTS,
        district=district,
        weather_data=weather_data,
        daily_prices=district_prices, other_prices=other_prices,
        archived_prices=archived_local(district,daily_records),
        quote_total=len(daily_records), usable_total=sum(r['quality']['eligible'] for r in daily_records),
        daily_status={k:v for k,v in daily.items() if k!='records'},
        daily_diagnostics=read_json(DATA/'daily_diagnostics.json',daily.get('diagnostics',{})),
        daily_attempt=read_json(DATA/'daily_last_attempt.json',{}),
        monthly_records=data_status['monthly_records'],
        monthly_range=data_status['monthly_range'],
        weather_observations=data_status['weather_observations'],
        last_fetch=last_fetch,
        model_metrics=model_metrics,
        errors=errors or [],
        message=message
    )


# ---------- Routes ----------
@app.route('/')
def index():
    form_data = dict(session.get('field_inputs', {}))
    district = request.args.get('district')
    if district in DISTRICT_PROFILES:
        form_data.update(DISTRICT_PROFILES[district])
        local = SEASON_CLIMATE.get(district,{}).get(form_data.get('season','Kharif'),{})
        form_data.update({k:v for k,v in local.items() if k!='rows'})
        form_data.update(district=district, season=form_data.get('season', 'Kharif'),
                         crop_type=form_data.get('crop_type', 'Annual'))
    return render_template('index.html',
                            crop_count=len(encoders['crop'].classes_),
                            districts=DISTRICTS,
                            seasons=SEASONS,
                            soil_types=SOIL_TYPES,
                            water_sources=WATER_SOURCES,
                            agro_zones=AGRO_ZONES,
                            district_profiles=DISTRICT_PROFILES,
                            form_data=form_data, current_year=now_ist().year)


@app.get('/data')
def live_data_page():
    if not g.user:
        return redirect(url_for('login'))
    district = request.args.get('district', 'Udupi')
    if district not in DISTRICTS:
        return render_data_page('Udupi', errors=['Choose a valid district.']), 400
    errors = []
    try:
        weather_data = weather(district)
    except DataUnavailable as exc:
        app.logger.warning('Live weather fetch failed for %s: %s', district, exc)
        weather_data = None
        errors.append('Weather unavailable. ' + str(exc))
    try:
        refresh_daily()
    except DataUnavailable as exc:
        # The market panel displays the timestamped failure alongside saved prices.
        app.logger.warning('Automatic mandi price refresh failed: %s', exc)
    return render_data_page(district, weather_data=weather_data, errors=errors)


@app.post('/data/refresh')
def refresh_live_data():
    if not g.user:
        return redirect(url_for('login'))
    district = request.form.get('district', '')
    if district not in DISTRICTS:
        return render_data_page('Udupi', errors=['Choose a valid district.']), 400

    errors = []
    weather_data = None
    try:
        weather_data = weather(district, force=True)
    except DataUnavailable as exc:
        app.logger.warning('Live weather refresh failed for %s: %s', district, exc)
        errors.append('Weather: ' + str(exc))
    try:
        market = refresh_daily(force=True)
    except DataUnavailable as exc:
        app.logger.warning('Mandi price refresh failed: %s', exc)
        errors.append('Mandi prices: ' + str(exc))

    message = None
    if not errors:
        if market.get('refresh_status') in ('no_matches','no_eligible'):
            message = 'Mandi report received. No new eligible prices for the planner.'
        elif not weather_data.get('stale'):
            message = 'Live data refresh completed.'
        else:
            message = 'Mandi report received. Weather is from an earlier update.'
    return render_data_page(district, weather_data=weather_data, errors=errors, message=message)


@app.route('/predict', methods=['GET', 'POST'])
def predict():
    if request.method == 'GET':
        return redirect(url_for('index'))

    try:
        choices = {'district': DISTRICTS, 'season': SEASONS, 'soil_type': SOIL_TYPES,
                   'water_source': WATER_SOURCES, 'agro_zone': AGRO_ZONES,
                   'crop_type': ['Annual', 'Perennial', 'All']}
        limits = {'soil_ph': (3.5, 10), 'nitrogen': (10, 300), 'phosphorus': (5, 150),
                  'potassium': (10, 250), 'organic_carbon': (0.05, 5), 'avg_temp': (10, 48),
                  'rainfall': (0, 5000), 'humidity': (15, 100),
                  'irrigation_avail': (0, 100), 'elevation': (0, 2500)}
        for field, options in choices.items():
            if request.form.get(field) not in options:
                raise ValueError('Choose a valid ' + field.replace('_', ' ') + '.')
        for field, (minimum, maximum) in limits.items():
            try:
                value = float(request.form.get(field, ''))
            except ValueError:
                raise ValueError('Enter a number for ' + field.replace('_', ' ') + '.')
            if not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(f"{field.replace('_', ' ').capitalize()} must be between {minimum} and {maximum}.")
        district = request.form['district']
        season = request.form['season']
        soil_type = request.form['soil_type']
        water_source = request.form['water_source']
        agro_zone = request.form['agro_zone']

        soil_ph = float(request.form.get('soil_ph', 6.5))
        nitrogen = float(request.form.get('nitrogen', 80.0))
        phosphorus = float(request.form.get('phosphorus', 50.0))
        potassium = float(request.form.get('potassium', 60.0))
        organic_carbon = float(request.form.get('organic_carbon', 0.8))
        avg_temp = float(request.form.get('avg_temp', 26.0))
        rainfall = float(request.form.get('rainfall', 1000.0))
        humidity = float(request.form.get('humidity', 65.0))
        irrigation_avail = float(request.form.get('irrigation_avail', 50.0))
        elevation = float(request.form.get('elevation', 500.0))
        crop_type = request.form.get('crop_type', 'Annual')

        form_data = {
            'district': district,
            'season': season,
            'soil_type': soil_type,
            'water_source': water_source,
            'agro_zone': agro_zone,
            'soil_ph': soil_ph,
            'nitrogen': nitrogen,
            'phosphorus': phosphorus,
            'potassium': potassium,
            'organic_carbon': organic_carbon,
            'avg_temp': avg_temp,
            'rainfall': rainfall,
            'humidity': humidity,
            'irrigation_avail': irrigation_avail,
            'elevation': elevation,
            'crop_type': crop_type
        }

        session['field_inputs'] = form_data

        live_data_warning = None
        try:
            refresh_daily()
        except DataUnavailable as exc:
            app.logger.warning('Automatic mandi price refresh failed: %s', exc)
            live_data_warning = str(exc)

        results_df = recommend_and_rank(
            district, season, soil_type, water_source, agro_zone,
            soil_ph, nitrogen, phosphorus, potassium, organic_carbon,
            avg_temp, rainfall, humidity, irrigation_avail, elevation,
            top_n=5, crop_type=crop_type
        )

        records = results_df.to_dict('records')
        warnings = []
        profile = DISTRICT_PROFILES.get(district,{})
        for field, label in [('agro_zone','agro-climatic zone'),('soil_type','soil type')]:
            if profile.get(field) and form_data[field] != profile[field]:
                warnings.append(f"Selected {label} differs from the {district} preset ({profile[field]}). Confirm your field measurement or selection.")
        if results_df.attrs.get('model_warning'):
            warnings.append(results_df.attrs['model_warning'])

        summary = {
            'total_crops': len(records),
            'group_count': len(result_groups(records)),
            'cutoff_pct': MIN_RAW_FIT * 100,
            'model_source': results_df.attrs.get('model_source','Bundled crop classifier')
        }

        snapshot = dict(results=records, summary=summary, form_data=form_data,
                        field_fit=results_df.attrs.get('field_fit',[]),
                        district=district, season=season, warnings=warnings,
                        excluded=results_df.attrs.get('excluded',[]),
                        generated_at=now_ist().isoformat(), live_data_warning=live_data_warning)
        store_report(snapshot)
        return render_template('results.html', **snapshot, groups=result_groups(records))
    except Exception as e:
        if not isinstance(e, ValueError):
            app.logger.error(f"Prediction error: {e}", exc_info=True)
        return render_template('index.html',
                                crop_count=len(encoders['crop'].classes_),
                                districts=DISTRICTS,
                                seasons=SEASONS,
                                soil_types=SOIL_TYPES,
                                water_sources=WATER_SOURCES,
                                agro_zones=AGRO_ZONES,
                                district_profiles=DISTRICT_PROFILES,
                                current_year=now_ist().year,
                                form_data={key: request.form.get(key, '') for key in choices.keys() | limits.keys()},
                                error=str(e) if isinstance(e, ValueError) else 'Recommendations are temporarily unavailable. Please try again.'), 400 if isinstance(e, ValueError) else 500


if __name__ == '__main__':
    app.run(debug=False)
