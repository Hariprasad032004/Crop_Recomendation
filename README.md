# Karnataka Crop Advisor

A Flask field planner for Karnataka. Crop fit, price provenance and uncertain returns are shown separately. The application uses Python, Jinja, SQLite, CSS and plain JavaScript.

## December 27 reliability update

See [the economics and data review](HariPrasad/ECONOMICS_REVIEW.md) for the conditional ₹2,441/q paddy comparison, statewide cost/yield labels, Onion unit check, feed diagnostics and independent metric verification. Monthly history now has 161/161 reports; the refreshed comparison uses 2,668 examples across 17 crops and 31 districts. Rice market prices are excluded until the reference yield is identified as paddy or milled rice. The public proxy recovered after HTTP 530. Testing direct data.gov.in access still requires a configured key.

## Comparison, graphs and evaluated training

After signing in, choose **Comparison & Graphs** in the navigation (`/comparison`). **Train & refresh graphs** audits the original selected `crop.csv`, creates a separate cleaned copy, runs chronological evaluation and refreshes the graphs. Check **Fetch fresh API test data** to fetch daily prices and Belagavi/Udupi/Kodagu weather into the run's isolated `api_snapshot` directory. Historical price evaluation reads a snapshot of the existing monthly archive. Comparison jobs never update the production API cache, source CSV, saved reports, price/yield/cost references or model files. Only one comparison job runs at a time per server process; failed runs retain the previous completed results.

Local SVG charts show record disposition, held-out classifier metrics, validation across years, per-crop F1, a model-selectable confusion matrix, historical price errors, actual versus predicted monthly prices and current API quotes versus original-model seasonal scenarios. CSV/JSON downloads include exact metrics, the cleaned evaluation dataset and correction/review logs. Graphs support SVG export and the page supports Print / PDF. No chart CDN is required.

`comparison.py` evaluates Logistic Regression, the original Random Forest architecture, Extra Trees, XGBoost and CatBoost using the same source features and split rows. The Random Forest clones the original model's parameters (200 trees, unrestricted depth, minimum leaf size 1) and retains its category encoders; it is fitted afresh on earlier years for evaluation. Other classifiers use one-hot categories. Numeric imputation is fitted inside training folds. Three expanding-year validation folds select a model; the latest supplied year is held out from fitting. The original saved model's historical training split is not verified, so its predictions on potentially seen source rows are not advertised as independent accuracy. Crop labels still require field verification.

`dataset_audit.py` normalizes exact known names/aliases, quarantines unknown labels, impossible measurements and exact-input label conflicts, and retains the earliest duplicate feature/label record. It never relabels a crop to agree with a model. Unused missing MSP values are retained as unknown, not fabricated. The original 8,000 rows currently have no missing crop-training values, duplicates or conflicting labels; 2,560 MSP cells are missing but are not crop-classifier inputs. All 8,000 rows are retained. The latest original-architecture refit achieved 90.22% held-out accuracy and 89.64% macro F1; this reflects the evaluated model configuration, not newly verified field labels.

`live_evaluation.py` tests the original saved models on an isolated current API snapshot. Quote screening is reused, and the original price model's outputs for all three season inputs are displayed beside observed quotes. These are descriptive gaps, not matched future-price forecast errors. Current-weather probes replace only temperature/humidity; soil and seasonal rainfall stay at reference values. These are stress/compatibility probes, not crop-accuracy tests: the APIs supply no verified crop-success labels. Failed refreshes and stale observations remain explicitly identified.

Price evaluation reuses `training.train_market`: complete monthly history, lag features, chronological validation and final test months, Random Forest versus last-month persistence. It reports MAE/RMSE in INR/quintal, MAPE and R² rather than misleading regression “accuracy”. Partial history and missing metrics are disclosed. These benchmark artifacts are saved under `HariPrasad/models/trained/comparisons/`; they do not overwrite the active recommendation release.

To reproduce from PowerShell:

```powershell
.\.venv-local\Scripts\python.exe HariPrasad\comparison.py --refresh-live
```

