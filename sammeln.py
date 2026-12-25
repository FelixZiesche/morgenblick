"""Holt die Feeds und fasst Meldungen zum selben Ereignis zu Themen zusammen."""
import html, math, re, urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

DC = '{http://purl.org/dc/elements/1.1/}'
MEDIA = '{http://search.yahoo.com/mrss/}'
MAX_BYTES = 6_000_000

STOP = set('''aber alle allem allen aller alles als also am an andere anderen auch auf aus bei beim bin bis bleibt
da damit dann das dass dem den denn der des die dies diese diesem diesen dieser doch dort drei du durch ein eine einem einen
einer eines er erst erste ersten es etwa fast für gegen geht gibt hat hatte haben hier ihr ihre ihren immer im in ins ist
jahr jahre jahren jetzt kann kein keine können laut machen macht mehr mit muss nach nicht noch nun nur ob oder ohne rund
schon sehr sein seine seinem seinen seiner seit sich sie sind so soll sollen sollte sowie statt trotz über um und uns unter
viele vom von vor war waren warum was weiter wenn wer werden wie wieder will wir wird wo wohl wollen worden wurde wurden
während zu zum zur zwei zwischen zwar sagt sagte neue neuen neuer neues heute gestern morgen uhr tag tage tagen
mittwoch donnerstag freitag samstag sonntag montag dienstag dezember menschen deutschland deutsche deutschen mann mannes frau frauen gericht serie serien kinder leben land stadt
welt woche wochen ende grund frage fall gute gut große großen großer hohe hoher meldet nennt sieht findet kommt kommen steht stehen lassen lässt
ersten weihnachtstag weihnachten weihnacht heiligabend liveblog podcast meldungen wegen dabei bereits zahl'''.split())


def hole(url):
    anfrage = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; feed-reader)'})
    with urllib.request.urlopen(anfrage, timeout=20) as antwort:
        return antwort.read(MAX_BYTES)


def text(roh):
    roh = html.unescape(roh or '').replace('\xad', '')
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', roh))).strip()


def sichere_url(url):
    url = html.unescape(url or '').strip()
    return url if re.match(r'https://[^\s"\'<>]+$', url) else ''


def feld(item, name):
    """Erstes Feld mit diesem Namen, egal in welchem Feed-Dialekt (RSS 2.0, RDF, Dublin Core)."""
    return next((k.text for k in item if k.tag.split('}')[-1] == name and (k.text or '').strip()), '')


def finde_zeit(item):
    roh = feld(item, 'pubDate')
    if roh:
        zeit = parsedate_to_datetime(roh)
    else:  # Science und Nature schreiben "2026-12-24 T02:00:00 Z" oder nur das Datum
        zeit = datetime.fromisoformat(re.sub(r'\s+', '', feld(item, 'date') or feld(item, 'published') or feld(item, 'updated')).replace('Z', '+00:00'))
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=timezone.utc)


def verkleinere(url):
    """Fragt handygroße Fassungen an, wo der Server der Redaktion sie anbietet. Spart unterwegs Datenvolumen."""
    for muster, ersatz in (
        (r'(nzz\.ch/.+)\?width=200&height=200', r'\1?width=1000&height=1000'),  # im Feed steht nur ein Vorschaubild
        (r'((?:tagesschau|mdr)\.de/.+\?width=)1920', r'\g<1>960'),
        (r'(futurecdn\.net/\w+)-\d+-80\.(\w+)$', r'\1-970-80.\2.webp'),
        (r'(platform\.theverge\.com/.+\?.+)', r'\1&w=900'),
        (r'(xdaimages\.com/[^?]+).*', r'\1?q=60&fit=crop&w=900'),
        (r'(newscientist\.com/wp-content/[^?]+)$', r'\1?width=900'),
        (r'(b-cdn\.net/csz/news)/tmb/', r'\1/800a/'),  # im Feed von Phys.org steht nur ein Vorschaubild
        (r'(9to5google\.com/.+[?&]w=)1\d{3}', r'\g<1>900')):
        url = re.sub(muster, ersatz, url)
    return url


