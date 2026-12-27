"""Explicit geography/commodity mappings; centres are approximate district headquarters."""
from pathlib import Path
from datetime import datetime, timezone, timedelta

BASE = Path(__file__).resolve().parent
DATA = BASE / 'data' / 'live'
MODELS = BASE / 'models' / 'trained'
IST = timezone(timedelta(hours=5, minutes=30))

def now_ist():
    return datetime.now(IST)

COORDS = {
 'Bagalkot':(16.18,75.70),'Ballari':(15.14,76.92),'Belagavi':(15.85,74.50),
 'Bengaluru Rural':(13.25,77.71),'Bengaluru Urban':(12.97,77.59),'Bidar':(17.91,77.52),
 'Chamarajanagar':(11.92,76.94),'Chikkaballapura':(13.44,77.73),'Chikkamagaluru':(13.32,75.77),
 'Chitradurga':(14.23,76.40),'Dakshina Kannada':(12.91,74.86),'Davanagere':(14.46,75.92),
 'Dharwad':(15.46,75.01),'Gadag':(15.43,75.63),'Hassan':(13.01,76.10),'Haveri':(14.80,75.40),
 'Kalaburagi':(17.33,76.83),'Kodagu':(12.42,75.74),'Kolar':(13.14,78.13),'Koppal':(15.35,76.15),
 'Mandya':(12.52,76.90),'Mysuru':(12.30,76.64),'Raichur':(16.21,77.35),'Ramanagara':(12.72,77.28),
 'Shivamogga':(13.93,75.57),'Tumakuru':(13.34,77.10),'Udupi':(13.34,74.75),
 'Uttara Kannada':(14.81,74.13),'Vijayanagara':(15.27,76.39),'Vijayapura':(16.83,75.71),'Yadgir':(16.77,77.14)
}
# Agmarknet commodity IDs, verified against its public filter catalogue.
CROPS = {'Arecanut':118,'Bajra':28,'Coconut':116,'Coffee':41,'Cotton':15,'Gram':6,
 'Groundnut':10,'Horse Gram':98,'Jowar':5,'Maize':4,'Moong':9,'Onion':23,'Potato':24,
 'Ragi':30,'Rice':3,'Sesamum':11,'Soybean':13,'Sugarcane':122,'Sunflower':14,'Tomato':78,'Tur':49,'Urad':8,'Wheat':1}

def key(text):
    return ''.join(c.lower() for c in str(text) if c.isalnum())

ALIASES = {
 'Arecanut':['Arecanut(Betelnut/Supari)'], 'Bajra':['Bajra(Pearl Millet/Cumbu)'],
 'Coconut':['Coconut'], 'Coffee':['Coffee'], 'Cotton':['Cotton'],
 'Gram':['Bengal Gram(Gram)(Whole)'], 'Groundnut':['Groundnut'],
 'Horse Gram':['Kulthi(Horse Gram)'], 'Jowar':['Jowar(Sorghum)'], 'Maize':['Maize'],
 'Moong':['Green Gram(Moong)(Whole)'], 'Onion':['Onion'], 'Potato':['Potato'],
 'Ragi':['Ragi(Finger Millet)'], 'Rice':['Rice'], 'Sesamum':['Sesamum(Sesame,Gingelly,Til)'],
 'Soybean':['Soyabean'], 'Sugarcane':['Sugarcane'],
 'Sunflower':['Sunflower','Sunflower/Sunflower Seed'], 'Tomato':['Tomato'],
 'Tur':['Red Gram','Red gram/Arhar/Tur(whole)','Arhar(Tur/Red Gram)(Whole)'],
 'Urad':['Black Gram(Urd Beans)(Whole)','Black Gram(Urad Beans)(Whole)'], 'Wheat':['Wheat']
}
COMMODITY_NAMES={key(n):crop for crop,names in ALIASES.items() for n in [crop]+names}
# These are aliases of paddy, NOT milled rice. Keep visible in diagnostics until
# the supplied Rice yield's harvested-product definition is documented.
PADDY_NAMES={key(n) for n in ['Paddy', 'Paddy(Common)', 'Paddy(Dhan)(Common)',
                              'Paddy(Dhan)(Basmati)', 'Paddy(Grade A)']}
DISTRICT_NAMES={key(n):n for n in COORDS}
DISTRICT_NAMES.update({key(a):b for a,b in {
 'Bangalore':'Bengaluru Urban','Bengaluru':'Bengaluru Urban','Bangalore Rural':'Bengaluru Rural',
 'Bellary':'Ballari','Belgaum':'Belagavi','Bijapur':'Vijayapura','Gulbarga':'Kalaburagi',
 'Chikmagalur':'Chikkamagaluru','Chikmagalur':'Chikkamagaluru','Chikkaballapur':'Chikkaballapura',
 'Chickkaballapura':'Chikkaballapura','Davangere':'Davanagere','Mysore':'Mysuru',
 'Shimoga':'Shivamogga','Tumkur':'Tumakuru','Uttar Kannada':'Uttara Kannada',
 'Karwar(Uttar Kannad)':'Uttara Kannada','Bengaluru South':'Ramanagara'
}.items()})
