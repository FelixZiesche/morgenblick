"""Freie Datenreihen für die Diagramme: S&P 500 (FRED), Eurokurs (EZB), Börsenstrompreis (SMARD)."""
import csv
import json
import subprocess
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sammeln import hole

BERLIN = ZoneInfo('Europe/Berlin')


def eurokurs(tage=30):
    wurzel = ET.fromstring(hole('https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml'))
    reihe = [(datetime.fromisoformat(t.get('time')).date(), float(k.get('rate')))
             for t in wurzel.iter() if t.get('time') for k in t if k.get('currency') == 'USD']
    return dict(titel='1 Euro kostet {} Dollar', einheit='Dollar', stellen=4, werte=sorted(reihe)[-tage:], quelle='Referenzkurs der EZB')


def sp500(tage=30):
    # FRED lässt Pythons urllib hängen, beantwortet curl aber zuverlässig
    ab = date.today() - timedelta(days=60)
    csv_text = subprocess.run(['curl', '-sSf', '--max-time', '20', f'https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500&cosd={ab}'],
                              capture_output=True, text=True, check=True).stdout
    reihe = [(date.fromisoformat(z[0]), float(z[1])) for z in list(csv.reader(csv_text.splitlines()))[1:] if z[1] not in ('', '.')]
    return dict(titel='S&amp;P 500 bei {} Punkten', einheit='Punkte', stellen=0, werte=reihe[-tage:], quelle='S&amp;P 500 über FRED')


def strompreis(jetzt):
    """Stundenpreise des heutigen Tages in Cent je Kilowattstunde."""
    basis = 'https://www.smard.de/app/chart_data/4169/DE/'
    wochen = json.loads(hole(basis + 'index_hour.json'))['timestamps']
    woche = max(w for w in wochen if w / 1000 <= jetzt.timestamp())
    reihe = json.loads(hole(f'{basis}4169_DE_hour_{woche}.json'))['series']
    stunden = [(datetime.fromtimestamp(ms / 1000, BERLIN), wert) for ms, wert in reihe if wert is not None]
    return [(z.hour, wert / 10) for z, wert in stunden if z.date() == jetzt.astimezone(BERLIN).date()]