def finde_bild(item):
    kandidaten = [(int(m.get('width') or 0), m.get('url')) for m in item.iter(MEDIA + 'content')
                  if (m.get('type') or 'image').startswith('image')]
    for k in item:
        attr = {a.split('}')[-1]: v for a, v in k.attrib.items()}
        if k.tag.split('}')[-1] == 'enclosure' and attr.get('type', '').startswith('image'):
            kandidaten.append((900, attr.get('url') or attr.get('resource', '')))
        if k.tag == MEDIA + 'thumbnail':
            kandidaten.append((int(k.get('width') or 0), k.get('url')))
    for k in item:
        for img in re.findall(r'<img[^>]+>', k.text or ''):
            treffer = re.search(r'src="([^"]+)"', img)
            if treffer and not re.search(r'(width|height)="[01]"', img):  # Zählpixel auslassen
                kandidaten.append((100, treffer[1]))
    # Größen, die der Artikel selbst anbietet: die kleinste, die auf dem Handy noch scharf ist
    groessen = {}
    for satz in re.findall(r'srcset="([^"]+)"', ' '.join(k.text or '' for k in item)):
        liste = [(int(b), u) for u, b in re.findall(r'(https://\S+) (\d+)w', satz)]
        for _, u in liste:
            groessen[u] = min([x for x in liste if x[0] >= 700], default=(0, u))[1]
    for _, url in sorted(kandidaten, key=lambda k: -k[0]):
        if sichere_url(url) and '.gif' not in url:  # bewegte Bilder sind für unterwegs zu groß
            return verkleinere(sichere_url(groessen.get(url, url)))
    return ''


WEG = re.compile(r'Quiz|rätsel|Horoskop|Blickfang|Podcast|Lotto|Eurojackpot|Bildstrecke|Newsletter|^Meldungen|Tiefstwerte|Temperaturen, Wind|Abendnachrichten|^Die Nachrichten aus', re.I)

# Kaufberatung und Angebote sind in Technik-Feeds keine Nachrichten
WERBUNG = re.compile(r'\bDeals?\b|Angebot|Rabatt|Schnäppchen|Gewinnspiel|Bestpreis|\d+ ?(%|Prozent) (off|günstiger)|\bbesten \w+ (für|im|bis)|^Die (\d+ )?besten|\bBest [\w ]+ (deals|202\d)|on sale|\[Anzeige|Anzeige\]|^Anzeige', re.I)


# Rätsel, Rezensionen, Meinungsstücke und Programmhinweise aus den Wissenschaftsfeeds
NEBENBEI = re.compile(r"Leser fragen|photo of the day|On this day in|^What does '|^APOD|solve it\?|crossword|\breview:|to Cover|Coverage|Curiosity Blog|^Opinion|night sky|Has Died|obituar|sweepstake", re.I)


