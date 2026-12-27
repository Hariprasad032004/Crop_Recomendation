"""Conservative quote screening, not an authoritative price or MSP catalogue.

Bounds are broad, reviewable engineering guards in INR/quintal. Passing them
does not prove product equivalence. Nuts require record-level mass units and a
recognized product; count-based prices cannot be converted without weight data.
"""
import math
import re

POLICY_VERSION = 3
PRICE_BOUNDS = {
    'Arecanut': (10000, 100000), 'Bajra': (800, 10000),
    'Coconut': (1000, 12000), 'Coffee': (5000, 100000),
    'Cotton': (2000, 25000), 'Gram': (1500, 20000),
    'Groundnut': (1500, 25000), 'Horse Gram': (1000, 20000),
    'Jowar': (800, 12000), 'Maize': (500, 10000),
    'Moong': (2000, 25000), 'Onion': (100, 15000),
    'Potato': (100, 15000), 'Ragi': (800, 15000),
    'Rice': (1000, 20000), 'Sesamum': (3000, 35000),
    'Soybean': (1500, 15000), 'Sugarcane': (100, 1500),
    'Sunflower': (1500, 20000), 'Tomato': (100, 20000),
    'Tur': (2000, 25000), 'Urad': (2000, 25000),
    'Wheat': (800, 12000),
}
STRICT_PRODUCTS = {'Arecanut', 'Coconut', 'Coffee'}
UNVERIFIED_YIELD_PRODUCTS = {'Rice'}
ARECANUT_VARIETIES = {'chali', 'halechali', 'hosachali', 'rashi', 'bette', 'dry', 'drynew', 'dryold'}
AGMARKNET_RESOURCE = 'https://www.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070'
ARECANUT_UNIT_SOURCE = 'https://sansad.in/getFile/lsapps/loksabhaquestions/annex/189/AU435_Q2doQw.pdf?source=lsapps'


def canonical(value):
    return re.sub(r'[^a-z0-9]', '', str(value).lower())


def price_problem(crop, value):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return 'Price is not numeric.'
    if not math.isfinite(value) or value <= 0:
        return 'Price must be finite and positive.'
    bounds = PRICE_BOUNDS.get(crop)
    if bounds is None:
        return 'No price review policy exists for this crop.'
    low, high = bounds
    if not low <= value <= high:
        return f'Outside the configured review range INR {low:,}-{high:,}/quintal; verify unit and product.'
    return None


def mass_unit(unit):
    """Return a factor to INR/quintal, or None. Never infer nut counts."""
    unit = canonical(unit)
    if unit in {'quintal', 'quintals', 'qtl', 'q', '100kg', 'inrquintal',
                'rsquintal', 'rsqtl', 'inrqtl', 'rupeesquintal', 'rs100kg'}:
        return 1.0
    if unit in {'kg', 'inrkg', 'rskg', 'rupeeskg'}:
        return 100.0
    if unit in {'tonne', 'tonnes', 'metricton', 'mt', 'inrtonne', 'rstonne'}:
        return 0.1
    return None


def review_record(row):
    """Re-screen cached rows too; old caches must not bypass current policy."""
    issues, warnings = [], []
    crop = row.get('crop')
    problem = price_problem(crop, row.get('modal_price'))
    if problem:
        issues.append(problem)
    if row.get('unit') != 'INR/quintal' or row.get('unit_origin') == 'unsupported':
        issues.append('Price unit is unsupported or unknown; no mass conversion is available.')
    origin = row.get('unit_origin', 'legacy_assumed')
    if origin != 'record':
        warnings.append('Mass unit comes from a provider declaration or older cache, not the individual quote.')
    variety = canonical(row.get('variety', ''))
    commodity = canonical(row.get('commodity', ''))
    if crop in UNVERIFIED_YIELD_PRODUCTS:
        issues.append('Reference Rice yield is not defined as paddy or milled rice; market quotes cannot be paired with it until the product basis is verified.')
    verified_arecanut_unit = (crop == 'Arecanut' and origin == 'provider_declared'
                             and row.get('provider_source_url') == AGMARKNET_RESOURCE
                             and row.get('unit_evidence_source') == ARECANUT_UNIT_SOURCE
                             and mass_unit(row.get('original_unit')) == 1.0)
    if crop in STRICT_PRODUCTS and origin != 'record' and not verified_arecanut_unit:
        issues.append('This product requires an explicit record-level mass unit.')
    if verified_arecanut_unit:
        warnings.append('Arecanut unit accepted from the identified Agmarknet feed declaration, supported by the official DMI INR/quintal table; dry-nut variety screening still applies.')
    if crop == 'Arecanut' and variety not in ARECANUT_VARIETIES:
        issues.append('Arecanut product is not a recognized dry-nut variety; husk, fresh and unknown forms are excluded.')
    if crop == 'Coconut' and (variety not in {'without husk', 'withouthusk', 'dehusked', 'maturedehusked'} or 'copra' in commodity):
        issues.append('Only explicitly dehusked mass-priced coconut is eligible; count, copra and unknown forms are excluded.')
    if crop == 'Coffee' and variety not in {'arabicaclean', 'robustaclean', 'cleancoffee', 'greencoffee'}:
        issues.append('Coffee processing basis is unknown; cherry and clean coffee must not be combined.')
    if crop == 'Rice' and any(term in variety for term in ['broken', 'bran', 'husk']):
        issues.append('Rice by-products are incompatible with the generic crop reference yield.')
    if crop not in STRICT_PRODUCTS and any(term in variety for term in ['husk', 'bran', 'oil', 'dal', 'split']):
        issues.append('Processed product or by-product cannot be combined with the whole-crop reference yield.')
    if not variety or variety in {'other', 'local'}:
        warnings.append('Variety is unspecified; equivalence to the reference yield is unverified.')
    return {'eligible': not issues, 'issues': issues, 'warnings': warnings}


def sensitivity(price, yield_qha, cultivation_cost, transport_per_q):
    """Joint +/-20% price and yield scenarios, not statistical confidence bounds."""
    def net(p, y):
        return p * y - cultivation_cost - transport_per_q * y
    return {
        'price_low': round(price * .8, 2), 'price_high': round(price * 1.2, 2),
        'yield_low': round(yield_qha * .8, 2), 'yield_high': round(yield_qha * 1.2, 2),
        'profit_low': round(net(price * .8, yield_qha * .8), 2),
        'profit_high': round(net(price * 1.2, yield_qha * 1.2), 2),
    }
