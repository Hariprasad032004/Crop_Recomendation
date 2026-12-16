"""Run: python pipeline.py --fetch --train (or launch from the local data page)."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from live_config import DATA, CROPS, now_ist
from live_data import refresh_daily, weather, fetch_month, monthly_records, month_back, save_json, read_json

def fetch_all(history=True,force=False,progress=lambda text:print(text,flush=True)):
    results={'fetched_at':now_ist().isoformat(),'errors':[]}
    for label,operation in [('Daily mandi prices',lambda:refresh_daily(force=force)),('Udupi weather',lambda:weather('Udupi',force=force))]:
        progress('Fetching '+label+'...')
        try:
            result=operation();results[label]={'status':'ok','fetched_at':result['fetched_at']}
        except Exception as exc:
            results['errors'].append(f'{label}: {exc}');progress(str(exc))
    today=now_ist()
    # Each report supplies requested month, previous month and same month last year.
    offsets=list(range(0,14,2)) if history else [0]
    tasks=[(crop,*month_back(today.year,today.month,offset)) for crop in CROPS for offset in offsets]
    existing=read_json(DATA/'monthly_prices.json',{}).get('records',[])
    keyed={(r['crop'],r['district'],r['period']):r for r in existing}
    def fetch(task):return fetch_month(*task,force=force)
    done=0; good=0
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending={pool.submit(fetch,t):t for t in tasks}
        for future in as_completed(pending):
            task=pending[future];done+=1
            try:
                report=future.result();good+=1
                for row in monthly_records(report): keyed[(row['crop'],row['district'],row['period'])]=row
            except Exception as exc: results['errors'].append(f'{task[0]} {task[1]}-{task[2]:02d}: {exc}')
            if done%10==0 or done==len(tasks):progress(f'Monthly reports {done}/{len(tasks)}; {len(keyed):,} validated district-month prices.')
    if good:
        save_json(DATA/'monthly_prices.json',{'records':sorted(keyed.values(),key=lambda r:(r['crop'],r['district'],r['period'])),
                  'fetched_at':now_ist().isoformat(),'source':'Agmarknet official monthly API','source_url':'https://agmarknet.gov.in/',
                  'period_definition':'Monthly averages; current month is partial and excluded from training.'})
    results.update(monthly_reports_ok=good,monthly_reports_requested=len(tasks),monthly_rows=len(keyed))
    save_json(DATA/'last_fetch.json',results)
    return results

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch',action='store_true');parser.add_argument('--train',action='store_true')
    parser.add_argument('--force',action='store_true');parser.add_argument('--latest-only',action='store_true')
    args=parser.parse_args()
    if not (args.fetch or args.train):parser.error('Choose --fetch and/or --train.')
    if args.fetch:print(json.dumps(fetch_all(history=not args.latest_only,force=args.force),indent=2))
    if args.train:
        from training import train_all
        result=train_all(lambda msg:print(msg,flush=True))
        print(json.dumps(result,indent=2))

if __name__=='__main__':main()
