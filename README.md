# Karnataka Crop Advisor

A Flask field planner for Karnataka. Crop fit, price provenance and uncertain returns are shown separately. The application uses Python, Jinja, SQLite, CSS and plain JavaScript.

## Run locally on Windows

The prepared workspace uses Python 3.14.6:

```powershell
cd D:\Research_Crop-main
.\.venv314\Scripts\python.exe HariPrasad\app.py
```

For a fresh environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r HariPrasad\requirements.txt
.\.venv\Scripts\python.exe HariPrasad\app.py
```

Open http://127.0.0.1:5000 and create an account. There are no default credentials. Retain the pinned scikit-learn 1.9.0 version and download real Git LFS artifacts rather than pointer files. Model paths are relative to the application, not the shell working directory.

## Recommendation rules

1. Use the active validated crop release if available, otherwise the bundled classifier. The report records which model produced its scores. A broken or incompatible release produces an explicit fallback warning.
2. Require an **unrounded raw model score of at least 5%**. This is a configurable engineering screening rule (`MIN_RAW_FIT`), not a calibrated success probability or a field-validated agronomic threshold.
3. Display **relative fit**: the class score divided by all class scores in the requested duration, before thresholding. The denominator includes low-score classes. A sole displayed perennial need not have 100% relative fit. Select up to five qualifying candidates per duration.
4. Obtain a screened recent market quote, then an eligible monthly forecast, then a screened bundled price-model estimate. The bundled model receives the current Indian-calendar year. The dataset's last reference year is metadata in `feature_config.json`; inference beyond it is disclosed, not presented as a newly trained model.
5. Drop candidates without a usable price or with non-positive base net return. Exclusion reasons remain visible. A valid request can return no options.
6. **Never rank annuals against perennials or different price bases against each other.** Each duration/price-basis group defaults to **profit low to high**. The selector also offers high-to-low profit, relative fit, and `base net return × relative fit fraction`. Position 1 in ascending order is the lowest return, not the best crop. There is no global best-crop claim.

The results show a fixed **profit per hectare** beside the total for the selected **0.1–1,000 hectares**. Revenue, cultivation, transport and sensitivity totals scale with area. Monetary components are rounded to paise before calculating net profit; the full reference yield (up to six decimals) is retained so displayed inputs reproduce revenue. These are scenario calculations, not precise forecasts of actual farm earnings.

Positive profit below 10% of total cost is marked **Near break-even**. This is a transparent interface screening rule, not an agronomic standard. Such values are retained rather than inflated; the break-even price and downside scenario help expose their fragility. An explicit “Plan crops for [district]” link on the live-data page transfers that district's profile to the planner, avoiding a previously selected district being reused accidentally.

Perennial figures describe a mature plantation's reference harvest. They are not annualized and exclude establishment time. A new planting needs a multi-year cash-flow model before investment comparisons are meaningful.

## Price units, varieties and review guards

`price_policy.py` contains reviewable per-crop INR/quintal bounds. These are deliberately broad engineering guards, **not official current market ranges or MSPs**. Passing a bound does not verify a price. Relevant strict examples: Arecanut 10,000-100,000; mass-priced dehusked Coconut 1,000-12,000 INR/quintal. Change the policy only with product- and unit-specific evidence.

- Explicit mass units are converted (kg ×100, tonne ÷10, quintal unchanged). Count/bag/unknown units are not converted by guessing a weight.
- Arecanut, Coconut and Coffee require a record-level mass unit and a recognized product form. A dataset-wide “quintal” note does not resolve known product ambiguity. Husk/fresh/unknown arecanut and unspecified/count-based coconut are excluded from calculations.
- Regular crop quotes can retain a declared dataset unit or legacy-cache assumption, with a low-confidence warning. Legacy caches are re-screened at read time; old `unit=INR/quintal` fields cannot bypass strict product rules.
- Quotes are aggregated only within one commodity/variety/grade group. On the latest eligible date, choose the most represented group, with a deterministic lexical tie-break. Other varieties are not averaged into it.
- Prefer eligible district quotes, otherwise disclose a Karnataka fallback. A rejected row is still visible on the data page with reasons. Recent means at most seven days old.
- Monthly aggregate data cannot establish the required nut/coffee product equivalence and is excluded from those products' training/inference. All price sources are checked against the bounds.
- Fallback estimates show **Low confidence**, an assumed ±20% price range, source and quality notes. A model value below the static support-price reference is flagged; it is not clamped to an alleged MSP.

MSP is not an automatic market-price floor and the dataset's generic “Rice” label does not establish equivalence to paddy. The [official MSP table](https://dfpd.gov.in/msp-for-wheat-and-rice/en) distinguishes paddy categories. The [Kerala statistics department's market tables](https://www.ecostat.kerala.gov.in/data-subset/563) also distinguish coconut by count/mass and arecanut product form; those distinctions motivate conservative screening, not a Karnataka price assertion.

## Economics and sensitivity

```text
transport = reference transport per quintal × yield
total cost = reference cultivation cost + transport
revenue = selected price × reference yield
net return = revenue - total cost
BCR = revenue / total cost
margin = net return / revenue × 100
low scenario = (0.8 × price) × (0.8 × yield) - cultivation - transport_per_q × (0.8 × yield)
high scenario = (1.2 × price) × (1.2 × yield) - cultivation - transport_per_q × (1.2 × yield)
```

The ±20% scenarios are **sensitivity assumptions, not confidence intervals**. Cultivation cost stays fixed; transport varies with harvested quantity. Area controls scale the base values and both range endpoints. Reference yields/costs are still static, and transport is explicitly treated as an additional cost. Review source accounting before applying real farm budgets.

The selected season affects model inputs but does not turn a current quote into a harvest-price forecast. Presets already set district, season and duration together; regression tests verify that behavior. Zone/soil selections inconsistent with the district preset raise warnings without overwriting actual field inputs.

## Live data and training

Sign in and open **Live data** to fetch modelled Open-Meteo weather and reported mandi prices. The keyed daily source uses `DATA_GOV_IN_API_KEY`; without it the configured public proxy is used. Caches and archived public observations live under `HariPrasad/data/live/`.

Current weather is **not automatically written into climate-average inputs**. In particular, current/weekly rain cannot stand in for the training dataset's rainfall total. Weather prefill needs a defined, matching aggregation period and suitable history; that enhancement remains deferred.

```powershell
.\.venv314\Scripts\python.exe HariPrasad\pipeline.py --fetch --train
```

Training is explicit. Monthly models require completed history, chronological train/validation/test splits, and comparison against last-month persistence. All crop classes/features must match the application's encoder schema. A release becomes active only after both stages finish. New releases use compressed model files, with legacy uncompressed releases supported. The web app now actually uses the active crop classifier, and monthly price inference uses the same release.

Weather and market prices do not provide crop-success labels. Crop training still uses the supplied labelled CSV; its provenance is not independently established. Monthly price training requires adequate history and will fail clearly when it is unavailable.

## Smaller model artifacts

The bundled model loader prefers `.pkl.gz` files and supports original `.pkl` files. Compression preserves every model parameter and prediction; it does not prune or retrain trees.

```powershell
.\.venv314\Scripts\python.exe HariPrasad\compress_models.py
```

In this workspace compression reduced the classifier from 103,425,707 to 10,116,528 bytes and regressor from 116,294,711 to 27,968,354 bytes. Originals are retained as backups; deploy the compressed pair plus encoders/config/reference files. Keeping both pairs in the workspace does not reduce total local storage. Only load trusted model files.

## Saved reports and account recovery

Each completed calculation is automatically saved to the signed-in user's SQLite account. **Saved reports** reopens immutable values without refreshing market data or rerunning models. Accounts cannot access another user's report by guessing its URL. The report records timestamp, inputs, exclusions, model source and price provenance.

Accounts and reports are in `HariPrasad/instance/accounts.sqlite3`; the generated session key is beside it. Back up this private directory. Tests use isolated copies and do not create test users or reports in the normal database.

The local recovery flow uses administrator-issued links. After independently verifying account ownership, an administrator can run:

```powershell
.\.venv314\Scripts\python.exe -m flask --app HariPrasad/app.py issue-reset person@example.com
```

Share the resulting link privately with the verified owner. The random token is stored only as a hash, expires in 15 minutes, and is single-use. A successful reset invalidates existing sessions and all other reset links. The token is carried in the URL fragment to keep it out of ordinary request logs. Use `PUBLIC_BASE_URL` for hosted links. The **Forgot your password?** page explains the administrator process. Automated email delivery and email verification are not configured.

## Tests

```powershell
.\.venv314\Scripts\python.exe -m pip install -r HariPrasad\requirements-dev.txt
cd HariPrasad
..\.venv314\Scripts\python.exe -m unittest test_app test_live_data test_correctness -v
..\.venv314\Scripts\python.exe test_browser.py
```

The suite covers real district/season inference, threshold and group-ranking rules, unsupported units/product forms, quote groups, transport/sensitivity, year rollover, release activation/fallback, report ownership, authentication and reset-token lifecycle. The browser journey checks presets, grouping, alternative ranking views, area/range scaling, saved reports and mobile overflow. Provider calls are mocked in tests; passing tests do not certify external feed uptime or agronomic validity.

## Production WSGI and HTTPS setup

`HariPrasad/serve.py` runs Waitress on **127.0.0.1:8000**, trusts forwarding headers only from one local proxy and validates the public host. `Caddyfile.example` provides an HTTPS reverse proxy configuration. The launcher requires a strong `SECRET_KEY`, `COOKIE_SECURE=1` and an HTTPS `PUBLIC_BASE_URL`. The Flask development server remains for local use.

Install the production dependency, configure your real DNS name and secrets, and then run:

```powershell
.\.venv314\Scripts\python.exe -m pip install -r HariPrasad\requirements-production.txt
# Set SECRET_KEY securely, COOKIE_SECURE=1, CROP_DOMAIN and PUBLIC_BASE_URL first.
.\.venv314\Scripts\python.exe HariPrasad\serve.py
# In a separate service/process on the same host:
caddy run --config Caddyfile.example --adapter caddyfile
```

Keep port 8000 private. Configure DNS, inbound HTTPS/ACME access, service supervision and backups on the target host. See [Waitress proxy arguments](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html) and [Caddy automatic HTTPS requirements](https://caddyserver.com/docs/automatic-https). The setup files do not themselves deploy a public site or provision DNS. No public deployment or certificate issuance was performed in this workspace.

The original PDF in `output/pdf/` documents the earlier implementation. Use the current source and this README for the corrected behavior.
