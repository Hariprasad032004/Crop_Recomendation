"""Run: python pipeline.py --fetch --train (or launch from the local data page)."""
import argparse
import json
import time
from pathlib import Path

from live_config import DATA, CROPS, now_ist
from live_data import refresh_daily, weather, fetch_month, monthly_records, month_back, save_json, read_json, cached_month_report

def fetch_all(history=True,force=False,progress=lambda text:print(text,flush=True),root=DATA,
              request_delay=2, tasks=None, include_live=True):
    root=Path(root)
    results={'fetched_at':now_ist().isoformat(),'errors':[]}
    operations=[('Daily mandi prices',lambda:refresh_daily(force=force,root=root)),('Udupi weather',lambda:weather('Udupi',force=force,root=root))] if include_live else []
    for label,operation in operations:
        progress('Fetching '+label+'...')
        try:
            result=operation()
            results[label]={'status':'stale' if result.get('stale') else result.get('refresh_status','ok'),
                            'fetched_at':result.get('fetched_at')}
        except Exception as exc:
            results['errors'].append(f'{label}: {exc}');progress(str(exc))
    today=now_ist()
    # Each report supplies requested month, previous month and same month last year.
    offsets=list(range(0,14,2)) if history else [0]
    tasks=tasks if tasks is not None else [(crop,*month_back(today.year,today.month,offset)) for offset in offsets for crop in CROPS]
    cached={tuple(task):cached_month_report(*task,root=root) for task in tasks} if not force else {}
    tasks=sorted(tasks,key=lambda task: not bool(cached.get(tuple(task))))
    existing=read_json(root/'monthly_prices.json',{}).get('records',[])
    keyed={(r['crop'],r['district'],r['period']):r for r in existing}
    manifest=read_json(root/'monthly_fetch_progress.json',{}).get('tasks',{})
    good=0; failures=0; stopped=False
    results['tasks']=[]

    def checkpoint():
        save_json(root/'monthly_prices.json',{'records':sorted(keyed.values(),key=lambda r:(r['crop'],r['district'],r['period'])),
                  'fetched_at':now_ist().isoformat(),'source':'Agmarknet official monthly API','source_url':'https://agmarknet.gov.in/',
                  'period_definition':'Monthly averages; current month is partial and excluded from training.'})
        save_json(root/'monthly_fetch_progress.json',{'updated_at':now_ist().isoformat(),'tasks':manifest})

    # A paced single worker avoids amplifying provider rate limits. Each success
    # is checkpointed; completed historical raw reports are reused on resume.
    for index,task in enumerate(tasks):
        crop,year,month=task; task_id=f'{crop}:{year}-{month:02d}'
        entry=dict(crop=crop,year=year,month=month,status='pending')
        if stopped:
            results['tasks'].append(entry)
            continue
        progress(f'Monthly report {index+1}/{len(tasks)}: {task_id}')
        try:
            report=cached.get(tuple(task)) or fetch_month(*task,force=force,root=root)
            rows=monthly_records(report)
            for row in rows: keyed[(row['crop'],row['district'],row['period'])]=row
            entry.update(status='ok',usable_rows=len(rows),reused_cache=bool(cached.get(tuple(task))));good+=1;failures=0
        except Exception as exc:
            entry.update(status='failed',error=str(exc));failures+=1
            results['errors'].append(f'{task_id}: {exc}')
            progress(f'{task_id}: {exc}')
            if failures>=3:
                stopped=True
                progress('Paused after three consecutive provider failures; rerun to resume missing reports.')
        manifest[task_id]={**entry,'attempted_at':now_ist().isoformat()}
        results['tasks'].append(entry)
        checkpoint()
        if index+1<len(tasks) and not stopped and request_delay and not cached.get(tuple(task)):
            time.sleep(request_delay)
    results.update(monthly_reports_ok=good,monthly_reports_requested=len(tasks),monthly_rows=len(keyed),
                   monthly_reports_missing=len(tasks)-good,paused=stopped,
                   monthly_crops=sorted({r['crop'] for r in keyed.values()}))
    save_json(root/'last_fetch.json',results)
    return results

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fetch',action='store_true');parser.add_argument('--train',action='store_true')
    parser.add_argument('--force',action='store_true');parser.add_argument('--latest-only',action='store_true')
    parser.add_argument('--history-only',action='store_true',help='Resume monthly reports without fetching weather or daily prices.')
    args=parser.parse_args()
    if not (args.fetch or args.train):parser.error('Choose --fetch and/or --train.')
    if args.fetch:print(json.dumps(fetch_all(history=not args.latest_only,force=args.force,include_live=not args.history_only),indent=2))
    if args.train:
        from training import train_all
        result=train_all(lambda msg:print(msg,flush=True))
        print(json.dumps(result,indent=2))

if __name__=='__main__':main()