The December 27, 2026 run evaluated 8,000 labelled rows, with 1,114 rows held out in 2026. Test accuracies: Random Forest 90.22%, XGBoost 89.23%, CatBoost 88.87%, Logistic Regression 87.25%, Extra Trees 86.80%. The refreshed monthly-history evaluation contains 2,668 usable examples across 17 crops and 31 districts; the selected last-month baseline's held-out MAE was ₹490.26/quintal across 719 examples. These are run-specific results, not promises for future data. The history refresh retrieved 161/161 reports. Udupi Moong and Urad examples using the reviewed statewide quoted prices are reported as ₹6,189.82 and ₹17,105.27 per hectare, respectively; those quotes are statewide rather than Udupi observations.

## Run locally on Windows

The repaired local environment uses Python 3.13.5 with the pinned project packages. The copied `.venv` and `.venv314` environments refer to a missing Python installation; use `.venv-local`:

```powershell
cd "D:\3MIT\mgm final modify\Research_Crop-main"
.\.venv-local\Scripts\python.exe HariPrasad\app.py
```

For a fresh environment:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r HariPrasad\requirements.txt
.\.venv\Scripts\python.exe HariPrasad\app.py
```

Open http://127.0.0.1:5000 and create an account. There are no default credentials. Retain the pinned scikit-learn 1.9.0 version and download real Git LFS artifacts rather than pointer files. Model paths are relative to the application, not the shell working directory.

## Recommendation rules

1. Use the **original bundled crop classifier**. It is explicitly pinned in the recommendation function so comparison training or a later release cannot silently switch crop recommendations. Model artifacts and financial formulas are unchanged. The existing live quote/monthly forecast/bundled price fallback order remains in place.
2. Require an **unrounded raw model score of at least 5%**. This is a configurable engineering screening rule (`MIN_RAW_FIT`), not a calibrated success probability or a field-validated agronomic threshold.
3. Display **relative fit**: the class score divided by all class scores in the requested duration, before thresholding. The denominator includes low-score classes. A sole displayed perennial need not have 100% relative fit. Select up to five qualifying candidates per duration.
4. Obtain a screened recent market quote, then an eligible monthly forecast, then a screened bundled price-model estimate. The bundled model receives the current Indian-calendar year. The dataset's last reference year is metadata in `feature_config.json`; inference beyond it is disclosed, not presented as a newly trained model.
5. Price screening and field fit are separate. The field-fit shortlist remains visible even when a usable quote is missing. A usable estimate with zero/negative net return appears in a separate **Price/cost review needed** group, with its signed value and an explicit warning; it is not presented as a profitable recommendation. Missing/out-of-range prices are not fabricated. This applies to every district, including Udupi Rice.
6. **Never rank annuals against perennials or different price bases against each other.** Each duration/price-basis group defaults to **profit low to high**. The selector also offers high-to-low profit, relative fit, and `base net return × relative fit fraction`. Position 1 in ascending order is the lowest return, not the best crop. There is no global best-crop claim.

The results show a fixed **profit per hectare** beside the total for the selected **0.1–1,000 hectares**. Revenue, cultivation, transport and sensitivity totals scale with area. Monetary components are rounded to paise before calculating net profit; the full reference yield (up to six decimals) is retained so displayed inputs reproduce revenue. These are scenario calculations, not precise forecasts of actual farm earnings.

Positive profit below 10% of total cost is marked **Near break-even**. This is a transparent interface screening rule, not an agronomic standard. Such values are retained rather than inflated; the break-even price and downside scenario help expose their fragility. An explicit “Plan crops for [district]” link on the live-data page transfers that district's profile to the planner, avoiding a previously selected district being reused accidentally.

Perennial figures describe a mature plantation's reference harvest. They are not annualized and exclude establishment time. A new planting needs a multi-year cash-flow model before investment comparisons are meaningful.

## Price units, varieties and review guards

`price_policy.py` contains reviewable per-crop INR/quintal bounds. These are deliberately broad engineering guards, **not official current market ranges or MSPs**. Passing a bound does not verify a price. Relevant strict examples: Arecanut 10,000-100,000; mass-priced dehusked Coconut 1,000-12,000 INR/quintal. Change the policy only with product- and unit-specific evidence.

- Explicit mass units are converted (kg ×100, tonne ÷10, quintal unchanged). Count/bag/unknown units are not converted by guessing a weight.
- Coconut and Coffee require a record-level mass unit and a recognized form. Dry Arecanut can also use the identified Agmarknet feed's declared INR/quintal unit, supported by the [DMI table for Udupi](https://sansad.in/getFile/lsapps/loksabhaquestions/annex/189/AU435_Q2doQw.pdf?source=lsapps#page=3). Unknown forms, husk, fresh nuts and ambiguous or count-based Coconut stay excluded.
- Regular crop quotes can retain a declared dataset unit or legacy-cache assumption, with a low-confidence warning. Legacy caches are re-screened at read time; old `unit=INR/quintal` fields cannot bypass strict product rules.
- Quotes are aggregated only within one commodity/variety/grade group. On the latest eligible date, choose the most represented group, with a deterministic lexical tie-break. Other varieties are not averaged into it.
- Prefer eligible district quotes, otherwise disclose a Karnataka fallback. A rejected row is still visible on the data page with reasons. Recent means at most seven days old.
- Monthly aggregate data cannot establish the required nut/coffee product equivalence and is excluded from those products' training/inference. All price sources are checked against the bounds.
- Fallback estimates show **Low confidence**, an assumed ±20% price range, source and quality notes. Dated official MSP comparisons are separate scenarios; dataset support-price inputs are never described as official MSPs or used to clamp the selected price.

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

The ±20% scenarios are **sensitivity assumptions, not confidence intervals**. Cultivation cost stays fixed; transport varies with harvested quantity. Area controls scale the base values and both range endpoints. Every result labels yields/costs as statewide references fixed per crop across districts; no verified district farm budgets are supplied. Transport is explicitly treated as an additional cost. Review source accounting before applying real farm budgets.

The selected season affects model inputs but does not turn a current quote into a harvest-price forecast. Presets already set district, season and duration together; regression tests verify that behavior. Zone/soil selections inconsistent with the district preset raise warnings without overwriting actual field inputs.

## District and seasonal comparisons

Climate auto-fill uses seasonal mean temperature, rainfall and humidity from the supplied records for 83 of the 93 district and season combinations. The other ten use the labelled district fallback. Changing season leaves soil and irrigation entries intact.

The ranked estimate keeps statewide reference yields and costs. Each crop card lets you compare district medians or enter a local price, saleable yield, cultivation cost and transport rate. Historical medians need ten valid records spanning three years, first for the season and then pooled across seasons. This threshold is a display rule. The values are unverified and include different price years. Interactive edits are temporary and do not alter a saved snapshot. Earlier daily reports can fill local gaps for up to seven days, with the original dates.

On Comparison & Graphs, select any classifier to see correct predictions, test counts and training coverage by district. The Rice section separately evaluates five price methods with 2023 through 2025 validation and a 2026 test. No price method is deployed by this comparison.

### Adding training records

Use [the training template](HariPrasad/field_training_template.csv) for independently reviewed, de-identified field observations with actual crop labels. Follow the categories and units in crop.csv. The optional CLI adds them only to comparison training. Each fold sees observations only from earlier years. It rejects incomplete rows, duplicate inputs, overlapping IDs and years outside the existing development period. The validation and test sets stay fixed. The website training button uses the original dataset.

```powershell
.\.venv-local\Scripts\python.exe HariPrasad\comparison.py --extra-training .\tmp\reviewed_fields.csv
.\.venv-local\Scripts\python.exe HariPrasad\verify_evaluation.py
```

## Live data and training

Sign in and open **Live data** to check both Open-Meteo weather and reported mandi prices. **Fetch latest data** bypasses the normal cache. Daily reports and modelled weather can succeed independently. A successful report with no eligible crops keeps the prior quotes and their original dates. Quotes older than seven days expire. The district table, other Karnataka markets and observations outside the planner are separate.

For direct data.gov.in access, set `DATA_GOV_IN_API_KEY` in the server environment or an ignored `.env` file at the repository root or inside `HariPrasad`. Keep the key private. Without a key the public proxy is used. Caches and public observations live under `HariPrasad/data/live/`. Automatic refresh checks wait five minutes after a mandi failure and fifteen minutes after an empty or ineligible report. The latest diagnostics list raw counts, unmatched names, pending paddy products and screening reasons.

The monthly benchmark remains inactive in the planner. In a release that selects persistence, the displayed price is the last completed month's observation. For a dated Udupi walkthrough and price checks see [Economics and data review](HariPrasad/ECONOMICS_REVIEW.md).

Current weather is **not automatically written into climate-average inputs**. In particular, current/weekly rain cannot stand in for the training dataset's rainfall total. Weather prefill needs a defined, matching aggregation period and suitable history; that enhancement remains deferred.

```powershell
.\.venv-local\Scripts\python.exe HariPrasad\pipeline.py --fetch --train
```

Training is explicit. Monthly models require completed history, chronological train/validation/test splits, and comparison against last-month persistence. All crop classes/features must match the application's encoder schema. The CLI publishes a release only after both stages finish. New releases use compressed model files, with legacy uncompressed releases supported. Monthly price inference can use this release; crop recommendations remain pinned to the original bundled classifier. Comparison-page training publishes separate evaluation artifacts only.

Weather and market prices do not provide crop-success labels. Crop training still uses the supplied labelled CSV; its provenance is not independently established. Monthly price training requires adequate history and will fail clearly when it is unavailable.

## Smaller model artifacts

The bundled model loader prefers `.pkl.gz` files and supports original `.pkl` files. Compression preserves every model parameter and prediction; it does not prune or retrain trees.

```powershell
.\.venv-local\Scripts\python.exe HariPrasad\compress_models.py
```

In this workspace compression reduced the classifier from 103,425,707 to 10,116,528 bytes and regressor from 116,294,711 to 27,968,354 bytes. Originals are retained as backups; deploy the compressed pair plus encoders/config/reference files. Keeping both pairs in the workspace does not reduce total local storage. Only load trusted model files.

## Saved reports and account recovery

Each completed calculation is automatically saved to the signed-in user's SQLite account. **Saved reports** reopens immutable values without refreshing market data or rerunning models. Accounts cannot access another user's report by guessing its URL. The report records timestamp, inputs, exclusions, model source and price provenance.

Accounts and reports are in the repository-root `instance/accounts.sqlite3`; the generated session key is beside it. Back up this private directory. Tests use isolated copies and do not create test users or reports in the normal database.

The local recovery flow uses administrator-issued links. After independently verifying account ownership, an administrator can run:

```powershell
.\.venv-local\Scripts\python.exe -m flask --app HariPrasad/app.py issue-reset person@example.com
```

Share the resulting link privately with the verified owner. The random token is stored only as a hash, expires in 15 minutes, and is single-use. A successful reset invalidates existing sessions and all other reset links. The token is carried in the URL fragment to keep it out of ordinary request logs. Use `PUBLIC_BASE_URL` for hosted links. The **Forgot your password?** page explains the administrator process. Automated email delivery and email verification are not configured.

## Tests

```powershell
.\.venv-local\Scripts\python.exe -m pip install -r HariPrasad\requirements-dev.txt
cd HariPrasad
..\.venv-local\Scripts\python.exe -m unittest test_app test_live_data test_correctness -v
..\.venv-local\Scripts\python.exe test_browser.py
```

The suite covers real district/season inference, threshold and group-ranking rules, unsupported units/product forms, quote groups, transport/sensitivity, year rollover, release activation/fallback, report ownership, authentication and reset-token lifecycle. The browser journey checks presets, grouping, alternative ranking views, area/range scaling, saved reports and mobile overflow. Provider calls are mocked in tests; passing tests do not certify external feed uptime or agronomic validity.

## Production WSGI and HTTPS setup

`HariPrasad/serve.py` runs Waitress on **127.0.0.1:8000**, trusts forwarding headers only from one local proxy and validates the public host. `Caddyfile.example` provides an HTTPS reverse proxy configuration. The launcher requires a strong `SECRET_KEY`, `COOKIE_SECURE=1` and an HTTPS `PUBLIC_BASE_URL`. The Flask development server remains for local use.

Install the production dependency, configure your real DNS name and secrets, and then run:

```powershell
.\.venv-local\Scripts\python.exe -m pip install -r HariPrasad\requirements-production.txt
# Set SECRET_KEY securely, COOKIE_SECURE=1, CROP_DOMAIN and PUBLIC_BASE_URL first.
.\.venv-local\Scripts\python.exe HariPrasad\serve.py
# In a separate service/process on the same host:
caddy run --config Caddyfile.example --adapter caddyfile
```

Keep port 8000 private. Configure DNS, inbound HTTPS/ACME access, service supervision and backups on the target host. See [Waitress proxy arguments](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html) and [Caddy automatic HTTPS requirements](https://caddyserver.com/docs/automatic-https). The setup files do not themselves deploy a public site or provision DNS. No public deployment or certificate issuance was performed in this workspace.

The original PDF in `output/pdf/` documents the earlier implementation. Use the current source and this README for the corrected behavior.
