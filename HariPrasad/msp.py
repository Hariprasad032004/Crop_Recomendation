"""Dated official benchmarks, separate from model inputs and achievable prices."""

KHARIF_SOURCE = 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2260618&lang=1&reg=3'
RABI_SOURCE = 'https://www.pib.gov.in/PressReleasePage.aspx?PRID=2269182&lang=2&reg=48'
# INR/quintal, marketing season 2026-27. Generic labels do not verify grade.
BENCHMARKS = {
    'Rice': ('Paddy (Common)', 2441, 'Kharif'),
    'Bajra': ('Bajra', 2900, 'Kharif'),
    'Jowar': ('Jowar (Hybrid)', 4023, 'Kharif'),
    'Ragi': ('Ragi', 5205, 'Kharif'),
    'Maize': ('Maize', 2410, 'Kharif'),
    'Tur': ('Tur / Arhar', 8450, 'Kharif'),
    'Moong': ('Moong', 8780, 'Kharif'),
    'Urad': ('Urad', 8200, 'Kharif'),
    'Groundnut': ('Groundnut in shell', 7517, 'Kharif'),
    'Sunflower': ('Sunflower seed', 8343, 'Kharif'),
    'Soybean': ('Soybean (Yellow)', 5708, 'Kharif'),
    'Sesamum': ('Sesamum', 10346, 'Kharif'),
    'Cotton': ('Cotton (Medium Staple)', 8267, 'Kharif'),
    'Wheat': ('Wheat', 2585, 'Rabi'),
    'Gram': ('Gram', 5875, 'Rabi'),
}


def comparison(crop, price, yield_qha, total_cost):
    if crop not in BENCHMARKS:
        return {'available': False, 'note': 'No matching MSP benchmark in this catalogue. The dataset support-price feature is not an official MSP.'}
    product, benchmark, season = BENCHMARKS[crop]
    note = ('Conditional comparison: confirm the harvested product and grade meet procurement requirements. '
            'MSP is not a guaranteed sale price and does not replace the selected price.')
    if crop == 'Rice':
        note = ('Paddy basis UNVERIFIED: the supplied Rice yield has no paddy/milled-rice definition. '
                'This scenario applies only if the yield is common paddy; do not apply paddy MSP to milled rice. ' + note)
    return dict(available=True, product=product, price=benchmark, marketing_year='2026-27',
                season=season, source_url=KHARIF_SOURCE if season == 'Kharif' else RABI_SOURCE,
                difference_per_q=round(price-benchmark, 2),
                conditional_net_per_ha=round(round(benchmark*yield_qha, 2)-total_cost, 2),
                product_verified=False, note=note)
