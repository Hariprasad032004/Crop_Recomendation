"""Public-data adapters with provenance, bounded requests and explicit freshness."""
import calendar
import hashlib
import json
import math
import os
import tempfile
import time
import logging
from collections import Counter
from functools import lru_cache
from email.utils import parsedate_to_datetime
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from live_config import DATA, COORDS, CROPS, COMMODITY_NAMES, DISTRICT_NAMES, PADDY_NAMES, key, now_ist
from price_policy import POLICY_VERSION, mass_unit, review_record, price_problem, STRICT_PRODUCTS, UNVERIFIED_YIELD_PRODUCTS, AGMARKNET_RESOURCE, ARECANUT_UNIT_SOURCE

class DataUnavailable(RuntimeError):
    pass


def configured_api_key():
    key_value = os.environ.get('DATA_GOV_IN_API_KEY', '').strip()
    if key_value:
        return key_value

    for env_path in (Path(__file__).resolve().parents[1] / '.env',
                     Path(__file__).resolve().parent / '.env'):
        if not env_path.exists():
            continue
        try:
            for line in env_path.read_text(encoding='utf-8-sig').splitlines():
                line = line.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                name, value = line.split('=', 1)
                if name.strip() == 'DATA_GOV_IN_API_KEY':
                    value = value.strip().strip('"').strip("'")
                    if value:
                        return value
        except (OSError, UnicodeError):
            continue
    return ''