def lies_feed(quelle, url):
    meldungen = []
    for item in ET.fromstring(hole(url)).iter():
        if item.tag.split('}')[-1] not in ('item', 'entry'):
            continue
        titel, teaser = text(feld(item, 'title')), text(feld(item, 'description') or feld(item, 'summary'))
        # Atom (heise) schreibt den Link in ein Attribut
        link = sichere_url(feld(item, 'link') or next((k.get('href') for k in item if k.tag.endswith('}link')), ''))
        try:
            zeit = finde_zeit(item)
        except (TypeError, ValueError):
            continue
        # Videoclips wiederholen nur ihren Titel, Übersichtsseiten haben kaum Text
        if not link or titel == teaser or len(titel) < 15 or re.match(r'tagesschau \d', titel) or WEG.search(titel):
            continue
        if re.search(r'/(podcast|raetsel|video)/', link) or quelle['bereich'] == 'welt' and re.search(r'/(sports?|football|lifeandstyle|crosswords)/', link):
            continue
        if quelle['bereich'] == 'technik' and (WERBUNG.search(titel) or re.search(r'/(bestenlisten|deals?|angebote)/', link)):
            continue
        if quelle['bereich'] == 'wissenschaft' and (WERBUNG.search(titel) or NEBENBEI.search(titel) or re.search(
                r'/(entertainment|products?|stargazing|commentisfree|opinion|politics|business|deals?|technik/ukraine)[/-]', link)):
            continue
        plus = any((k.text or '') in ('H_PLUS', 'paid') for k in item) or '(g+)' in titel or '/pro/' in link or quelle.get('abo', False)
        titel = re.sub(r' - (?=\S)', ' – ', re.sub(r'\(g\+\) | ?\[(Gallery|Video|Updated?|U)\]', '', titel))
        # "Dachzeile: Überschrift" bzw. "Dachzeile - Überschrift" (DLF, NZZ) trennen
        teile = re.split(r': | – ', titel, maxsplit=1) if quelle['kurz'] in ('DLF', 'NZZ') else titel.split(': ', 1)
        kopf, rest = teile if (
            len(teile) == 2 and len(teile[0]) < 60 and len(teile[1]) > 20 and re.match(r'[^a-zäöü]', teile[1]) and quelle['bereich'] != 'zahlen') else ('', titel)
        if len(kopf) > 5 and kopf.isupper():  # INTERVIEW, LIVE-TICKER
            kopf = kopf.title()
        dpa = text(item.findtext(DC + 'creator')) == 'dpa'
        meldungen.append(dict(
            quelle='dpa' if dpa else quelle['name'], kurz='dpa' if dpa else quelle['kurz'], via=quelle['name'],
            bereich='nachrichten' if dpa else quelle['bereich'], vergleich=quelle.get('vergleich', False), rubrik=quelle.get('rubrik', ''),
            kopf=kopf, titel=rest, teaser=teaser, link=link, zeit=zeit, bild='' if quelle.get('ohne_bild') else finde_bild(item),
            foto=text(item.findtext(MEDIA + 'credit')) or quelle['name'], plus=plus,
            welt=bool(re.search(r'/(ausland|international|world|news/articles)/|/welt/', link)) or quelle['bereich'] == 'welt',
            boerse=bool(re.search(r'/(finanzen|boerse|maerkte)/', link)),
            wirtschaft=bool(re.search(r'/wirtschaft|handelsblatt\.com/(unternehmen|finanzen|wirtschaft)', link)),
            lokal=quelle['bereich'] == 'region' and ('/lokales/' in link or 'thüringen' in (titel + teaser).lower()
                                                     or 'thueringen' in link)))
    return meldungen


def sammle(quellen, stunden, jetzt):
    alle, fehler, gesehen = [], [], {}
    with ThreadPoolExecutor(12) as pool:
        laeufe = [(q, pool.submit(lies_feed, q, u)) for q in quellen for u in q['feeds']]
        for q, lauf in laeufe:
            try:
                ergebnis = lauf.result()
            except Exception as grund:  # eine kaputte Quelle darf den Morgen nicht verderben
                fehler.append((q['name'], str(grund)))
                continue
            ab = jetzt - timedelta(hours=q.get('stunden', stunden))
            for m in ergebnis:
                schluessel = (m['via'], m['titel'])
                adresse = m['link'].split('?')[0]  # dieselbe Meldung kann in zwei Feeds eines Hauses stehen
                schon = gesehen.get(schluessel) or gesehen.get(adresse)
                if schon:  # steht sie auch im Wissenschaftsfeed, gehört sie dorthin
                    if m['bereich'] == 'wissenschaft' and schon['bereich'] in ('nachrichten', 'welt', 'technik'):
                        schon['bereich'] = 'wissenschaft'
                elif ab <= m['zeit'] <= jetzt + timedelta(minutes=30):
                    gesehen[schluessel] = gesehen[adresse] = m
                    alle.append(m)
    return alle, fehler


def woerter(s):
    s = s.lower().translate(str.maketrans({'ä': 'a', 'ö': 'o', 'ü': 'u', 'ß': 'ss'}))
    for w in re.findall(r'[a-zà-ÿčćšž]{4,}', s):
        if w not in STOP_N:
            yield re.sub(r'(ern|en|er|es|em|e|s|n)$', '', w) if len(w) > 5 else w


STOP_N = {w.translate(str.maketrans({'ä': 'a', 'ö': 'o', 'ü': 'u', 'ß': 'ss'})) for w in STOP}


# kommen in zu vielen Überschriften vor, um allein zwei Meldungen zu verbinden
ALLGEMEIN = {'china', 'chine', 'usa', 'trump', 'russl', 'russi', 'ukrai', 'europ', 'krieg', 'weihn', 'regie', 'polit', 'thuri', 'sachs'}


