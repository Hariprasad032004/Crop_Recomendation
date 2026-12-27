"""Descriptive planning scenarios from the supplied records, separate from training."""
WEATHER = {'avg_temperature_c':'avg_temp', 'rainfall_mm':'rainfall', 'humidity_pct':'humidity'}
YIELD = 'expected_yield_quintal_per_ha'
COST = 'cost_of_cultivation_per_ha'
MIN_BUDGET_ROWS = 10


def build_profiles(frame):
    climate, budgets = {}, {}
    frame = frame.drop_duplicates(subset='record_id')
    for (district, season), group in frame.groupby(['district','season']):
        valid = group[list(WEATHER)].dropna()
        if valid.empty:
            continue
        means = valid.mean()
        values = {field:round(float(means[col]), 0 if field=='rainfall' else 1)
                  for col,field in WEATHER.items()}
        climate.setdefault(district,{})[season] = dict(values, rows=len(valid))

    valid = frame[(frame[YIELD]>0) & (frame[COST]>0)]
    for (district, crop), records in valid.groupby(['district','crop']):
        for season in frame.season.unique():
            subset = records[records.season==season]
            result = dict(rows=len(records), season_rows=len(subset), available=False)
            for scope, group in [(season,subset),('all seasons',records)]:
                if len(group)>=MIN_BUDGET_ROWS and group.year.nunique()>=3:
                    result.update(available=True, scope=scope, used=len(group),
                                  start=int(group.year.min()), end=int(group.year.max()),
                                  yield_q=round(float(group[YIELD].median()),2),
                                  cost=round(float(group[COST].median()),2))
                    break
            budgets[district,crop,season] = result
    return climate, budgets