def save_json(path, value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=path.stem, suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (FileNotFoundError,ValueError,OSError):
        return default

def archive_weather_observation(result, root=DATA):
    path=Path(root)/'weather_observations.json'
    records=read_json(path,[])
    if not isinstance(records,list):
        raise DataUnavailable('Weather training archive is invalid; existing data was not replaced.')
    current=result['current']
    identity=(result['district'],result['observed_at'])
    if any((row.get('district'),row.get('observed_at'))==identity for row in records):
        return
    records.append({'district':result['district'],'coordinates':result['coordinates'],
                    'observed_at':result['observed_at'],'fetched_at':result['fetched_at'],
                    'source':result['source'],'data_kind':result['data_kind'],
                    'temperature_2m':current.get('temperature_2m'),
                    'relative_humidity_2m':current.get('relative_humidity_2m'),
                    'precipitation':current.get('precipitation'),
                    'wind_speed_10m':current.get('wind_speed_10m')})
    save_json(path,records)

def fetch_json(url, timeout=25, retries=3):
    for attempt in range(retries+1):
        delay = min(60, 2 * 2**attempt)
        try:
            req=Request(url,headers={'Accept':'application/json','User-Agent':'KarnatakaCropAdvisor-Academic/2.0'})
            with urlopen(req,timeout=timeout) as response:
                raw=response.read(12_000_001)
                if len(raw)>12_000_000: raise DataUnavailable('Provider response exceeds the size limit.')
                result=json.loads(raw)
            if not isinstance(result,dict): raise DataUnavailable('Unexpected provider response.')
            return result
        except HTTPError as exc:
            if exc.code not in (429,500,502,503,504,520,521,522,523,524,530) or attempt==retries:
                raise DataUnavailable(f'Provider returned HTTP {exc.code}; cached data remains available.') from exc
            retry_after = exc.headers.get('Retry-After') if exc.headers else None
            if retry_after:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    try:
                        delay = max(delay, parsedate_to_datetime(retry_after).timestamp()-time.time())
                    except (ValueError, TypeError, OverflowError):
                        pass
            if delay > 60:
                raise DataUnavailable(f'Provider returned HTTP {exc.code}; Retry-After exceeds 60 seconds. Resume later; cached data retained.') from exc
            logging.getLogger(__name__).warning('Provider HTTP %s; retry %s/%s in %.1fs', exc.code, attempt+1, retries, delay)
        except (URLError,TimeoutError,ValueError,OSError) as exc:
            if attempt==retries:
                reason = getattr(exc,'reason',exc)
                if isinstance(exc,ValueError):
                    message='The service returned an unreadable response.'
                elif isinstance(reason,TimeoutError):
                    message='The service took too long to respond.'
                elif isinstance(reason,PermissionError):
                    message='This server cannot open a network connection to the service.'
                else:
                    message='The service could not be reached after retrying.'
                raise DataUnavailable(message) from exc
        time.sleep(delay)
    raise DataUnavailable('Provider unavailable.')

def age_days(value, today=None):
    return ((today or now_ist().date())-date.fromisoformat(value[:10])).days

def positive(value):
    try:
        number=float(value)
        return number if math.isfinite(number) and number>0 else None
    except (ValueError,TypeError):
        return None

def recent(timestamp, seconds):
    try:
        return 0 <= (now_ist()-datetime.fromisoformat(timestamp)).total_seconds() < seconds
    except (ValueError, TypeError):
        return False


def weather(district, force=False, root=DATA):
    if district not in COORDS: raise ValueError('Choose a valid district.')
    path=Path(root)/'weather'/f'{key(district)}.json'
    saved=read_json(path)
    attempt_path=Path(root)/'weather_attempts'/f'{key(district)}.json'
    prior=read_json(attempt_path,{})
    if saved and not force and recent(saved.get('fetched_at'),1800):
        if prior.get('status')=='failed':
            return {**saved,'cache_status':'stale cache','stale':True,'warning':prior.get('error')}
        return {**saved,'cache_status':'cached','stale':False}
    latitude,longitude=COORDS[district]
    params={'latitude':latitude,'longitude':longitude,'current':'temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m',
            'daily':'temperature_2m_mean,precipitation_sum,precipitation_probability_max','forecast_days':7,'timezone':'Asia/Kolkata'}
    url='https://api.open-meteo.com/v1/forecast?'+urlencode(params)
    try:
        raw=fetch_json(url,timeout=6,retries=1)
        current=raw.get('current') or {}
        daily=raw.get('daily') or {}
        if not isinstance(current,dict) or not isinstance(daily,dict):
            raise DataUnavailable('Open-Meteo returned invalid weather fields.')
        dates=daily.get('time')
        if not isinstance(dates,list) or not all(isinstance(v,list) and len(v)==len(dates) for v in daily.values()):
            raise DataUnavailable('Open-Meteo returned an incomplete forecast.')
        if not current.get('time') or not daily.get('time'): raise DataUnavailable('Weather provider returned no observations.')
        for field in ('temperature_2m','relative_humidity_2m'):
            try:
                valid=math.isfinite(float(current.get(field)))
            except (ValueError,TypeError):
                valid=False
            if not valid:
                raise DataUnavailable('Weather provider returned incomplete current conditions.')
        result={'district':district,'coordinates':[latitude,longitude],'location_note':'Approximate district headquarters, not a farm sensor.',
                'source':'Open-Meteo','source_url':'https://open-meteo.com/','request_url':url,
                'fetched_at':now_ist().isoformat(),'observed_at':current['time'],'current':current,
                'forecast':[{k:v[i] for k,v in daily.items()} for i in range(len(daily['time']))],
                'units':raw.get('current_units',{}),'forecast_units':raw.get('daily_units',{}),
                'cache_status':'fetched','stale':False,'data_kind':'Modelled weather and forecast; not station observations.'}
        archive_weather_observation(result,root)
        save_json(attempt_path,dict(status='ok',attempted_at=result['fetched_at']))
        save_json(path,result); return result
    except DataUnavailable as exc:
        save_json(attempt_path,dict(status='failed',attempted_at=now_ist().isoformat(),error=str(exc)))
        if saved: return {**saved,'cache_status':'stale cache','stale':True,'warning':str(exc)}
        raise

def normalize_daily(raw, today=None, provider_unit=None, diagnostics=None, provider_source_url=None):
    rows=[]; today=today or now_ist().date()
    drops=Counter(); unknown_crops=Counter(); unknown_districts=Counter(); unresolved_products=Counter()
    meta=raw.get('meta') if isinstance(raw.get('meta'),dict) else {}
    source=meta.get('source')
    source_url=provider_source_url or (source.get('url') if isinstance(source,dict) else None)
    records=raw.get('data',raw.get('records',[]))
    if not isinstance(records,list): raise DataUnavailable('Market provider returned an invalid record list.')
    for item in records:
        if not isinstance(item,dict):
            drops['invalid_record']+=1; continue
        if key(item.get('state','')) != 'karnataka':
            drops['outside_karnataka']+=1; continue
        crop=COMMODITY_NAMES.get(key(item.get('commodity','')))
        if not crop:
            if key(item.get('commodity','')) in PADDY_NAMES:
                drops['unverified_paddy_yield_mapping']+=1
                unresolved_products[str(item.get('commodity',''))]+=1
                continue
            drops['unmatched_commodity']+=1
            unknown_crops[str(item.get('commodity',''))]+=1
            continue
        district=DISTRICT_NAMES.get(key(item.get('district','')))
        if not district:
            drops['unmatched_district']+=1
            unknown_districts[str(item.get('district',''))]+=1
            continue
        try:
            stamp=item.get('date') or item.get('arrival_date','')
            stamp=datetime.strptime(stamp,'%d/%m/%Y').date() if '/' in stamp else date.fromisoformat(stamp[:10])
        except (ValueError,TypeError):
            drops['invalid_date']+=1; continue
        if stamp>today:
            drops['future_date']+=1; continue
        try:
            lo=positive(item.get('min_price')); hi=positive(item.get('max_price')); price=positive(item.get('modal_price'))
            if not price or not lo or not hi:
                drops['invalid_price']+=1; continue
            if not lo<=price<=hi:
                drops['invalid_price_order']+=1; continue
            supplied_unit = item.get('price_unit') or item.get('unit') or item.get('unit_of_price')
            note = str(meta.get('note', '')).lower()
            declared_unit = provider_unit or ('INR/quintal' if 'quintal' in note and 'rupee' in note else None)
            factor = mass_unit(supplied_unit or declared_unit)
            origin = 'record' if supplied_unit and factor is not None else 'provider_declared'
            if factor is None:
                origin = 'unsupported'
            row = {'crop':crop,'date':stamp.isoformat(),'district':district,
                         'market':str(item.get('market','')),'commodity':str(item['commodity']),
                         'variety':str(item.get('variety','')),'grade':str(item.get('grade','')),
                         'modal_price':price * (factor or 1), 'min_price':lo * (factor or 1), 'max_price':hi * (factor or 1),
                         'unit':'INR/quintal' if factor is not None else str(supplied_unit or 'Unknown'),
                         'original_unit':str(supplied_unit or declared_unit or 'Unknown'), 'unit_origin':origin,
                         'provider_source_url':source_url,
                         'unit_evidence_source':ARECANUT_UNIT_SOURCE if crop=='Arecanut' and source_url==AGMARKNET_RESOURCE and factor==1 else None,
                         'policy_version':POLICY_VERSION}
            row['quality'] = review_record(row)
            if (today-stamp).days > 7:
                row['quality']['issues'].append('Quote is outside the seven-day eligibility window.')
                row['quality']['eligible']=False
            rows.append(row)
        except (ValueError,TypeError): drops['invalid_record']+=1
    unique={tuple(r[k] for k in ('crop','date','district','market','commodity','variety','grade')):r for r in rows}
    drops['duplicate']=len(rows)-len(unique)
    rows=list(unique.values())
    if diagnostics is not None:
        diagnostics.update(raw_record_count=len(records), normalized_record_count=len(rows),
                           policy_version=POLICY_VERSION, screened_at=now_ist().isoformat(),
                           eligible_record_count=sum(r['quality']['eligible'] for r in rows),
                           dropped_record_count=sum(drops.values()), drop_reasons=dict(drops),
                           unmatched_commodities=dict(unknown_crops), unmatched_districts=dict(unknown_districts),
                           unresolved_products=dict(unresolved_products),
                           screening_reasons=dict(Counter(issue for r in rows for issue in r['quality']['issues'])))
    return rows,sum(drops.values())

def refresh_daily(force=False, root=DATA):
    path=Path(root)/'daily_prices.json'; saved=read_json(path)
    api_key=configured_api_key()
    previous=read_json(Path(root)/'daily_last_attempt.json',{})
    if not force and previous.get('keyed_provider')==bool(api_key):
        if previous.get('status')=='failed' and recent(previous.get('attempted_at'),300):
            raise DataUnavailable(previous['error'])
        if previous.get('status') in ('no_matches','no_eligible') and recent(previous.get('attempted_at'),900):
            return {**(saved or {}),'refresh_status':previous['status']}
        if saved and previous.get('status')=='ok' and recent(saved.get('fetched_at'),3600):
            return saved
    if api_key:
        url='https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070?'+urlencode({'api-key':api_key,'format':'json','filters[state]':'Karnataka','limit':10000})
        provider='Agmarknet / data.gov.in'; public_url='https://www.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070'
    else:
        url='https://api.dharun.dev/v1/mandi?'+urlencode({'state':'Karnataka','limit':1000})
        provider='Agmarknet via India API'; public_url='https://api.dharun.dev/docs/mandi'
    attempt_path=Path(root)/'daily_last_attempt.json'
    diagnostics={}
    try:
        raw=fetch_json(url,timeout=6,retries=1)
        if api_key:
            # Retain only public record fields and counts, never echoed query metadata.
            raw={k:raw[k] for k in ('records','total','count') if k in raw}
        if not isinstance(raw.get('data',raw.get('records')),list):
            raise DataUnavailable('The mandi service returned no price table. Please check the configured provider.')
        archive = dict(raw, archive_provider='data.gov.in' if api_key else 'India API')
        save_json(Path(root)/'raw'/('daily_'+now_ist().strftime('%Y%m%d_%H%M%S_%f')+'.json'),archive)
        rows,rejected=normalize_daily(raw,provider_unit='INR/quintal' if api_key else None,
                                      diagnostics=diagnostics,
                                      provider_source_url=AGMARKNET_RESOURCE if api_key else None)
    except DataUnavailable as exc:
        save_json(attempt_path,dict(source=provider,attempted_at=now_ist().isoformat(),
                  status='failed',error=str(exc),keyed_provider=bool(api_key)))
        raise
    # Show dated market observations outside the planning catalogue separately.
    meta=raw.get('meta') if isinstance(raw.get('meta'),dict) else {}
    note=str(meta.get('note','')).lower()
    extra=[]
    for item in raw.get('data',raw.get('records',[])):
        if not isinstance(item,dict) or key(item.get('state'))!='karnataka': continue
        commodity=item.get('commodity')
        district=DISTRICT_NAMES.get(key(item.get('district')))
        if not commodity or not district or key(commodity) in COMMODITY_NAMES: continue
        unit=item.get('price_unit') or item.get('unit') or item.get('unit_of_price')
        if unit and mass_unit(unit)!=1: continue
        if not unit and not api_key and not ('quintal' in note and 'rupee' in note): continue
        stamp=item.get('date') or item.get('arrival_date')
        try:
            day=datetime.strptime(stamp,'%d/%m/%Y').date() if '/' in stamp else date.fromisoformat(stamp[:10])
        except (ValueError,TypeError): continue
        lo,price,hi=(positive(item.get(k)) for k in ('min_price','modal_price','max_price'))
        if not all((lo,price,hi)) or not lo<=price<=hi or not 0<=(now_ist().date()-day).days<=7: continue
        extra.append(dict(commodity=commodity,market=item.get('market'),district=district,date=day.isoformat(),price=price))
    diagnostics['other_quotes']=extra[:12]
    diagnostics.update(source=provider, fetched_at=now_ist().isoformat(), keyed_provider=bool(api_key))
    save_json(Path(root)/'daily_diagnostics.json',diagnostics)
    eligible=diagnostics['eligible_record_count']
    outcome='ok' if eligible else ('no_eligible' if rows else 'no_matches')
    save_json(attempt_path,dict(source=provider,attempted_at=diagnostics['fetched_at'],
              status=outcome,keyed_provider=bool(api_key)))
    logging.getLogger(__name__).info('Daily feed diagnostics: %s', json.dumps(diagnostics))
    if not eligible:
        # A successful empty or inapplicable report must not erase usable prices.
        return {**(saved or {}),'refresh_status':outcome}
    count=meta.get('total',raw.get('total',diagnostics['raw_record_count']))
    try: count=int(count)
    except (ValueError,TypeError): count=diagnostics['raw_record_count']
    result={'source':provider,'source_url':public_url,'fetched_at':now_ist().isoformat(),
            'latest_date':max(r['date'] for r in rows),'records':rows,'rejected_rows':rejected,
            'flagged_rows':sum(not r['quality']['eligible'] for r in rows), 'policy_version':POLICY_VERSION,
            'provider_total':count,'possibly_truncated':count>diagnostics['raw_record_count'],
            'diagnostics':diagnostics,
            'attribution':'Agmarknet, Directorate of Marketing & Inspection; Government Open Data License - India.',
            'provider_meta':meta,'scope':'Reporting Karnataka markets; availability varies by crop and day.'}
    # Store raw public payload, never a URL containing a credential.
    save_json(path,result)
    return result

def review_daily_rows(records):
    reviewed = []
    for row in records:
        row=dict(row)
        district=DISTRICT_NAMES.get(key(row.get('district','')))
        if district: row['district']=district
        quality = review_record(row)
        if not district:
            quality['issues'].append('District name is unmatched; quote is excluded from district and statewide calculations.')
        try:
            if not 0 <= age_days(row['date']) <= 7:
                quality['issues'].append('Quote is outside the seven-day eligibility window.')
            low, high, modal = (positive(row.get(k)) for k in ('min_price', 'max_price', 'modal_price'))
            if not all((low, high, modal)) or not low <= modal <= high:
                quality['issues'].append('Invalid min/modal/max price relationship.')
        except (ValueError, TypeError, KeyError):
            quality['issues'].append('Invalid quote date or price fields.')
        quality['eligible'] = not quality['issues']
        reviewed.append({**row, 'quality':quality})
    return reviewed


def quote_issues(crop, root=DATA):
    rows = review_daily_rows([r for r in read_json(Path(root)/'daily_prices.json',{}).get('records',[]) if r.get('crop') == crop])
    return sorted({issue for row in rows for issue in row['quality']['issues']})


def data_warnings(district, root=DATA):
    """Persist fetch failures into result snapshots, including model-only cards."""
    root=Path(root); warnings=[]
    daily=read_json(root/'daily_prices.json',{})
    attempt=read_json(root/'daily_last_attempt.json',{})
    if attempt.get('attempted_at','') >= daily.get('fetched_at',''):
        if attempt.get('status')=='failed':
            warnings.append('Mandi refresh failed. '+attempt.get('error','Check the provider.'))
        elif attempt.get('status') in ('no_matches','no_eligible'):
            warnings.append('The latest Karnataka report had no usable prices for supported crops.')
    attempt=read_json(root/'weather_attempts'/f'{key(district)}.json',{})
    if attempt.get('status')=='failed':
        warnings.append('Old weather data: latest '+district+' weather refresh failed at '+attempt.get('attempted_at','unknown time')+'. District reference climate inputs are not live weather.')
    return warnings


@lru_cache(maxsize=12)
def _archive_by_district(paths, today):
    # Keep the most recent report for each crop and district. A newer
    # rejected quote must not be silently replaced by a superseded one.
    by_pair = {}
    for path in paths:
        raw = read_json(path)
        if not isinstance(raw,dict):
            continue
        keyed = raw.get('archive_provider') == 'data.gov.in'
        try:
            fmt = 'daily_%Y%m%d_%H%M%S' + ('_%f' if path.stem.count('_')==3 else '')
            fetched = datetime.strptime(path.stem,fmt)
            rows,_ = normalize_daily(raw,today=today,
                provider_unit='INR/quintal' if keyed else None,
                provider_source_url=AGMARKNET_RESOURCE if keyed else None)
        except (DataUnavailable, ValueError):
            continue
        for row in rows:
            pair = (row['district'],row['crop'])
            stamp = (row['date'], fetched)
            if pair not in by_pair or stamp > by_pair[pair][0]:
                by_pair[pair] = (stamp, [])
            if stamp == by_pair[pair][0] and row['quality']['eligible']:
                by_pair[pair][1].append(dict(row, archived_at=fetched.isoformat()+'+05:30',
                    archived_source='Agmarknet / data.gov.in' if keyed else 'Agmarknet via India API'))
    return by_pair


def archived_local(district, current, root=DATA):
    today = now_ist().date()
    days = {(today-timedelta(days=i)).strftime('%Y%m%d') for i in range(8)}
    paths = sorted(p for p in (Path(root)/'raw').glob('daily_*.json') if p.name[6:14] in days)
    current_crops = {r['crop'] for r in current if r.get('district')==district}
    grouped = _archive_by_district(tuple(paths), today)
    return [row for (place,crop),(_,rows) in grouped.items()
            if place == district and crop not in current_crops for row in rows]


def quote(crop,district,root=DATA):
    data=read_json(Path(root)/'daily_prices.json',{})
    reviewed=review_daily_rows([r for r in data.get('records',[]) if r.get('crop')==crop])
    records=[r for r in reviewed if r['quality']['eligible']]
    local=[r for r in records if r['district']==district]
    if not local:
        local=[r for r in archived_local(district,reviewed,root) if r['crop']==crop]
        if local:
            data=dict(source=local[0]['archived_source'],source_url=AGMARKNET_RESOURCE,
                      fetched_at=local[0]['archived_at'])
    if not local and not records: return None
    scoped=local or records; latest=max(r['date'] for r in scoped)
    scoped=[r for r in scoped if r['date']==latest]
    # Do not average different products, varieties or grades. Choose the most
    # represented compatible group; use a deterministic lexical tie-break.
    groups={}
    for row in scoped:
        identity=tuple(key(row.get(k,'')) for k in ('commodity','variety','grade'))
        groups.setdefault(identity,[]).append(row)
    identity=sorted(groups, key=lambda k:(-len(groups[k]), k))[0]
    group_count=len(groups); scoped=groups[identity]
    warnings=sorted({warning for r in scoped for warning in r['quality']['warnings']})
    if local and local[0].get('archived_at'):
        warnings.append('Earlier district report from the saved archive. Check the date and current local price.')
    if not local: warnings.append('Statewide fallback: no eligible district quote.')
    if group_count>1: warnings.append('Other varieties/grades were excluded from this quote group.')
    warnings.append('Reference yield product/grade equivalence has not been independently verified.')
    if age_days(latest)>0:
        warnings.append(f'Old data: reported quote is {age_days(latest)} day(s) old; observation date {latest}, not a live trading price.')
    # Median within a single commodity/variety/grade, not volume weighted.
    return {'price':median(r['modal_price'] for r in scoped),'price_kind':'Reported daily mandi price',
            'price_source':data['source'],'price_source_url':data['source_url'],'price_date':latest,
            'price_scope':district if local else 'Karnataka fallback (no district quote)',
            'quote_count':len(scoped),'market_names':', '.join(sorted({r['market'] for r in scoped})[:4]),
            'price_status':'recent' if age_days(latest)<=2 else 'delayed', 'price_fetched_at':data['fetched_at'],
            'quote_age_days':age_days(latest),
            'price_basis':'Reported market prices', 'price_confidence':'Low confidence' if warnings else 'Screened quote',
            'price_warnings':warnings, 'price_variety':scoped[0]['variety'], 'price_grade':scoped[0]['grade'],
            'quote_low':min(r['min_price'] for r in scoped), 'quote_high':max(r['max_price'] for r in scoped)}

def month_back(year,month,offset):
    number=year*12+month-1-offset
    return number//12,number%12+1

def cached_month_report(crop,year,month,root=DATA):
    path=Path(root)/'raw'/'monthly'/f'{key(crop)}_{year}_{month:02d}.json'
    saved=read_json(path)
    if not saved or not isinstance(saved.get('payload',{}).get('rows'),list): return None
    period=f'{year}-{month:02d}'
    # A current-month snapshot must be refreshed once that month has closed.
    complete=period < saved.get('fetched_at','')[:7]
    recent_partial=period == now_ist().strftime('%Y-%m') and time.time()-path.stat().st_mtime<86400
    return saved if complete or recent_partial else None


def fetch_month(crop,year,month,force=False,root=DATA):
    path=Path(root)/'raw'/'monthly'/f'{key(crop)}_{year}_{month:02d}.json'
    saved=cached_month_report(crop,year,month,root)
    if saved and not force: return saved
    params={'report_mode':'Districtwise','commodity':CROPS[crop],'year':year,'month':month,'state':16,'district':0,'export':'false'}
    url='https://api.agmarknet.gov.in/v1/price-trend/wholesale-prices-monthly?'+urlencode(params)
    raw=fetch_json(url)
    if not isinstance(raw.get('rows'),list): raise DataUnavailable('Agmarknet returned no monthly report rows.')
    result={'source':'Agmarknet official monthly report','source_url':url,'fetched_at':now_ist().isoformat(),
            'requested_month':f'{year}-{month:02d}','crop':crop,'payload':raw}
    save_json(path,result); return result

def monthly_records(report):
    records=[]
    for row in report['payload']['rows']:
        district=DISTRICT_NAMES.get(key(row.get('district','')))
        if not district: continue
        for column,value in row.items():
            if not column.startswith('prices_') or positive(value) is None: continue
            # Aggregate monthly nut/coffee reports cannot establish product and
            # record-level mass-unit equivalence. Do not train on those values.
            if report['crop'] in STRICT_PRODUCTS | UNVERIFIED_YIELD_PRODUCTS or price_problem(report['crop'], value): continue
            try:
                _,month,year=column.split('_')
                number=list(calendar.month_name).index(month.title())
                period=f'{int(year):04d}-{number:02d}'
                if period>now_ist().strftime('%Y-%m'): continue
                records.append({'crop':report['crop'],'district':district,'period':period,'price':float(value),
                                'source':report['source'],'fetched_at':report['fetched_at']})
            except (ValueError,IndexError): continue
    return records

def monthly_quote(crop,district,root=DATA):
    if crop in STRICT_PRODUCTS | UNVERIFIED_YIELD_PRODUCTS: return None
    data=read_json(Path(root)/'monthly_prices.json',{})
    rows=[r for r in data.get('records',[]) if r['crop']==crop]
    local=[r for r in rows if r['district']==district]
    rows=local or rows
    if not rows: return None
    period=max(r['period'] for r in rows)
    y,m=map(int,period.split('-'))
    if now_ist().year*12+now_ist().month-y*12-m>2: return None
    values=[r['price'] for r in rows if r['period']==period]
    return {'price':median(values),'price_kind':'Monthly wholesale average (month-to-date)' if period==now_ist().strftime('%Y-%m') else 'Monthly wholesale average',
            'price_source':'Agmarknet official monthly report','price_source_url':'https://agmarknet.gov.in/',
            'price_date':period,'price_scope':district if local else 'Median of reporting Karnataka districts',
            'quote_count':len(values),'market_names':'District aggregate, not an individual mandi',
            'price_status':'monthly','price_fetched_at':data.get('fetched_at','')}

def status(root=DATA):
    daily=read_json(Path(root)/'daily_prices.json',{})
    monthly=read_json(Path(root)/'monthly_prices.json',{})
    weather_records=read_json(Path(root)/'weather_observations.json',[])
    return {'daily':{k:v for k,v in daily.items() if k not in ('records','provider_meta')},
            'daily_records':len(daily.get('records',[])), 'daily_crops':sorted({r['crop'] for r in daily.get('records',[])}),
            'monthly_records':len(monthly.get('records',[])), 'monthly_fetched_at':monthly.get('fetched_at'),
            'monthly_range':[min((r['period'] for r in monthly.get('records',[])),default=None),max((r['period'] for r in monthly.get('records',[])),default=None)],
            'weather_observations':len(weather_records) if isinstance(weather_records,list) else 0}