def gruppiere(meldungen, schwelle=0.18):
    """Durchschnittsverknüpfung über gewichtete Wortähnlichkeit (TF-IDF)."""
    saecke, kern = [], []
    for m in meldungen:
        sack = Counter()
        kern.append({w[:5] for w in woerter(m['kopf'] + ' ' + m['titel'])} - ALLGEMEIN)
        for w in woerter(m['kopf'] + ' ' + m['titel']):
            sack[w] += 2
        for w in woerter(m['teaser'][:300]):
            sack[w] += 1
        saecke.append(sack)
    # Wortanfänge verbinden "Finnland" mit "finnisch" und "Ukraine" mit "ukrainisch"
    for s in saecke:
        for w in [w for w in s if len(w) >= 6]:
            s['^' + w[:5 if w[:5] != 'deuts' else 6]] += s[w] * 0.6
    # zusammengesetzte Wörter: "weihnachtsansprache" zählt auch als "ansprache"
    wortschatz = {w for s in saecke for w in s if len(w) >= 6 and w[0] != '^'}
    for s in saecke:
        for w in [w for w in s if w[0] != '^']:
            for i in range(4, len(w) - 5):
                if w[i:] in wortschatz:
                    s[w[i:]] += s[w] * 0.5
                    break
    df = Counter(w for s in saecke for w in s)
    n = len(meldungen)
    vektoren = []
    for s in saecke:
        v = {w: (1 + math.log(c)) * math.log(n / df[w]) for w, c in s.items() if c > 0 and df[w] > 1 and c >= 0.5}
        laenge = math.sqrt(sum(x * x for x in v.values())) or 1
        vektoren.append({w: x / laenge for w, x in v.items()})
    index = defaultdict(list)
    for i, v in enumerate(vektoren):
        for w in v:
            index[w].append(i)
    sim, gemeinsam = defaultdict(float), defaultdict(set)
    for w, liste in index.items():
        for a in range(len(liste)):
            for b in range(a + 1, len(liste)):
                sim[liste[a], liste[b]] += vektoren[liste[a]][w] * vektoren[liste[b]][w]
                gemeinsam[liste[a], liste[b]].add(w.lstrip('^')[:5])
    # ein einziges gemeinsames Wort ("China") macht noch kein gemeinsames Thema,
    # und bei zweien muss mindestens eines in der Überschrift stehen
    for k in sim:
        if len(gemeinsam[k]) < 2:
            sim[k] *= 0.35
        elif not (kern[k[0]] & kern[k[1]]):
            sim[k] *= 0.6
    gruppen = {i: [i] for i in range(n)}
    paar = {k: s for k, s in sim.items() if s > 0.05}
    while paar:
        (a, b), wert = max(paar.items(), key=lambda p: p[1])
        if wert < schwelle:
            break
        na, nb = len(gruppen[a]), len(gruppen[b])
        for c in gruppen:
            if c in (a, b):
                continue
            ka, kb = (min(a, c), max(a, c)), (min(b, c), max(b, c))
            neu = (paar.pop(ka, 0) * na + paar.pop(kb, 0) * nb) / (na + nb)
            if neu > 0.05:
                paar[ka] = neu
        paar.pop((a, b))
        gruppen[a] += gruppen.pop(b)
    themen = []
    for ids in gruppen.values():
        naehe = lambda i: sum(sim.get((min(i, j), max(i, j)), 0) for j in ids if j != i)
        # Aufmacher: nah am Kern des Themas, mit Bild, frei lesbar, möglichst neu
        alter = sorted(ids, key=lambda i: meldungen[i]['zeit'], reverse=True)
        sortiert = sorted(ids, key=lambda i: -(naehe(i) - 0.12 * alter.index(i) + (0.15 * len(ids) if meldungen[i]['bild'] else 0)
                                               - (0.3 * len(ids) if meldungen[i]['plus'] else 0)))
        paare = len(ids) * (len(ids) - 1) / 2
        zusammenhalt = sum(naehe(i) for i in ids) / 2 / paare if paare else 0
        thema = [meldungen[i] for i in sortiert]
        themen.append((-len({m['quelle'] for m in thema}), -zusammenhalt, id(thema), thema))
    return [t[-1] for t in sorted(themen)]
