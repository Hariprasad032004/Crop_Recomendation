# Economics and data review — 27 December 2026

## Rice and official price comparisons

The supplied `crop_reference.csv` defines Rice yield as **23.89 quintals/ha**, but supplies no paddy/milled-rice definition, milling recovery factor or source citation. The former “Coastal Paddy” preset label was not sufficient evidence; it now says “Coastal Rice”. Paddy equivalence therefore remains **unverified**.

The [official Kharif 2026–27 announcement](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2260618&lang=1&reg=3) gives common paddy MSP as **₹2,441/quintal**. With the app's rounded cultivation cost of ₹48,714.32 and transport cost of ₹1,148.39/ha:

- At ₹2,051.85/q: revenue ₹49,018.70; net **−₹844.01/ha**.
- At ₹2,441/q: revenue ₹58,315.49; conditional net **₹8,452.78/ha**.

The second result is valid only if that yield represents qualifying common paddy. It is a separate comparison, not an assumed sale price. Rice market quotes and monthly forecasts are excluded from profitability until the reference product basis is documented; the bundled Rice scenario remains explicitly low confidence.

`msp.py` supplies dated comparisons for 15 relevant crops, including named product/grade assumptions and source links. [Rabi 2026–27 benchmarks](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2269182&lang=2&reg=48) cover Gram and Wheat. Generic dataset support-price features remain model inputs for compatibility, but are no longer represented as official MSPs. Onion, Tomato and other unmatched products receive no fabricated benchmark.

## Udupi and the Rice price benchmark

With the statewide reference, the break-even price is approximately ₹2,087.18/q. At the original model price the shortfall is ₹35.33/q. Only four supplied Udupi Rice records are Kharif records. Pooling ten records from both available seasons gives district medians of 22.38 q/ha and ₹51,246.13/ha. With the same price and transport rate the conditional net falls to −₹6,401.54/ha. This scenario is separate from the ranked statewide reference.

Of 358 supplied Rice prices, 39 are held out in 2026, with zero Udupi Kharif observations that year. Test mean absolute errors per quintal were ₹165.03 for linear year trend, ₹171.39 for previous year median, ₹172.65 for XGBoost, ₹175.31 for CatBoost and ₹177.74 for the comparison Random Forest regressor. These are independent refits on generic Rice data. The bundled price model's original training split is unknown. The results cannot validate a replacement price for Udupi paddy.

## District economics and Belagavi Onion

Every result labels yield and cultivation cost as **statewide reference estimates, fixed per crop across districts**. No verified district budget was supplied. Prices retain their own source, date, scope and confidence, separate from crop fit.

The original Belagavi Onion scenario reproduces as follows:

| Input or result | Value |
|---|---:|
| Bundled model price | ₹2,727.96/q |
| Reference yield | 132.14 q/ha = 13.214 tonnes/ha |
| Cultivation | ₹74,238.88/ha |
| Transport | ₹48.56/q × 132.14 = ₹6,416.72/ha |
| Revenue | ₹3,60,472.63/ha |
| Net | **₹2,79,817.03/ha** |

No factor-of-ten arithmetic error was found. The result depends on an unverified statewide yield/cost reference and an unvalidated price estimate. Cards now flag net returns above twice total cost for review; this is an engineering screening rule, not evidence of an agronomic outlier. A later cached quote can produce a different scenario; the displayed source identifies which price was used.

## Feed and history checks

- The **26 December** Karnataka archive had 63 rows. Of those, 38 had unmatched commodity names and 2 were paddy with an unresolved yield basis. We recognized 23 and accepted 19 after screening. The log keeps names, districts and reasons for exclusions. Processed pulses and seed products stay distinct from raw grain.
- Two Kundapura dry Arecanut varieties passed screening separately. The identified Agmarknet feed declared rupees per quintal and the [official DMI table, Annexure I](https://sansad.in/getFile/lsapps/loksabhaquestions/annex/189/AU435_Q2doQw.pdf?source=lsapps#page=3) reports Arecanut for Udupi on this basis. Ambiguous Coconut remains excluded.
- At **12:56 IST on 27 December**, the public feed recovered after earlier HTTP 530 failures. It returned one Kustagi APMC Foxtail Millet quote in Koppal at ₹4,144/q. This is a display-only observation. Udupi weather also refreshed. The planner retained the dated 26 December statewide Moong and Urad quotes, yielding **₹6,189.82/ha** and **₹17,105.27/ha**. Ragi and Rice used low-confidence model prices, yielding **₹42,297.65/ha** and **−₹844.01/ha**. These are Kharif annual estimates with statewide reference costs and yields.
- Failed requests and successful reports with no usable prices are logged separately. The Live data page and crop cards show the age and source of saved prices. The monthly method is inactive. A release selecting persistence labels the previous month's observed price explicitly.
- No `DATA_GOV_IN_API_KEY` was configured in the process or user environment. The keyed URL, normalization and credential-free saved metadata were tested with a fixture; a real keyed request still requires the user's key. Do not paste that key into a report or commit it.
- Monthly requests now use exponential retry delays, `Retry-After`, a paced worker, per-request checkpoints and a stop after three consecutive failures. Rerunning reuses completed historical reports and resumes missing ones. A partial current-month snapshot is refreshed after that month closes.
- The resumed run completed **161/161 reports, zero missing, zero errors**, producing **6,220 archived district-month rows**. This does not mean every report contains usable records.
- After product screening and consecutive-month lag requirements, the refreshed evaluation contains **2,668 examples, 17 crops and 31 districts**. Completed months only are used; unverified Rice products and ambiguous nut/coffee aggregates are excluded. The validation-selected last-month baseline achieved held-out MAE **₹490.26/q** on **719 examples**, September–November 2026. These are monthly forecast metrics, not farm-profit accuracy.

## Separate validation and test calculations

Run `20261227_075332_e1dfcd` reproduces Random Forest's:

- Mean validation accuracy: **89.63686419912877%**, averaging 2023, 2024 and 2025 fold accuracies.
- Test macro F1: **89.63812629445142%**, computed independently from 2026 test predictions.

Both round to 89.64%. Their record IDs and evaluation years are disjoint. New runs save separate validation/test prediction CSVs, expose downloads, and show additional decimal places. `verify_evaluation.py` independently recomputes the metrics; its verification JSON is stored beside the evaluation. The comparison remains an evaluation artifact and does not replace the production crop classifier.

## Validation and local run

The full regression suite passed **69 tests**. The Chrome journey passed registration, login/logout, comparison training/charts, crop presets, price grouping, area scaling, saved reports, Rice MSP disclosure, mobile overflow and JavaScript-error checks. A separate audit of 279 district, season and duration combinations (808 seasonal crop results) found no arithmetic or ordering errors.

The copied virtual environments referred to a missing Python installation. Use the repaired `.venv-local` environment from the repository root:

```powershell
.\.venv-local\Scripts\python.exe HariPrasad\app.py
# Resume history, without retraining production models:
.\.venv-local\Scripts\python.exe HariPrasad\pipeline.py --fetch --history-only
# Refresh evaluation graphs and reproduce their metrics:
.\.venv-local\Scripts\python.exe HariPrasad\comparison.py
.\.venv-local\Scripts\python.exe HariPrasad\verify_evaluation.py
```

Local address: http://127.0.0.1:5000/. Accounts and saved reports use the repository-root `instance` directory consistently when launching or importing the app. Existing alternate instance files are preserved.
