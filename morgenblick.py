#!/usr/bin/env python3
"""Baut die tägliche Nachrichtenübersicht heute.html aus den Feeds in quellen.toml.

Aufruf:  python3 morgenblick.py            Seite bauen
         python3 morgenblick.py --oeffnen  Seite bauen und im Browser zeigen
         python3 morgenblick.py --claude   zusätzlich claude-seite.html bauen (zum Veröffentlichen als Claude-Seite)
"""
import hashlib
import json
import re
import sys
import tomllib
import webbrowser
from collections import Counter
from datetime import datetime, timezone
from html import escape
from itertools import zip_longest
from pathlib import Path

from sammeln import gruppiere, sammle
from zahlen import BERLIN, eurokurs, sp500, strompreis

ORDNER = Path(__file__).resolve().parent
# Die Claude-Seite darf keine fremden Bilder laden und zeigt nur Überschriften mit Link, keine Texte der Redaktionen
NUR_TEXT = False
WOCHENTAGE = 'Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag'.split()
MONATE = 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split()


def e(s):
    return escape(str(s), quote=True)


def kennung(m):
    return hashlib.sha1(m['link'].encode()).hexdigest()[:12]


def ref(m):
    return f'href="{e(m["link"])}" data-a="{kennung(m)}"'


def kurz(s, n):
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0].rstrip(' ,;:–-') + ' …'


def zahl(x, stellen=1):
    return f'{x:,.{stellen}f}'.translate(str.maketrans(',.', '.,'))


def datum(d):
    return f'{WOCHENTAGE[d.weekday()]}, {d.day}. {MONATE[d.month - 1]} {d.year}'


def wann(m, jetzt):
    z = m['zeit'].astimezone(BERLIN)
    tage = (jetzt.date() - z.date()).days
    if m['bereich'] in ('wissenschaft', 'zahlen'):
        return f'{z.day}.{z.month}.'
    return f'{z:%H:%M}' if tage <= 0 else f'gestern {z:%H:%M}' if tage == 1 else f'{z.day}.{z.month}.'


def schlagzeile(m, n=130):
    """Hausformat "Thema: Aussage", das Thema fett."""
    if m['kopf'] and len(m['kopf']) + len(m['titel']) < n:
        return f'<b>{e(m["kopf"])}:</b> {e(m["titel"])}'
    return e(kurz(m['titel'], n))


def teaser(m, n):
    return '' if NUR_TEXT else f'<p>{e(kurz(m["teaser"], n))}</p>'


def bild(m, klasse=''):
    if NUR_TEXT:
        return ''
    # Bilder kommen direkt vom Server der Quelle und werden nicht kopiert
    innen = (f'<img src="{e(m["bild"])}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">'
             if m['bild'] else '')
    return f'<span class="bild {klasse}"><b>{e(m["kurz"])}</b>{innen}</span>'


def quellenlinks(thema):
    je_quelle = {}
    for m in thema:
        je_quelle.setdefault(m['quelle'], m)
    return '<p class="quellen">' + ''.join(
        f'<a {ref(m)} data-t="{e(m["titel"])}">{e(m["kurz"])}</a>' for m in je_quelle.values()) + '</p>'


def buehne(themen):
    folien = ''.join(f'''<article class="folie"><a {ref(t[0])} tabindex="-1" aria-hidden="true">{bild(t[0])}</a><div class="feld">
<h2><a {ref(t[0])}>{schlagzeile(t[0])}</a></h2>{teaser(t[0], 125)}{quellenlinks(t)}{'' if NUR_TEXT or not t[0]['bild'] else f'<p class="klein">Bild: {e(t[0]["foto"])}</p>'}</div></article>''' for t in themen)
    marken = ''.join(f'<button type="button" aria-label="Thema {i}: {e(t[0]["titel"])}"></button>' for i, t in enumerate(themen, 1))
    return f'<section id="top" class="buehne r an" data-r="top" aria-label="Topthemen"><div class="spur" tabindex="0">{folien}</div><div class="marken">{marken}</div></section>'


def vergleich(themen, spalten):
    kopf = ''.join(f'<th scope="col"><span>{e(k)}</span></th>' for _, k in spalten)
    zeilen = ''
    for t in themen:
        zellen = ''
        for i, (name, _) in enumerate(spalten):
            m = next((m for m in t if m['quelle'] == name), None)
            tip = f'{name}: {m["titel"]}' if m else ''
            zellen += (f'<td style="--i:{i}"><a {ref(m)} data-k="{e(m["kurz"])}" data-t="{e(tip)}" aria-label="{e(tip)}"></a></td>' if m
                       else '<td><i></i></td>')
        n = len({m['quelle'] for m in t})
        zeilen += f'<tr><th scope="row">{schlagzeile(t[0], 95)}</th>{zellen}<td class="n">{n}</td></tr>'
    return f'''<section class="vgl r an" data-r="top"><h2><span class="lang">Worüber die meisten berichten</span><span class="kurz">Auch bei mehreren Quellen</span></h2>
<p>Ein Punkt heißt: Diese Quelle berichtet über das Thema. Tippe darauf zum Lesen.</p>
<div class="scroll"><table><thead><tr><td></td>{kopf}<th scope="col" class="n"><span>Quellen</span></th></tr></thead>
<tbody>{zeilen}</tbody></table></div></section>'''


def liste(meldungen, jetzt, mit_bild=0, art=''):
    aus = ''
    for i, m in enumerate(meldungen):
        foto = f'<a {ref(m)} tabindex="-1" aria-hidden="true">{bild(m)}</a>' if i < mit_bild and (m['bild'] or art not in ('paare', 'spalte')) and not NUR_TEXT else ''
        aus += f'''<li{' class="mb"' if foto else ''}>{foto}<div><a {ref(m)}>{schlagzeile(m, 110)}</a>{teaser(m, 200) if 'fuehrt' in art and not i else ''}
<small>{e(m['quelle'])}, {e(wann(m, jetzt))}{', Abo' if m['plus'] else ''}</small></div></li>'''
    return f'<ul class="{art}">{aus}</ul>' if aus else '<p class="klein">Heute nichts Neues.</p>'


def mische(meldungen, n):
    """Reihum aus jeder Quelle, damit eine fleißige Redaktion nicht alles füllt."""
    stapel = {}
    for m in sorted(meldungen, key=lambda m: m['zeit'], reverse=True):
        stapel.setdefault(m['via'], []).append(m)
    aus = []
    while len(aus) < n and any(stapel.values()):
        aus += [s.pop(0) for s in stapel.values() if s]
    return aus[:n]

# Länder am Wortanfang erkennen, deutsch und englisch. Damit steht dasselbe Ereignis nicht einmal auf Deutsch und einmal auf Englisch da.
GROSS = ('ukrain', 'russ|putin|kreml', 'usa|us-|u\\.s\\.|trump|amerika|america', 'chin(a|es)', 'israel|gaza|netan[jy]ahu')
KLEIN = ('fin+l|finnisch|finnish', 'nigeria', 'kongo|congo', 'serb', 'iran', 'syri', 'türk|turk', 'polen|poln|poland|polish', 'frank?reich|französ|france|french|macron',
         'brit|großbrit|london', 'itali', 'spani|spain', 'japan', 'korea|südkorea|nordkorea', 'indien|indisch|india', 'pakistan', 'afghan', 'venezuela', 'kolumb|colomb', 'mexi',
         'brasil|brazil', 'argentin', 'ungar|hungar', 'taiwan', 'sudan', 'libanon|leban', 'jemen|yemen', 'ägypt|egypt', 'kuba|cuba', 'kanad|canad', 'austral', 'philipp', 'thail',
         'vietnam', 'indones', 'myanmar', 'georgi', 'moldau|moldov', 'belarus', 'griech|greece|greek', 'grönland|greenland', 'saudi', 'katar|qatar', 'südafrik|south afric', 'papst|pope|vati[kc]an')


def laender(m, liste):
    return [x for x in liste if re.search(rf'\b({x})', m['kopf'] + ' ' + m['titel'], re.I)]


def ohne_wiederholung(kandidaten, themen, n):
    """Je kleines Land eine Meldung und je großes zwei. Was schon Topthema ist, kommt nicht noch einmal."""
    zahl_je = Counter(x for t in themen for x in {y for m in t for y in laender(m, KLEIN)} | set(laender(t[0], GROSS)))
    aus = []
    for m in kandidaten:
        klein, gross = laender(m, KLEIN), laender(m, GROSS)
        if len(aus) < n and not any(zahl_je[x] for x in klein) and not any(zahl_je[x] > 1 for x in gross):
            zahl_je.update(klein + gross)
            aus.append(m)
    return aus


# Redaktionen, deren Nachrichten vor Tipps und Meinungsstücken der Blogs kommen
NACHRICHTEN = {'The Decoder', 'heise', 'heise Security', 'Golem', 'ComputerBase', 'BleepingComputer', 'Ars Technica', 'The Verge'}
# Reihenfolge = Reihenfolge auf der Seite
RUBRIKEN = {
    'KI': r'\bKI\b|\bKI-|\bA\.?I\.?\b|künstliche Intelligenz|ChatGPT|OpenAI|Anthropic|\bClaude\b|Gemini|Copilot|\bLLMs?\b|Chatbot|Sprachmodell|DeepSeek|Mistral|\bAgent(en|s)?\b',
    'Android': r'Android|\bPixel\b|Galaxy|One UI|Wear OS|Gboard|Google Play|Play Store|HyperOS|OxygenOS',
    'Linux': r'Linux|Ubuntu|Debian|Fedora|\bArch\b|\bKDE\b|GNOME|Wayland|Systemd|\bMesa\b|Kernel|SteamOS|Raspberry',
    'Windows': r'Windows|Microsoft|\bXbox\b|\bSurface\b|PowerToys|Patchday',
}


def rubrik(m):
    """Ordnet eine Technikmeldung nach ihrem Titel ein, sonst nach dem Fachgebiet der Quelle."""
    titel, haus = m['kopf'] + ' ' + m['titel'], m['rubrik']
    for name in ([haus] if haus else []) + list(RUBRIKEN):
        if re.search(RUBRIKEN[name], titel):
            return name
    # Android- und Windows-Blogs schreiben auch über Autos und Ladegeräte: ohne Stichwort im Titel weglassen
    return haus if haus in ('KI', 'Linux') else 'Sonstiges' if haus else 'IT und Sicherheit'


# Fachgebiete der Wissenschaftsseite, Reihenfolge = Reihenfolge auf der Seite
GEBIETE = {
    'Weltraum': r'Weltraum|Weltall|\bAll\b|\bNASA|\bESA\b|\bISS\b|SpaceX|Starship|Raumfahrt|Raumsonde|Rakete|Astronaut|Teleskop|Telescope|Hubble|\bWebb\b|JWST|Galaxi|Planet(en|s|ary)?\b|Exoplanet|Komet|Comet|Asteroid|Supermond|\bMond|\bMoon|Lunar|\bMars\b|Merkur|Mercury|Saturn|Jupiter|\bStern(e|en)?\b|\bStars?\b|Universum|Universe|Urknall|Big Bang|Cosmic|Kosmos|Kosmisch|Spacecraft|Orbit|Black Hole|Schwarze[sn]? Loch|Dunkle[rn]? Materie|Dark Matter|\bspace\b',
    'Medizin und Mensch': r'Medizin|Medical|Gesund|Health|Krebs|Cancer|Tumor|Virus|Viren|Ebola|Masern|Impf|Vaccin|Krank|Disease|Patient|Demen[zt]|Alzheimer|Gehirn|\bBrain|Neuron|Therap|Arznei|Medikament|\bDrug|Antibioti|Schlaf|\bSleep|Ernährung|\bDiet|\bEssen\b|Festessen|Herz|\bHeart|Schwanger|Pregnan|Breast|Diabetes|Psych|Doctor|Ärzt|Hirn|Infektion|Infection|Kidney|\bPain|Schmerz|Hair-loss|Vision loss',
    'Natur und Umwelt': r'Klima|Climate|Umwelt|\bTiere?\b|Animal|Species|Tierart|\bArten|\bVögel|Vogel|\bBirds?\b|Fisch|\bFish|\bWal(e|en)?\b|Whale|Shark|\bHai|Insekt|Insect|Mosquito|Pflanz|\bPlants?\b|\bWald|Forest|\bMeere?\b|Ozean|Ocean|Fossil|Dinosaur|Mammut|Mammoth|Mammal|Säugetier|Amphib|Vulkan|Volcan|Erdbeben|Earthquake|\bWetter|Weather|Storm|Biodivers|Artenschutz|Korallen|Coral|Chimp|Affen|Monkey|\bHunde?\b|\bDogs?\b|\bCats?\b|Katze|Wolf|Bären|\bBears?\b|Skorpion|Mistletoe|Hopfen|Tecton|Gletscher|Glacier|\bIce\b|Arcti|Antar[ck]ti|creatures',
}
DEUTSCH = {'SPIEGEL', 'tagesschau', 'NZZ', 'scinexx', 'Spektrum'}


def gebiet(m):
    return m['rubrik'] or next((g for g, muster in GEBIETE.items() if re.search(muster, m['kopf'] + ' ' + m['titel'], re.I)), '')


def wissenschaft(meldungen, jetzt):
    """Worüber mehrere Redaktionen berichten, steht vorn. Jedes Ereignis kommt nur einmal vor, danach nach Fachgebiet."""
    themen = gruppiere(meldungen)
    einmal = [t[0] for t in themen]
    mit_foto = [m for m in einmal if m['bild']]
    mehrfach = [t[0] for t in themen if t[0]['bild'] and len({m['quelle'] for m in t}) > 1][:2]
    rest = [m for m in mit_foto if m not in mehrfach]
    paare = zip_longest(mische([m for m in rest if m['quelle'] in DEUTSCH], 5), mische([m for m in rest if m['quelle'] not in DEUTSCH and not m['rubrik']], 5))
    vorn, namen = [], set()
    for m in mehrfach + [m for paar in paare for m in paar if m]:
        # "Starship" auf Deutsch und auf Englisch ist dasselbe Ereignis
        eigen = {w.lower() for w in re.findall(r'\b[A-Z][A-Za-zÄÖÜäöüß]{5,}', m['kopf'] + ' ' + m['titel'])}
        if len(vorn) < 7 and not eigen & namen:
            vorn.append(m)
            namen |= eigen
    weg = {id(m) for m in vorn}
    aus = liste(vorn, jetzt, 7, 'fuehrt')
    for g in [*GEBIETE, 'Weitere Forschung']:
        fach = mische([m for m in mit_foto if id(m) not in weg and (gebiet(m) or 'Weitere Forschung') == g], 6)
        if len(fach) > 1:
            weg |= {id(m) for m in fach}
            aus += f'<h3 class="t">{g}</h3>' + liste(fach[:len(fach) // 2 * 2], jetzt, 6, 'raster')
    mehr = mische([m for m in einmal if id(m) not in weg and not m['bild']], 8)
    return aus + (f'<h3 class="t">Aus Fachzeitschriften und Magazinen</h3>{liste(mehr, jetzt, 0, "paare")}' if mehr else '')


def diagramm_linie(kurs):
    reihe, st = kurs['werte'], kurs['stellen']
    werte = [w for _, w in reihe]
    tief, hoch = min(werte), max(werte)
    punkt = lambda i, w: (i / (len(reihe) - 1) * 100, 94 - (w - tief) / ((hoch - tief) or 1) * 88)
    linie = ' '.join(f'{x:.2f},{y:.2f}' for x, y in (punkt(i, w) for i, w in enumerate(werte)))
    felder = ''.join(f'<i data-t="{d.day}.{d.month}.: {zahl(w, st)} {kurs["einheit"]}"></i>' for d, w in reihe)
    x, y = punkt(len(werte) - 1, werte[-1])
    diff = (werte[-1] / werte[0] - 1) * 100
    a, z = reihe[0][0], reihe[-1][0]
    return f'''<figure><h3>{kurs['titel'].format(zahl(werte[-1], st))}</h3>
<p>{'plus' if diff >= 0 else 'minus'} {zahl(abs(diff))} Prozent seit {a.day}.{a.month}.</p>
<div class="linie"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Verlauf von {a.day}.{a.month}. bis {z.day}.{z.month}., zwischen {zahl(tief, st)} und {zahl(hoch, st)} {kurs['einheit']}">
<polyline points="{linie}"/></svg><b style="left:{x:.1f}%;top:{y:.1f}%"></b><div class="felder">{felder}</div></div>
<div class="achse"><span>{a.day}.{a.month}.</span><span>{zahl(tief, st)} bis {zahl(hoch, st)}</span><span>{z.day}.{z.month}.</span></div>
<figcaption>{kurs['quelle']}, letzter Handelstag {z.day}.{z.month}.</figcaption></figure>'''


def diagramm_strom(reihe):
    werte = [w for _, w in reihe]
    tief, hoch = min(0, min(werte)), max(0, max(werte))
    spanne = (hoch - tief) or 1
    billig, teuer = min(reihe, key=lambda r: r[1]), max(reihe, key=lambda r: r[1])
    balken = ''.join(
        f'<i{" class=tief" if h == billig[0] else ""} style="--i:{h}" data-t="{h} bis {h + 1} Uhr: {zahl(w)} Cent">'
        f'<b style="height:{abs(w) / spanne * 100:.1f}%;bottom:{(min(w, 0) - tief) / spanne * 100:.1f}%"></b></i>' for h, w in reihe)
    return f'''<figure><h3>Strom ist um {billig[0]} Uhr am billigsten</h3>
<p>{zahl(billig[1])} Cent je Kilowattstunde, um {teuer[0]} Uhr sind es {zahl(teuer[1])} Cent</p>
<div class="balken" role="img" aria-label="Börsenstrompreis nach Stunde">{balken}</div>
<div class="achse"><span>0 Uhr</span><span>12 Uhr</span><span>24 Uhr</span></div>
<figcaption>Börsenpreis heute, ohne Steuern und Netzentgelte. Quelle: SMARD, Bundesnetzagentur</figcaption></figure>'''


BEREICHE = [('top', 'Top'), ('welt', 'Welt'), ('technik', 'Technik'), ('wirtschaft', 'Wirtschaft'), ('dpa', 'dpa'), ('thueringen', 'Thüringen'), ('wissenschaft', 'Wissenschaft')]

# GodTeacher-Hausstil: weiß, schwarz, Graustufen, Google Sans; Blau höchstens einmal je Abschnitt und nie als Fläche
STIL = '''
:root{color-scheme:light dark;--bg:#fff;--ink:#000;--leise:#595959;--matt:#8a8a8a;--hell:#eee;--kopf:#d9d9d9;--linie:#a6a6a6;--fein:#d9d9d9;--akz:#0062a1}
@media(prefers-color-scheme:dark){:root{--bg:#121212;--ink:#f2f2f2;--leise:#ababab;--matt:#7f7f7f;--hell:#262626;--kopf:#3a3a3a;--linie:#5c5c5c;--fein:#333;--akz:#6db3e6}.bild img{filter:brightness(.88)}}
*{box-sizing:border-box;min-width:0}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Google Sans","Segoe UI",system-ui,sans-serif;overflow-x:clip;min-height:100dvh;display:flex;flex-direction:column}body>*{flex:none}
a{color:inherit;text-decoration:none}a:hover{text-decoration:underline;text-underline-offset:3px;text-decoration-thickness:1px}
a:focus-visible{outline:3px solid var(--akz);outline-offset:2px}b{font-weight:700}
h1,h2,h3{line-height:1.2;margin:0;text-wrap:pretty}h2{font-size:28px;font-weight:700}h3{font-size:20px;font-weight:400}
p{margin:0}small,.klein,figcaption{font-size:14px;color:var(--leise)}
header,section,footer{padding-inline:max(4vw,18px)}@media(min-width:1360px){header,section,footer{padding-inline:calc(50vw - 620px)}}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;padding-block:18px 14px}header>div{display:flex;flex-wrap:wrap;gap:2px 20px;align-items:baseline}header p span{white-space:nowrap}
#start{flex:none;display:flex;align-items:center;gap:10px;background:var(--ink);color:var(--bg);padding:0 18px 0 14px}#start svg{margin:0;fill:currentColor;stroke-linejoin:round}
header h1{font-size:28px;font-weight:700}header p{color:var(--leise)}
section{padding-block:36px}html{overscroll-behavior-x:none}
/* Reiter: nur der gewählte Bereich ist zu sehen */
.reiter .r:not(.an){display:none}.r{touch-action:pan-y pinch-zoom}.nur{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}.nur+ul{margin-top:0}
.bewegt.gewechselt .r.an,.bewegt.gewechselt #weiter{animation:herein .3s cubic-bezier(.2,.8,.3,1)}@keyframes herein{from{translate:var(--von) 0;opacity:0}}
#weiter{padding-inline:max(4vw,18px);margin:0 0 36px}@media(min-width:1360px){#weiter{padding-inline:calc(50vw - 620px)}}#weiter button{width:100%;max-width:420px;font-weight:400}nav a span{margin-left:6px;font-weight:400}
.bild{display:block;position:relative;overflow:clip;background:var(--hell);color:var(--leise);aspect-ratio:16/9;border-radius:6px}
.bild b{position:absolute;inset:0;display:grid;place-items:center;font-size:15px}
.bild img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.quellen{display:flex;flex-wrap:wrap;gap:6px;margin-top:14px}
.quellen a{font-size:14px;line-height:20px;padding:4px 10px;border-radius:6px;background:var(--hell)}
nav{position:sticky;top:0;z-index:4;display:flex;gap:24px;overflow-x:auto;scrollbar-width:none;background:var(--bg);border-bottom:1px solid var(--fein);padding-inline:max(4vw,18px)}
@media(min-width:1360px){nav{padding-inline:calc(50vw - 620px)}}nav a{flex:none;padding:13px 0 10px;color:var(--leise);font-weight:500;border-bottom:3px solid transparent;transition:color .2s,border-color .2s}
nav a:hover{text-decoration:none;color:var(--ink)}nav a[aria-current]{color:var(--ink);border-color:var(--ink)}
.buehne{padding:22px 0 0}.spur{--rand:max(4vw,18px);display:flex;gap:20px;overflow-x:auto;scroll-snap-type:x mandatory;scroll-padding-inline:var(--rand);padding-inline:var(--rand);scrollbar-width:none}
@media(min-width:1360px){.spur{--rand:calc(50vw - 620px)}}.spur:focus-visible{outline:3px solid var(--akz);outline-offset:-3px}
.folie{flex:0 0 min(76vw,960px);scroll-snap-align:start;scroll-snap-stop:always}.folie .bild{aspect-ratio:auto;height:clamp(340px,44vw,500px)}.folie>a:empty{display:none}
.feld{position:relative;width:min(640px,86%);margin-top:-64px;background:var(--bg);border-radius:0 6px 0 0;padding:22px 28px 0 0}.feld h2{font-size:clamp(28px,3.5vw,42px);font-weight:400;line-height:1.12;margin-bottom:12px}.feld .klein{margin-top:12px}
.marken{display:flex;gap:6px;max-width:340px;margin:14px max(4vw,18px) 0}@media(min-width:1360px){.marken{margin-left:calc(50vw - 620px)}}
.marken button{flex:1;min-height:32px;border:0;background:none;padding:0}.marken button::before{content:"";display:block;height:4px;border-radius:2px;background:var(--kopf);transition:background .25s}.marken [aria-current]::before{background:var(--ink)}
.vgl>p{color:var(--leise);margin:6px 0 20px}
.kurz{display:none}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%}
.vgl th,.vgl td{padding:0;border-bottom:1px solid var(--linie);text-align:center;height:48px}
.vgl tbody th{text-align:left;font-weight:400;line-height:1.3;padding:8px 14px;width:46%}
.vgl thead th,.vgl thead td{height:38px;font-size:14px;font-weight:700;background:var(--kopf);border:0}
.vgl td a{display:grid;place-items:center;height:48px;min-width:26px}.vgl td a::after{content:"";width:18px;height:18px;border-radius:50%;background:var(--ink)}
.vgl td a:hover::after{outline:3px solid var(--kopf)}.vgl td i{display:block;width:4px;height:4px;border-radius:50%;background:var(--linie);margin:auto}
.vgl tbody tr:first-child td a::after{background:var(--akz)}.vgl .n{font-weight:700;font-size:20px}.vgl thead .n{font-size:14px;padding-right:10px}
.zwei{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:40px 56px}
ul{list-style:none;margin:18px 0 0;padding:0}li{padding:12px 0;border-top:1px solid var(--fein)}li:first-child{border-top:0}
li div>a{display:block;line-height:1.35}li small{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:3px}
.merk{flex:none;width:44px;min-height:44px;margin:-13px -12px -13px 0;padding:0;border:0;background:none;color:var(--leise)}.merk svg{width:21px;height:21px;stroke-width:1.7;stroke-linejoin:round}.merk[aria-pressed=true]{color:var(--ink)}.merk[aria-pressed=true] svg{fill:currentColor}
.feld .klein{display:flex;justify-content:space-between;align-items:center;gap:8px}li p{margin:6px 0;color:var(--leise)}
.zwei .mb{padding-top:0}.zwei .mb .bild{margin-bottom:12px}.zwei .mb div>a{font-size:20px;line-height:1.3}
.raster{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:28px}.raster li{border:0;padding:0}.raster .bild{margin-bottom:10px}
.fuehrt{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);column-gap:44px;align-items:start}
.fuehrt li:first-child{grid-row:1/span 9;padding:0}.fuehrt li:first-child div>a{font-size:24px;line-height:1.2;margin-top:16px}
.fuehrt li:nth-child(2){border-top:0;padding-top:0}.um.fuehrt{grid-template-columns:minmax(0,2fr) minmax(0,3fr)}.um li{grid-column:1}.um li:first-child{grid-column:2}
.fuehrt .mb:not(:first-child),.paare .mb{display:grid;grid-template-columns:128px minmax(0,1fr);gap:16px;align-items:start}
.paare{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px 44px}.paare li{border:0;padding:0}.paare p{display:none}
.spalte li{border:0;padding:0}.spalte li+li{margin-top:18px}.alle .mb,.spalte .mb:not(:first-child){display:grid;grid-template-columns:112px minmax(0,1fr);gap:14px;align-items:start}
.alle .mb .bild,.spalte .mb:not(:first-child) .bild{aspect-ratio:4/3;margin:0}.alle .mb div>a,.spalte .mb:not(:first-child) div>a{font-size:16px;line-height:1.35}
figure{margin:0 0 36px}figure h3,h3.t{font-size:20px;font-weight:700}figure p{margin:2px 0 16px;color:var(--leise)}
.linie{position:relative;height:180px}.linie svg{position:absolute;inset:0;width:100%;height:100%}
polyline{fill:none;stroke:var(--ink);stroke-width:2.5;vector-effect:non-scaling-stroke;stroke-linejoin:round}
.linie>b{position:absolute;width:14px;height:14px;margin:-7px;border-radius:50%;background:var(--ink)}
.felder{position:absolute;inset:0;display:flex}.felder i{flex:1}.felder i.hier{background:linear-gradient(var(--ink),var(--ink)) center/1px 100% no-repeat}.felder,.balken{touch-action:pan-y;cursor:crosshair}
.balken{display:flex;gap:2px;height:180px}.balken i{flex:1;position:relative}.balken b{position:absolute;inset-inline:0;background:var(--linie)}
.balken .tief b{background:var(--akz)}.balken i.hier b{background:var(--ink)}
.achse{display:flex;justify-content:space-between;font-size:14px;color:var(--leise);margin:8px 0 4px}
.bewegt .vgl td a::after{transform:scale(0)}.bewegt .vgl .da td a::after{transform:none;transition:transform .4s cubic-bezier(.3,1.5,.5,1) calc(var(--i)*45ms)}
.bewegt .linie svg{clip-path:inset(-9px 100% -9px 0)}.bewegt .da .linie svg{clip-path:inset(-9px 0 -9px 0);transition:clip-path 1.1s cubic-bezier(.5,0,.2,1)}
.bewegt .linie>b{transform:scale(0)}.bewegt .da .linie>b{transform:none;transition:transform .35s cubic-bezier(.3,1.6,.5,1) 1s}
.bewegt .balken b{transform:scaleY(0);transform-origin:bottom}.bewegt .da .balken b{transform:none;transition:transform .5s cubic-bezier(.2,.8,.3,1) calc(var(--i)*22ms)}
@supports(animation-timeline:view()){.bewegt .folie img{scale:1.14;animation:gleiten linear both;animation-timeline:view(inline)}}@keyframes gleiten{from{translate:6% 0}to{translate:-6% 0}}
.bewegt #lesen[open]:not(.wachsen){animation:rein .3s cubic-bezier(.2,.8,.3,1)}@keyframes rein{from{translate:0 40px;opacity:0}}
.bewegt #verlauf div{animation:rein .25s ease-out}::view-transition-group(foto){animation-duration:.38s;animation-timing-function:cubic-bezier(.3,.8,.3,1)}
#mikro.an{animation:puls 1.4s ease-in-out infinite}@keyframes puls{50%{box-shadow:0 0 0 6px var(--kopf)}}
footer{padding-block:24px 32px;color:var(--leise);font-size:14px;border-top:1px solid var(--fein)}
#tip{position:fixed;z-index:9;pointer-events:none;background:var(--ink);color:var(--bg);font-size:14px;line-height:1.35;padding:7px 11px;border-radius:6px;max-width:290px;opacity:0}
button{font:inherit;font-weight:500;min-height:48px;border-radius:6px;border:1px solid var(--ink);background:var(--bg);color:var(--ink);padding:0 18px;cursor:pointer}
button:focus-visible,input:focus-visible{outline:3px solid var(--akz);outline-offset:2px}
button svg{display:block;width:24px;height:24px;margin:auto;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round}
#leiste{display:none;position:sticky;bottom:0;margin-top:auto;z-index:5;gap:8px;justify-content:center;background:var(--bg);border-top:1px solid var(--linie);padding:10px max(4vw,18px) calc(10px + env(safe-area-inset-bottom))}
.fragbar #leiste{display:flex}#nf{flex:0 1 420px;background:var(--ink);color:var(--bg)}#ns,#mikro{flex:none;width:56px;padding:0}[hidden]{display:none!important}
#lesen{margin:0 0 0 auto;width:min(620px,100vw);max-width:none;height:100dvh;max-height:none;border:0;padding:0 28px;background:var(--bg);color:var(--ink);overflow-y:auto}
#lesen[open]{display:flex;flex-direction:column}#lesen>*{flex:none}#lesen::backdrop{background:#0009}
#lesen h2{font-size:28px;font-weight:400;margin-bottom:6px}#lq{color:var(--leise);margin-bottom:20px;display:flex;justify-content:space-between;align-items:center;gap:12px}#lq .merk{width:auto;display:flex;align-items:center;gap:6px;margin-right:0}
#lb:not(:empty){margin:0 -28px 22px}#lb .bild{aspect-ratio:2/1;border-radius:0}#lb:empty+h2{margin-top:24px;padding-right:60px}
#zu{position:sticky;top:12px;align-self:flex-end;z-index:2;width:48px;margin-bottom:-48px;padding:0}
#fragen{display:flex;gap:8px;margin:auto -28px 0;padding:10px 28px calc(10px + env(safe-area-inset-bottom));position:sticky;bottom:0;background:var(--bg);border-top:1px solid var(--linie)}
#frage{flex:1;min-height:48px;font:inherit;border-radius:6px;border:1px solid var(--leise);background:var(--bg);color:var(--ink);padding:0 14px}
#fragen button:last-child,#mikro.an{background:var(--ink);color:var(--bg)}#mikro.an svg{fill:currentColor}
#verlauf div{white-space:pre-line;font-size:17px;line-height:1.6;margin-bottom:18px}#verlauf .ich{font-weight:500;background:var(--hell);padding:10px 16px;border-radius:6px;width:fit-content;margin-left:auto}
#fragen{flex-wrap:wrap}#gespr{flex:1 0 100%;display:flex;gap:8px}#reden{flex:1;display:flex;align-items:center;justify-content:center;gap:10px;background:var(--ink);color:var(--bg)}#reden svg{fill:currentColor;flex:none;margin:0}
#fragen:has(#gespr:not([hidden])) button:last-child{background:var(--hell);color:var(--ink)}#reden[data-s=hoert] svg{animation:hoeren 1.1s ease-in-out infinite}#reden[data-s=denkt] span{animation:denken 1.4s ease-in-out infinite}@keyframes hoeren{50%{scale:1.35}}@keyframes denken{50%{opacity:.45}}
#app,#ls{border:0;background:none;padding:0;font-weight:500;text-decoration:underline;text-underline-offset:3px}
#technik h3,#wissenschaft h3{margin:44px 0 18px}#technik .nur+h3{margin-top:0}.fuehrt+.raster{margin-top:32px}
#verlauf:empty+.unten{display:none}.voll{background:var(--ink);color:var(--bg);margin-bottom:18px}#verlauf .wart{color:var(--leise)}.unten{display:flex;flex-wrap:wrap;gap:12px 18px;align-items:center;margin:4px 0 24px}.unten a{font-weight:500;text-decoration:underline;text-underline-offset:3px}
#brief{margin:0;width:100vw;max-width:none;height:100dvh;max-height:none;border:0;padding:0;background:var(--bg);color:var(--ink);overflow:clip}#brief::backdrop{background:var(--bg)}
#brief[open]{display:flex;flex-direction:column}#bl{flex:none;display:flex;gap:5px;padding:calc(12px + env(safe-area-inset-top)) 18px 10px}
#bl i{flex:1;height:4px;border-radius:2px;background:var(--kopf);overflow:clip}#bl b{display:block;height:100%;background:var(--ink);transform:scaleX(0);transform-origin:left}
#bzu{position:absolute;z-index:2;right:12px;top:calc(38px + env(safe-area-inset-top));width:48px;padding:0}
#bb{flex:0 0 42dvh;position:relative;overflow:clip;background:var(--hell)}#bb>*{position:absolute;inset:0}#bb .bild{aspect-ratio:auto;border-radius:0}.bewegt #bb>*{animation:blende .5s ease-out}@keyframes blende{from{opacity:0}}
.bewegt #bb>.bild img{animation:fahrt 16s linear both}.bewegt .haelt #bb img{animation-play-state:paused}@keyframes fahrt{from{scale:1.02}to{scale:1.14;translate:0 -2%}}
#bb .mosaik{display:grid;grid-template:repeat(2,minmax(0,1fr))/repeat(3,minmax(0,1fr));gap:3px;background:var(--bg)}#bb .mosaik .bild{height:100%}.bewegt .mosaik .bild{animation:blende .5s ease-out calc(var(--i)*170ms) both}
#bb figure{margin:0;padding:22px 18px;background:var(--bg);display:flex;flex-direction:column}#bb figure h3{font-size:26px;padding-right:56px}#bb .linie,#bb .balken{flex:1;height:auto;min-height:0}#bb .felder,#bb figcaption{display:none}
#bt{flex:1;min-height:0;overflow-y:auto;padding:18px 18px 8px;scrollbar-width:none}#bq{font-size:14px;color:var(--leise);margin-bottom:6px}#bh{font-size:26px;font-weight:400;margin-bottom:12px}
#bs>span{font-size:20px;line-height:1.5;color:var(--matt);transition:color .25s;cursor:pointer}#bs>.jetzt{color:var(--ink)}#bs>.war{color:var(--leise)}#bs .voll{margin-top:12px}
#bwarte{display:none;color:var(--leise);margin-top:10px;animation:denken 1.4s ease-in-out infinite}.wartet #bwarte{display:block}
#bk{flex:none;display:flex;justify-content:center;align-items:center;gap:26px;padding:8px 18px 12px}#bk button{width:52px;min-height:52px;padding:0;border:0;border-radius:50%;background:none}#bk svg{fill:currentColor;stroke-linejoin:round}
#bk #bp{width:68px;min-height:68px;background:var(--ink);color:var(--bg)}#bp svg{width:30px;height:30px}#bp[data-s=spricht] .pl,#bp:not([data-s=spricht]) .pa{display:none}
#bu{flex:none;display:flex;gap:8px;padding:10px 18px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--linie)}#bf{flex:1;display:flex;align-items:center;justify-content:center;gap:10px}#bf svg{margin:0}
#bu .merk{width:56px;min-height:48px;margin:0;border:1px solid var(--ink);color:var(--ink)}#bu .merk svg{width:24px;height:24px}.schluss #bb,.schluss #bq{display:none}.schluss #bt{padding-top:34px}.schluss #bh{padding-right:60px}
@media(min-width:761px){#bt{padding-inline:max(4vw,28px)}#bh{font-size:34px}#bs>span{font-size:25px}.schluss #bs{max-width:720px}}
@media(min-width:761px) and (orientation:landscape){#brief[open]:not(.schluss){display:grid;grid-template:auto minmax(0,1fr) auto auto/3fr 2fr}#brief:not(.schluss) #bl{grid-column:1/-1}#brief:not(.schluss) #bb{grid-row:2/-1}#bzu{right:18px}#bt{padding-top:70px}}
#bs2,#ls{white-space:nowrap}#stimmen,#konto{margin:auto auto 0;width:min(560px,100vw);max-width:none;max-height:88dvh;border:0;border-radius:12px 12px 0 0;padding:22px 18px calc(18px + env(safe-area-inset-bottom));background:var(--bg);color:var(--ink);overflow-y:auto}#stimmen::backdrop,#konto::backdrop{background:#0009}
#stimmen h2,#konto h2{font-size:25px;padding-right:60px}#stimmen>p{color:var(--leise);margin:6px 0 14px}#szu,#kzu{position:absolute;right:12px;top:12px;width:48px;padding:0}#konto ol{margin:14px 0 0;padding-left:22px}#konto li{margin-bottom:22px}#konto li>*{margin:0 0 12px}#konto li div,#konto form{display:flex;flex-wrap:wrap;gap:8px}#konto .voll{margin:0}#konto small{display:block;color:var(--leise)}#kcode{flex:1 1 180px;min-width:0;min-height:48px;font:inherit;border-radius:6px;border:1px solid var(--leise);background:var(--bg);color:var(--ink);padding:0 14px}#kstand:empty{display:none}#kstand{margin:20px 0 14px}#sliste button{display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:2px 14px;align-items:center;width:100%;min-height:64px;text-align:left;font-weight:400;border:0;border-top:1px solid var(--fein);border-radius:0;padding:10px 0}
#sliste i{grid-row:1/3;width:22px;height:22px;border-radius:50%;border:2px solid var(--leise)}#sliste [aria-checked=true] i{border:7px solid var(--ink)}#sliste small{grid-column:2;margin:0}#sliste em{grid-column:3;grid-row:1/3;font-style:normal;font-size:14px;color:var(--leise)}#shinweis{color:var(--ink)!important}#shinweis:empty{display:none}
@media(max-width:480px){#lesen{padding-inline:18px}#lb:not(:empty){margin-inline:-18px}#lesen h2{font-size:25px}#fragen{margin-inline:-18px;padding-inline:12px}#ns,#mikro{width:48px}}
@media(max-width:1000px){.vgl tbody th{width:36%}.vgl thead th,.vgl thead td{font-size:13px;letter-spacing:-.01em}.fuehrt,.um.fuehrt{grid-template-columns:repeat(2,minmax(0,1fr));gap:22px 32px}.fuehrt li,.um li,.um li:first-child{grid-column:auto;grid-row:auto;border:0;padding:0}
.fuehrt li:first-child{grid-column:1/-1}.fuehrt li:first-child.mb{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:32px;align-items:center}.fuehrt li:first-child div>a{margin-top:0}
.raster{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:760px){section{padding-block:22px 30px}h2{font-size:25px}header{padding-block:14px 6px}#weiter{margin-bottom:24px}#weiter button{max-width:none}nav{gap:20px}
.zwei,.fuehrt,.um.fuehrt,.paare{grid-template-columns:minmax(0,1fr)}.um li,.um li:first-child{grid-column:1}
.buehne{padding-top:14px}.spur{gap:12px}.folie{flex-basis:86vw}.folie .bild{height:auto;aspect-ratio:1;max-height:44vh}.feld{width:auto;margin:-60px 26px 0 0;padding:16px 16px 0 0}.feld h2{font-size:27px}
.fuehrt .mb:not(:first-child),.paare .mb{display:grid;grid-template-columns:112px minmax(0,1fr);gap:14px;align-items:start}
.raster{display:flex;gap:14px;overflow-x:auto;scroll-snap-type:x mandatory;scrollbar-width:none;margin-inline:calc(-1*max(4vw,18px));padding-inline:max(4vw,18px);scroll-padding-inline:max(4vw,18px)}
.raster li{flex:0 0 64vw;scroll-snap-align:start}.raster .bild{aspect-ratio:4/3}.paare{gap:18px}.fuehrt,.um.fuehrt{gap:18px}.fuehrt li:first-child.mb{display:block}.fuehrt li:first-child div>a{font-size:22px;margin-top:14px}
.fuehrt .mb:not(:first-child) .bild,.paare .bild{aspect-ratio:4/3}
.vgl table,.vgl tbody{display:block}.vgl thead,.vgl td:has(i),.vgl td.n{display:none}.vgl tr{display:flex;flex-wrap:wrap;gap:6px;border-bottom:1px solid var(--fein);padding:12px 0}
.vgl tbody th{flex:0 0 100%;height:auto;border:0;padding:0 0 4px}.vgl td{border:0;height:auto}.vgl td a{height:auto;min-width:0}
.vgl td a::after,.vgl tbody tr:first-child td a::after{content:attr(data-k);width:auto;height:auto;border-radius:6px;background:var(--hell);color:var(--ink);font-size:14px;line-height:20px;padding:5px 10px}
.vgl>p,.vgl .lang,.vgl:not(:has(tr:nth-child(8))),.vgl tbody tr:nth-child(-n+7){display:none}.vgl .kurz{display:inline}.vgl h2{margin-bottom:8px}}
'''

SCHRIFT = '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Google+Sans:wght@400..700&display=swap">'

MIKRO = '''<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/></svg>'''
# Lesezeichen und Tasten des Briefings
ZEICHEN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6.5 4h11v16l-5.5-4.2L6.500 20z"/></svg>'
PLAY = '<svg class="pl" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5.500v13l10.500-6.500z"/></svg>'
BRIEFING = f'''<dialog id="brief" aria-label="Dein Morgen zum Anhören"><div id="bl" aria-hidden="true"></div><button id="bzu" type="button" aria-label="Schließen">✕</button>
<div id="bb" aria-hidden="true"></div><div id="bt"><p id="bq"></p><h2 id="bh"></h2><div id="bs"></div><p id="bwarte">Claude stellt deinen Morgen zusammen …</p></div>
<div id="bk"><button id="bz" type="button" aria-label="Voriges Thema"><svg viewBox="0 0 24 24"><path d="M18 6v12l-8.500-6zM6 6v12"/></svg></button>
<button id="bp" type="button" aria-label="Abspielen">{PLAY}<svg class="pa" viewBox="0 0 24 24" aria-hidden="true"><path d="M8.500 6v12M15.500 6v12" stroke-width="4"/></svg></button>
<button id="bw" type="button" aria-label="Nächstes Thema"><svg viewBox="0 0 24 24"><path d="M6 6v12l8.500-6zM18 6v12"/></svg></button></div>
<div id="bu"><button id="bf" type="button">{MIKRO}<span>Nachfragen</span></button><button id="bs2" type="button">Stimme</button></div></dialog>
<dialog id="stimmen" aria-labelledby="sh"><button id="szu" type="button" aria-label="Schließen">✕</button><h2 id="sh">Wer soll sprechen?</h2><p>Tippe auf eine Stimme, um sie zu hören und auszuwählen. Der Preis gilt ungefähr für ein Briefing.</p><p id="shinweis" role="status"></p><div id="sliste" role="radiogroup" aria-labelledby="sh"></div></dialog>'''
LESEFENSTER = f'''<div id="leiste"><button id="nf" type="button">Nachfragen</button><button id="ns" type="button" aria-label="Mit Sprache nachfragen">{MIKRO}</button></div>
<dialog id="lesen" aria-labelledby="lt"><button id="zu" aria-label="Schließen">✕</button>
<div id="lb"></div><h2 id="lt"></h2><p id="lq"></p><div id="verlauf" aria-live="polite"></div>
<p class="unten"><button id="vor" type="button">Vorlesen</button><a id="orig" target="_blank" rel="noopener noreferrer">Original lesen</a><button id="app" type="button" hidden>In die Claude-App</button><button id="ls" type="button" hidden>Stimme</button></p>
<form id="fragen"><div id="gespr" hidden><button id="reden" type="button">{MIKRO}<span></span></button><button id="schluss" type="button" hidden>Beenden</button></div>
<button id="mikro" type="button" aria-label="Sprechen">{MIKRO}</button><input id="frage" autocomplete="off" maxlength="1000" enterkeyhint="send" placeholder="Frag nach …" aria-label="Deine Frage">
<button>Fragen</button></form></dialog><template id="zeichen">{ZEICHEN}</template>{BRIEFING}'''

SKRIPT = r'''
const tip=document.getElementById('tip');
const titel=m=>{const t=document.getElementById('lt'),b=document.createElement('b');b.textContent=m.kopf?m.kopf+': ':'';t.replaceChildren(b,m.titel)};
const zeig=(f,touch)=>{document.querySelector('.hier')?.classList.remove('hier');const kurve=f?.closest('.felder,.balken');if(!f||touch&&!kurve){tip.style.opacity=0;return}
if(kurve)f.classList.add('hier');tip.textContent=f.dataset.t;const r=f.getBoundingClientRect(),b=tip.getBoundingClientRect();
tip.style.left=Math.max(8,Math.min(innerWidth-b.width-8,r.left+r.width/2-b.width/2))+'px';
tip.style.top=(r.top>b.height+62?r.top-b.height-6:r.bottom+6)+'px';tip.style.opacity=1};
document.addEventListener('pointerover',z=>zeig(z.target.closest?.('[data-t]'),z.pointerType==='touch'));document.addEventListener('focusin',z=>zeig(z.target.closest('[data-t]')));
// mit dem Finger über Kurven und Balken fahren
document.addEventListener('pointermove',z=>{if(z.pointerType==='touch'&&z.target.closest?.('.felder,.balken'))zeig(document.elementFromPoint(z.clientX,z.clientY)?.closest('[data-t]'),true)});
addEventListener('scroll',()=>tip.style.opacity=0,{passive:true});
const ruhig=matchMedia('(prefers-reduced-motion:reduce)').matches,sanft=ruhig?'auto':'smooth';
if(!ruhig){document.documentElement.classList.add('bewegt');const da=new IntersectionObserver(l=>l.forEach(x=>{if(x.isIntersecting){x.target.classList.add('da');da.unobserve(x.target)}}),{threshold:.35});
document.querySelectorAll('.vgl tbody tr,figure').forEach(x=>da.observe(x))}
// Topthemen: Marken zeigen, wo man ist, und springen
const spur=document.querySelector('.spur');if(spur){const folien=[...spur.children],marken=[...document.querySelectorAll('.marken button')];
const hier=i=>marken.forEach((m,k)=>m.toggleAttribute('aria-current',k===i));hier(0);
spur.addEventListener('scroll',()=>{const ende=spur.scrollLeft+spur.clientWidth>spur.scrollWidth-4,x=spur.scrollLeft+spur.clientWidth*.3;hier(ende?folien.length-1:Math.max(0,folien.findLastIndex(f=>f.offsetLeft-spur.offsetLeft<x)))},{passive:true});
marken.forEach((m,i)=>m.addEventListener('click',()=>spur.scrollTo({left:folien[i].offsetLeft-folien[0].offsetLeft,behavior:sanft})))}
// Reiter: jeder zeigt nur seinen Bereich, gewechselt wird durch Tippen, Wischen oder die Zurück-Taste
const wurzel=document.documentElement,leiste=document.querySelector('nav'),kopfzeile=document.querySelector('header'),weiter=document.getElementById('weiter'),orte={};wurzel.classList.add('reiter');
for(const a of [...leiste.children])if(!document.getElementById(a.hash.slice(1)))a.remove();
const namen=()=>[...leiste.children].map(a=>a.hash.slice(1)),neben=d=>namen()[namen().indexOf(reiter)+d];let reiter=namen()[0];
const zeigeReiter=()=>{document.querySelectorAll('.r').forEach(x=>x.classList.toggle('an',x.dataset.r===reiter));for(const a of leiste.children)a.removeAttribute('aria-current');
const a=leiste.querySelector(`[href="#${reiter}"]`),n=neben(1);a.setAttribute('aria-current','page');leiste.scrollTo({left:a.offsetLeft-leiste.clientWidth/2+a.offsetWidth/2,behavior:sanft});
weiter.hidden=!n||n==='gemerkt';if(!weiter.hidden)weiter.querySelector('b').textContent=leiste.querySelector(`[href="#${n}"]`).textContent};
const wechsle=(neu,vonVorn,ablegen=true)=>{const l=namen();if(!l.includes(neu))return;if(neu===reiter){scrollTo({top:0,behavior:sanft});return}
if(ablegen){if(neu===l[0]&&history.state?.r)return history.back();history[history.state?.r?'replaceState':'pushState']({r:neu},'')}
const h=kopfzeile.offsetHeight,y=Math.max(vonVorn?0:orte[neu]||0,Math.min(scrollY,h));orte[reiter]=scrollY;wurzel.style.setProperty('--von',l.indexOf(neu)>l.indexOf(reiter)?'44px':'-44px');wurzel.classList.add('gewechselt');
reiter=neu;dispatchEvent(new Event('reiter'));zeigeReiter();scrollTo({top:y,behavior:'instant'})};
if(history.state?.r)history.replaceState(null,'');addEventListener('popstate',e=>wechsle(e.state?.r||namen()[0],false,false));
leiste.addEventListener('click',e=>{const a=e.target.closest('a');if(a){e.preventDefault();wechsle(a.hash.slice(1))}});weiter.querySelector('button').onclick=()=>wechsle(neben(1),true);
// Wischen wechselt den Reiter, außer der Finger liegt auf etwas, das selbst seitlich rollt
let fx=null,fy;addEventListener('touchstart',e=>{const t=e.touches[0];fx=null;if(e.touches.length>1||e.target.closest('dialog,nav,.felder,.balken'))return;
for(let n=e.target;n&&n!==document.body;n=n.parentElement)if(n.scrollWidth>n.clientWidth+4&&/auto|scroll/.test(getComputedStyle(n).overflowX))return;fx=t.clientX;fy=t.clientY},{passive:true});
addEventListener('touchend',e=>{if(fx===null)return;const t=e.changedTouches[0],dx=t.clientX-fx,dy=t.clientY-fy;fx=null;if(Math.abs(dx)>64&&Math.abs(dx)>2*Math.abs(dy)&&neben(dx<0?1:-1))wechsle(neben(dx<0?1:-1))},{passive:true});
zeigeReiter();

// Lesefenster: nur wenn die Seite vom lokalen Dienst kommt, sonst führen Klicks direkt zum Artikel
const $=i=>document.getElementById(i),fenster=$('lesen'),schluessel=document.querySelector('meta[name=schluessel]')?.content;
const dienst=window.dienst||schluessel&&{sw:'/sw.js',artikel:id=>fetch('/artikel/'+id,{headers:{'X-Schluessel':schluessel}}).then(r=>r.ok?r.json():Promise.reject()),
async*frage(id,verlauf,signal){const r=await fetch('/frage',{method:'POST',signal,headers:{'Content-Type':'application/json','X-Schluessel':schluessel},body:JSON.stringify({id,verlauf})});
if(!r.ok)throw Error(await r.text());const l=r.body.pipeThrough(new TextDecoderStream).getReader();for(let s;!(s=await l.read()).done;)yield s.value}};
if(dienst){
navigator.serviceWorker?.register(dienst.sw).catch(()=>{});
let id,akt,verlauf=[],aktiv=null,gespraech=false,hoerer=null,lauf=0,pausen=0,wach=null,hell=false;
const Erkennung=window.SpeechRecognition||window.webkitSpeechRecognition;$('mikro').hidden=true;$('gespr').hidden=$('ns').hidden=!Erkennung;document.body.classList.add('fragbar');
const blase=(t,k='')=>{const d=document.createElement('div');d.className=k;d.textContent=t;$('verlauf').append(d);return d};
const stand=s=>{$('reden').dataset.s=s;$('reden').querySelector('span').textContent={aus:id==='heute'?'Mit Claude sprechen':'Mit Claude darüber sprechen',hoert:'Ich höre dir zu …',denkt:'Ich denke nach …',spricht:'Unterbrechen'}[s];
$('schluss').hidden=s==='aus';$('frage').placeholder=s==='hoert'?'Sprich einfach los …':'Oder tippe eine Frage …'};
// Bildschirm anlassen, solange gesprochen wird
const licht=an=>{hell=an;if(!an){wach?.release().catch(()=>{});wach=null}else if(!wach||wach.released)navigator.wakeLock?.request('screen').then(w=>hell?wach=w:w.release()).catch(()=>{})};
const besteStimme=()=>speechSynthesis.getVoices().filter(v=>v.lang.startsWith('de')).sort((a,b)=>/Google|Natural/.test(b.name)-/Google|Natural/.test(a.name))[0];
// Natürliche Stimme: Rohton mit 24.000 Werten je Sekunde, der schon spielt, während der Rest noch entsteht
const RATE=24000;let tonwerk=null,klang=null,tonweg='';
const ton=()=>{tonwerk??=new AudioContext({sampleRate:RATE});if(tonwerk.state==='suspended')tonwerk.resume();return tonwerk};
let wahl=localStorage.getItem('mb-stimme');if(!dienst.stimmen?.[wahl])wahl=Object.keys(dienst.stimmen||{})[0]||'handy';
const natuerlich=()=>!!dienst.stimmen?.[wahl]?.modell&&!tonweg&&!!localStorage.getItem('mb-openrouter')&&!!window.AudioContext;
// Holt einen Text als Ton. Mit Ablage bleibt er auf dem Gerät, Nochmalhören kostet dann nichts.
const lade=(text,wer=wahl,ablage='')=>{const q={text,wer,teile:[],laenge:0,pausen:[],fertig:false,fehler:null,hoerer:new Set,ab:new AbortController};let leise=0;
const nimm=b=>{const roh=new Int16Array(b),t=Float32Array.from(roh,x=>x/32768);
for(let i=0;i+480<=t.length;i+=480){let h=0;for(let j=i;j<i+480;j+=4)h=Math.max(h,Math.abs(t[j]));const wo=q.laenge+i;if(h<.014){if(!leise)leise=wo||1}else{if(leise&&wo-leise>RATE*.16)q.pausen.push([leise,wo]);leise=0}}
q.teile.push(t);q.laenge+=t.length;q.hoerer.forEach(f=>f())};
(async()=>{try{let lager,schl;if(ablage&&window.caches){const h=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(wer+'|'+JSON.stringify(dienst.stimmen[wer])+'|'+text));schl=new URL('ton/'+[...new Uint8Array(h)].slice(0,16).map(x=>x.toString(16).padStart(2,'0')).join(''),location.href).href;
lager=await caches.open(ablage).catch(()=>null);const da=await lager?.match(schl);if(da)nimm(await da.arrayBuffer())}
if(!q.laenge){let rest=new Uint8Array(0);const alles=[],weg=ganz=>{const n=ganz?rest.length&~1:Math.floor(rest.length/4800)*4800;if(n){const b=rest.slice(0,n);rest=rest.slice(n);alles.push(b);nimm(b.buffer)}};
for await(const x of dienst.sprich(text,wer,q.ab.signal)){const n=new Uint8Array(rest.length+x.length);n.set(rest);n.set(x,rest.length);rest=n;weg()}weg(true);if(!q.laenge)throw Error('Es kam kein Ton.');
lager?.put(schl,new Response(new Blob(alles))).catch(()=>{})}}catch(x){q.fehler=x}q.fertig=true;q.hoerer.forEach(f=>f())})();return q};
const spieleAb=(q,von,danach)=>{const c=ton(),plan=[],knoten=new Set;let i=0,basis=0,naechst=0,aus=false;
const pruef=()=>{if(!aus&&q.fertig&&i===q.teile.length&&!knoten.size){aus=true;q.hoerer.delete(lauf);danach()}};
const lauf=()=>{if(aus)return;if(naechst<c.currentTime+.02){if(!q.fertig&&q.laenge-Math.max(basis,von)<RATE*(plan.length?.9:.3))return;naechst=c.currentTime+.06}
while(i<q.teile.length){const t=q.teile[i++],a=Math.max(0,Math.floor(von)-basis);basis+=t.length;if(a>=t.length)continue;const n=t.length-a,b=c.createBuffer(1,n,RATE),k=c.createBufferSource();b.copyToChannel(a?t.subarray(a):t,0);k.buffer=b;k.connect(c.destination);k.start(naechst);plan.push([naechst,basis-n,n]);naechst+=n/RATE;knoten.add(k);k.onended=()=>{knoten.delete(k);lauf();pruef()}}pruef()};
const wo=()=>{let p=von;for(const[z,o,n]of plan){if(z>c.currentTime)break;p=o+Math.min(n,(c.currentTime-z)*RATE)}return p};
q.hoerer.add(lauf);setTimeout(lauf);return{wo,laeuft:()=>plan.length>0,stopp(){const p=wo();aus=true;q.hoerer.delete(lauf);knoten.forEach(k=>{k.onended=null;try{k.stop()}catch{}});knoten.clear();return p}}};
const still=()=>{lauf++;klang?.();klang=null;if(speechSynthesis.speaking||speechSynthesis.pending)speechSynthesis.cancel();$('vor').textContent='Vorlesen'};
// Spricht Satz für Satz mit, während die Antwort noch entsteht. Punkte in „25. Dezember“ oder „Dr.“ beenden keinen Satz.
const SATZ=/^[\s\S]*?(?:(?:[^\d\s.]{3,}[.!?]|[!?])["»“)]*\s+(?=[A-ZÄÖÜ„«"\d])|\n+)/;
const sprecher=danach=>natuerlich()?sprecherTon(danach):sprecherHandy(danach);
// Erst ein kurzes Stück für den schnellen Einstieg, dann größere, damit die Betonung über mehrere Sätze trägt
const sprecherTon=danach=>{still();const n=lauf;let puffer='',zu=false,reihe=[],spielt=null,erstes=true,ersatz=null;
klang=()=>{spielt?.k.stopp();[spielt?.q,...reihe].forEach(q=>q?.ab.abort())};
const schub=eilig=>{if(reihe.length)return;let t='',p=puffer;for(let m;m=p.match(SATZ);p=p.slice(m[0].length)){t+=m[0];if(erstes&&t.length>50)break}if(zu&&!(erstes&&t.length>50)){t+=p;p=''}
if(!t.trim()||!zu&&!eilig&&t.length<(erstes?50:140))return;erstes=false;puffer=p;reihe.push(lade(t.trim()))};
const weiter=()=>{if(n!==lauf||spielt||ersatz)return;const q=reihe.shift();if(!q){schub(true);if(reihe.length)return weiter();if(zu&&!puffer.trim())danach();return}
spielt={q,k:spieleAb(q,0,()=>{if(n!==lauf)return;spielt=null;if(q.fehler&&!q.laenge){const rest=[q,...reihe].map(x=>x.text).join(' ')+' '+puffer;tonFehler(q.fehler);ersatz=sprecherHandy(danach);ersatz.dazu(rest);if(zu)ersatz.ende();return}schub();weiter()})};schub()};
return{dazu(t){if(ersatz)return ersatz.dazu(t);if(n!==lauf)return;puffer+=t;schub();weiter()},ende(){if(ersatz)return ersatz.ende();if(n!==lauf)return;zu=true;schub();weiter()}}};
const tonFehler=x=>{tonweg=x.message;if(fenster.open)blase('Die natürliche Stimme geht gerade nicht, deshalb spricht das Handy. '+x.message,'wart')};
const sprecherHandy=danach=>{still();const n=lauf;let puffer='',offen=0,zu=false;const pruef=()=>{if(n===lauf&&zu&&!offen)danach()};
const stimme=besteStimme();
const sag=t=>{if(!t.trim())return;offen++;const u=new SpeechSynthesisUtterance(t.trim());u.lang='de-DE';if(stimme)u.voice=stimme;u.onend=u.onerror=()=>{offen--;pruef()};speechSynthesis.speak(u)};
return{dazu(t){if(n!==lauf)return;puffer+=t;for(let m;m=puffer.match(SATZ);puffer=puffer.slice(m[0].length))sag(m[0])},ende(){if(n!==lauf)return;sag(puffer);puffer='';zu=true;pruef()}}};
// Bricht die laufende Antwort ab, behält aber, was schon da ist
const abbrechen=()=>{const a=aktiv;if(!a)return;aktiv=null;a.ab.abort();if(a.t.trim())verlauf.push({rolle:'claude',text:a.t});else a.d.remove()};
const sende=async frage=>{abbrechen();still();if(frage){verlauf.push({rolle:'nutzer',text:frage});blase(frage,'ich')}
const a=aktiv={ab:new AbortController,t:'',d:blase(frage?'Claude denkt nach …':'Claude liest den Artikel …','wart')},mund=gespraech?sprecher(()=>gespraech?hoere():stand('aus')):null;
if(mund)stand('denkt');a.d.scrollIntoView({block:'nearest',behavior:sanft});
try{for await(const s of dienst.frage(id,verlauf,a.ab.signal,gespraech)){if(aktiv!==a)return;a.t+=s;a.d.className='';a.d.textContent=a.t;if(mund&&gespraech)stand('spricht');mund?.dazu(s)}
if(aktiv!==a)return;if(!a.t.trim())throw Error('Es kam keine Antwort.');
aktiv=null;verlauf.push({rolle:'claude',text:a.t});mund?.ende()}
catch(x){if(aktiv!==a)return;aktiv=null;a.d.className='wart';a.d.textContent=x.knopf?x.message:'Das hat nicht geklappt: '+x.message;if(frage)verlauf.pop();
if(x.knopf){const b=document.createElement('button');b.type='button';b.className='voll';b.textContent=x.knopf;b.onclick=x.tun;$('verlauf').append(b)}ende()}};
const hoere=()=>{still();const h=hoerer=new Erkennung;h.lang='de-DE';h.interimResults=true;let text='';stand('hoert');
// Android liefert Zwischenstände teils doppelt, deshalb Wiederholtes ersetzen statt anhängen
h.onresult=e=>{text=[...e.results].reduce((t,x)=>{const n=x[0].transcript;return n.trim().toLowerCase().startsWith(t.trim().toLowerCase())?n:t+n},'');$('frage').value=text};
h.onerror=e=>{if(e.error==='no-speech'||e.error==='aborted')return;pausen=9;blase(/not-allowed/.test(e.error)?'Das Mikrofon ist für diese Seite nicht freigegeben. Tippe in Chrome auf das Symbol neben der Adresse und erlaube es.':'Die Spracherkennung ist gerade nicht erreichbar.','wart')};
h.onend=()=>{if(hoerer!==h)return;hoerer=null;$('frage').value='';const f=text.trim();if(f&&fenster.open){pausen=0;sende(f)}else if(gespraech&&++pausen<3)hoere();else ende()};
try{h.start()}catch{ende()}};
const ende=()=>{gespraech=false;const h=hoerer;hoerer=null;h?.abort();still();stand('aus');licht(false)};
const beginne=()=>{if(natuerlich())ton();gespraech=true;pausen=0;licht(true);hoere()};
const oeffne=async(kennung,m,von)=>{tip.style.opacity=0;let neu;const bauen=async()=>{id=kennung;akt=m;verlauf=[];stand('aus');$('app').hidden=!m.link;$('ls').hidden=!dienst.stimmen;$('verlauf').replaceChildren();$('frage').value='';$('lq').replaceChildren(m.quelle);if(m.link)$('lq').append(lesezeichen(kennung,true));titel(m);$('orig').hidden=!m.link;$('orig').href=m.link;
$('lb').replaceChildren();if(m.bild){const s=neu=document.createElement('span'),i=new Image;s.className='bild';i.referrerPolicy='no-referrer';i.alt='';i.onerror=()=>s.remove();i.src=m.bild;s.append(i);$('lb').append(s);
if(von){von.style.viewTransitionName='';s.style.viewTransitionName='foto';await Promise.race([i.decode().catch(()=>{}),new Promise(r=>setTimeout(r,400))])}}
fenster.classList.toggle('wachsen',!!von);fenster.showModal();fenster.scrollTop=0};
if(!m.bild||ruhig||!document.startViewTransition)von=null;if(!von)return bauen();
von.style.viewTransitionName='foto';const t=document.startViewTransition(bauen);t.finished.finally(()=>{if(neu)neu.style.viewTransitionName=''});await t.updateCallbackDone};
document.addEventListener('click',e=>{const a=e.target.closest('a[data-a]');if(!a||e.ctrlKey||e.metaKey||e.shiftKey)return;e.preventDefault();
dienst.artikel(a.dataset.a).then(async m=>{const b=a.closest('.folie,li')?.querySelector('.bild:has(img)');await oeffne(a.dataset.a,m,b&&b.querySelector('img').src===m.bild?b:null);$('zu').focus();sende()}).catch(()=>window.open(a.href,'_blank','noopener'))});
const zumTag=()=>oeffne('heute',{titel:'Was möchtest du wissen?',quelle:'Frag zu den Nachrichten von heute, getippt oder gesprochen.',kopf:'',link:''});
$('nf').onclick=()=>{zumTag();$('frage').focus()};$('ns').onclick=()=>{zumTag();beginne()};
$('fragen').onsubmit=e=>{e.preventDefault();const f=$('frage').value.trim();if(f){$('frage').value='';sende(f)}};
$('reden').onclick=()=>{if(!gespraech)beginne();else if(hoerer)hoerer.stop();else{abbrechen();hoere()}};$('schluss').onclick=ende;
$('vor').onclick=()=>{if($('vor').textContent==='Stopp')return ende();const t=verlauf.findLast(v=>v.rolle==='claude');if(!t)return;ende();if(natuerlich())ton();const m=sprecher(still);$('vor').textContent='Stopp';m.dazu(t.text);m.ende()};
// Übergabe an die Claude-App: dort geht es im Sprachmodus weiter
$('app').onclick=()=>{const text=`Ich möchte mit dir über diesen Artikel sprechen. Lies ihn bitte zuerst und gib mir dann einen kurzen Einstieg.\n${akt.quelle}: ${akt.kopf?akt.kopf+': ':''}${akt.titel}\n${akt.link}`;
navigator.share?navigator.share({text}).catch(()=>{}):window.open('https://claude.ai/new?q='+encodeURIComponent(text),'_blank','noopener')};
// Merkliste: liegt nur auf diesem Gerät
const foto=(url,name)=>{const s=document.createElement('span'),b=document.createElement('b');s.className='bild';b.textContent=name;s.append(b);if(url){const i=new Image;i.referrerPolicy='no-referrer';i.alt='';i.onerror=()=>i.remove();i.src=url;s.append(i)}return s};
const fett=(kopf,rest)=>{const b=document.createElement('b');b.textContent=kopf?kopf+': ':'';return[b,rest]};
let gemerkt={};try{gemerkt=JSON.parse(localStorage.getItem('mb-gemerkt'))||{}}catch{}
function lesezeichen(kennung,wort){const b=document.createElement('button');b.type='button';b.className='merk';b.dataset.m=kennung;b.append($('zeichen').content.cloneNode(true));if(wort)b.append(document.createElement('span'));faerbe(b);return b}
function faerbe(b){const an=!!gemerkt[b.dataset.m],w=b.querySelector('span');b.setAttribute('aria-pressed',an);if(w)w.textContent=an?'Gemerkt':'Merken';else b.setAttribute('aria-label','Merken')}
const bereich=document.createElement('section'),reiterG=document.createElement('a'),anzahl=document.createElement('span');bereich.id='gemerkt';bereich.className='r';bereich.dataset.r='gemerkt';
reiterG.href='#gemerkt';reiterG.append('Gemerkt',anzahl);leiste.append(reiterG);document.querySelector('footer').before(bereich);
const zaehle=()=>{anzahl.textContent=Object.keys(gemerkt).length||''};
const zeigeGemerkt=()=>{const ul=document.createElement('ul'),h=document.createElement('h2');h.className='nur';h.textContent='Gemerkt';ul.className='paare';
for(const[k,m]of Object.entries(gemerkt).sort((a,b)=>b[1].am-a[1].am)){const li=document.createElement('li'),a=document.createElement('a'),d=document.createElement('div'),t=document.createElement('a'),q=document.createElement('small'),am=new Date(m.am);
a.href=t.href=m.link;a.dataset.a=t.dataset.a=k;a.tabIndex=-1;a.append(foto(m.bild,m.quelle));t.append(...fett(m.kopf,m.titel));q.append(`${m.quelle}, gemerkt am ${am.getDate()}.${am.getMonth()+1}.`,lesezeichen(k));d.append(t,q);li.className='mb';li.append(a,d);ul.append(li)}
if(!ul.children.length){const p=document.createElement('p');p.textContent='Hier liegt noch nichts. Tippe bei einer Meldung auf das Lesezeichen, dann findest du sie hier wieder, auch wenn die Ausgabe längst eine neue ist.';p.style.maxWidth='46ch';bereich.replaceChildren(h,p)}else bereich.replaceChildren(h,ul)};
let meldung=0;const melde=t=>{tip.textContent=t;const b=tip.getBoundingClientRect();tip.style.left=(innerWidth-b.width)/2+'px';tip.style.top=innerHeight-b.height-92+'px';tip.style.opacity=1;clearTimeout(meldung);meldung=setTimeout(()=>tip.style.opacity=0,2400)};
const merke=async k=>{if(gemerkt[k])delete gemerkt[k];else{const{titel,kopf,quelle,link,bild,teaser}=await dienst.artikel(k);gemerkt[k]={titel,kopf,quelle,link,bild,teaser,am:Date.now()}}
try{localStorage.setItem('mb-gemerkt',JSON.stringify(gemerkt))}catch{}document.querySelectorAll('.merk').forEach(faerbe);zaehle();if(reiter!=='gemerkt')zeigeGemerkt();if(!fenster.open&&!$('brief').open)melde(gemerkt[k]?'Gemerkt. Du findest es im letzten Reiter.':'Nicht mehr gemerkt.')};
document.querySelectorAll('.r li:has(a[data-a])>div>small').forEach(x=>x.append(lesezeichen(x.closest('li').querySelector('a[data-a]').dataset.a)));
document.querySelectorAll('.folie').forEach(x=>{let z=x.querySelector('.klein');if(!z){z=document.createElement('p');z.className='klein';z.append(document.createElement('span'));x.querySelector('.feld').append(z)}z.append(lesezeichen(x.querySelector('a[data-a]').dataset.a))});
// Entferntes bleibt stehen, bis man den Reiter verlässt, so lässt sich ein Fehltipp zurücknehmen
document.addEventListener('click',e=>{const b=e.target.closest('.merk');if(b){e.preventDefault();merke(b.dataset.m).catch(()=>{})}});addEventListener('reiter',zeigeGemerkt);zaehle();zeigeGemerkt();

// Stimme wählen: Antippen spielt eine kurze Probe
let probe=null,nachWahl=()=>{};
if(dienst.stimmen){const zeigeStimmen=()=>$('sliste').replaceChildren(...Object.entries(dienst.stimmen).map(([k,v])=>{const b=document.createElement('button'),t=document.createElement('b'),d=document.createElement('small'),p=document.createElement('em');
b.type='button';b.setAttribute('role','radio');b.setAttribute('aria-checked',k===wahl);t.textContent=v.name;d.textContent=v.art;p.textContent=v.preis;b.append(document.createElement('i'),t,d,p);b.onclick=()=>{waehle(k)};return b}));
const PROBE='Guten Morgen, schön, dass du da bist. Lass uns mal schauen, was heute wirklich wichtig ist. Und wenn dich etwas interessiert, dann frag einfach nach.';
const verstumme=()=>{probe?.stopp();probe=null;still()};
const waehle=k=>{verstumme();wahl=k;tonweg='';try{localStorage.setItem('mb-stimme',k)}catch{}zeigeStimmen();const h=$('shinweis');h.textContent='';if(!dienst.stimmen[k].modell){const m=sprecherHandy(still);m.dazu(PROBE);m.ende();return}
if(!localStorage.getItem('mb-openrouter')){h.textContent='Dafür muss dein OpenRouter-Konto verbunden sein. Das geht beim ersten Nachfragen zu einer Meldung. Bis dahin spricht dein Handy.';return}
h.textContent='Die Probe wird geladen …';const q=lade(PROBE,k,'stimme-proben');probe=spieleAb(q,0,()=>{h.textContent=q.fehler?'Diese Stimme geht gerade nicht. '+q.fehler.message:''});q.hoerer.add(()=>{if(q.laenge)h.textContent=''})};
const stimmenAuf=()=>{zeigeStimmen();$('shinweis').textContent='';$('stimmen').showModal()};$('ls').onclick=()=>{ende();stimmenAuf()};$('bs2').onclick=()=>{nachWahl(true);stimmenAuf()};
$('szu').onclick=()=>$('stimmen').close();$('stimmen').onclick=e=>{if(e.target===$('stimmen'))$('stimmen').close()};$('stimmen').onclose=()=>{verstumme();nachWahl(false)}}else $('bs2').hidden=true;

// Briefing: Fotos im Vollbild, Claude erzählt, der Text läuft mit
if(dienst.briefing&&window.speechSynthesis){
const brief=$('brief'),dauer=t=>900+t.length*64,ausgabe=document.querySelector('header p').textContent;let spieler=null,vorher='',K=[],k=0,s=0,modus='aus',fertig=false,runde=0,uhr=0,wartet=false,grund=null,liste=[];
$('start').hidden=false;const merkB=lesezeichen('');$('bu').append(merkB);
const saetze=(t,ganz)=>{const l=[];for(let m;m=t.match(SATZ);t=t.slice(m[0].length))if(m[0].trim())l.push(m[0].trim());if(ganz&&t.trim())l.push(t.trim());return l};
// Was Claude zur Auswahl bekommt: die ersten Meldungen jedes Reiters, dazu Börse und Strompreis
const sammle=async()=>{const l=[],nimm=async(wo,name,n)=>{for(const a of document.querySelectorAll(wo)){if(!n)break;const id=a.dataset.a;if(l.some(x=>x.id===id))continue;const m=await dienst.artikel(id).catch(()=>null);if(!m)continue;n--;
const mehr=(await Promise.all((m.andere||[]).map(i=>dienst.artikel(i).catch(()=>null)))).filter(Boolean);l.push({id,m,name,mehr,quellen:[...new Set([m,...mehr].map(x=>x.quelle))].slice(0,4).join(', ')})}};
await nimm('.folie h2 a','Topthema',7);await nimm('#welt li div>a','Welt',5);await nimm('#technik li:nth-child(-n+2) div>a','Technik',10);await nimm('#wirtschaft li div>a','Wirtschaft',4);await nimm('#thueringen li div>a','Thüringen',2);await nimm('#wissenschaft li div>a','Wissenschaft',4);
document.querySelectorAll('#wirtschaft figure,#dpa figure').forEach(f=>l.push({figur:f,name:'Zahlen',quellen:f.querySelector('figcaption').textContent,text:[...f.querySelectorAll('h3,p')].map(x=>x.textContent).join('. ')}));return l};
const lies=(text,ganz)=>{const t=text.split(/^[*\s]*#+\s*(?=\d)/m).slice(1);return t.flatMap((x,i)=>{const m=x.match(/^(\d+)[.:)]?\s+(.+)\n([\s\S]*)/),zu=ganz||i<t.length-1,q=m&&liste[m[1]-1];return q?[{...q,titel:m[2].replace(/[*]/g,'').trim(),saetze:saetze(m[3],zu),zu}]:[]})};
const auftakt=()=>{const h=new Date().getHours(),[tag,datum]=ausgabe.split(',');return{titel:`${tag}: Dein Überblick`,quellen:datum.trim(),zu:true,mosaik:liste.filter(x=>x.m?.bild).slice(0,6),saetze:[h<11?'Guten Morgen!':h<18?'Hallo!':'Guten Abend!',`Das sind die Nachrichten für ${tag}, den ${datum.trim().replace(/ \d{4}$/,'')}.`]}};
// Ohne Claude: Überschrift und Anriss der wichtigsten Meldungen
const ersatz=()=>[...liste.filter(x=>x.name==='Topthema').slice(0,5),...['Technik','Wirtschaft'].map(n=>liste.find(x=>x.name===n)),liste.findLast(x=>x.figur)].filter(Boolean).map(x=>{if(x.figur)return{...x,titel:x.text.split('. ')[0],saetze:x.text.split('. ').map(t=>t+'.'),zu:true};
const punkt=t=>/[.!?…"“»«]$/.test(t)?t:t+'.',a=saetze(x.m.teaser,true);if(/…$/.test(a.at(-1)||''))a.pop();return{...x,titel:(x.m.kopf?x.m.kopf+': ':'')+x.m.titel,saetze:[punkt(x.m.titel),...a.slice(0,3)],zu:true}});
const knopf=()=>{$('bp').dataset.s=modus;$('bp').setAttribute('aria-label',modus==='spricht'?'Anhalten':modus==='schluss'?'Noch einmal von vorn':'Abspielen');brief.classList.toggle('haelt',modus!=='spricht');brief.classList.toggle('wartet',wartet&&modus==='spricht');brief.classList.toggle('schluss',modus==='schluss')};
// Fortschritt: ein Strich je Thema, der sich mit den Sätzen füllt
const fuelle=ms=>{const l=$('bl'),n=fertig?K.length:Math.max(K.length,8);while(l.children.length<n)l.append(document.createElement('i'));while(l.children.length>n)l.lastChild.remove();
[...l.children].forEach((x,i)=>{const b=x.firstChild||x.appendChild(document.createElement('b')),q=K[i];b.style.transition=i===k&&ms?`transform ${ms}ms linear`:'none';
b.style.transform=`scaleX(${i<k||modus==='schluss'?1:i>k?0:Math.min(1,(s+(ms?1:0))/(q.zu?q.saetze.length:Math.max(q.saetze.length+1,4)))})`})};
const halt=()=>{runde++;clearTimeout(uhr);clearInterval(uhr);wartet=false;if(spieler){K[k].ab=Math.max(0,spieler.wo()-RATE*.25);spieler.stopp();spieler=null}if(speechSynthesis.speaking||speechSynthesis.pending)speechSynthesis.cancel();const b=$('bl').children[k]?.firstChild;if(b){b.style.transform=getComputedStyle(b).transform;b.style.transition='none'}};
const markiere=()=>{const l=$('bs').children;[...l].forEach((x,i)=>x.className=i===s?'jetzt':i<s?'war':'');l[s]?.scrollIntoView({block:'nearest',behavior:sanft})};
const ergaenze=()=>{const z=$('bs');for(let i=z.children.length;i<K[k].saetze.length;i++){const x=document.createElement('span');x.textContent=K[k].saetze[i]+' ';x.onclick=()=>{halt();s=i;K[k].sprung=i;markiere();if(modus==='spricht')uhr=setTimeout(rede,120)};z.append(x)}};
const zeige=()=>{const q=K[k],[a,...b]=q.titel.split(': ');$('bh').replaceChildren(...(b.length?fett(a,b.join(': ')):fett('',a)));$('bq').textContent=q.quellen;$('bs').replaceChildren();$('bt').scrollTop=0;ergaenze();markiere();
let v;if(q.mosaik){v=document.createElement('div');v.className='mosaik';q.mosaik.forEach((x,i)=>{const f=foto(x.m.bild,x.m.quelle);f.style.setProperty('--i',i);v.append(f)})}else if(q.figur){v=q.figur.cloneNode(true);v.classList.remove('da')}else v=foto(q.m.bild,q.m.quelle);
const alt=[...$('bb').children];$('bb').append(v);setTimeout(()=>alt.forEach(x=>x.remove()),500);if(q.figur)requestAnimationFrame(()=>requestAnimationFrame(()=>v.classList.add('da')));
merkB.hidden=!q.id;if(q.id){merkB.dataset.m=q.id;faerbe(merkB)}fuelle(0)};
const schluss=()=>{halt();modus='schluss';licht(false);merkB.hidden=true;$('bh').replaceChildren(...fett('Das war dein Überblick','Worüber möchtest du mehr wissen?'));const ul=document.createElement('ul');ul.className='spalte alle';
for(const q of K)if(q.id){const li=document.createElement('li'),a=document.createElement('a'),d=document.createElement('div'),t=document.createElement('a'),[x,...y]=q.titel.split(': ');a.href=t.href=q.m.link;a.dataset.a=t.dataset.a=q.id;a.tabIndex=-1;a.append(foto(q.m.bild,q.m.quelle));t.append(...(y.length?fett(x,y.join(': ')):fett('',x)));
const w=document.createElement('small');w.append(q.m.quelle,lesezeichen(q.id));d.append(t,w);li.className='mb';li.append(a,d);ul.append(li)}
$('bs').replaceChildren(ul);if(grund){const p=document.createElement('p');p.textContent=grund.knopf?grund.message:'Claude war nicht erreichbar, deshalb nur die Schlagzeilen. '+grund.message;$('bs').prepend(p);if(grund.knopf){const b=document.createElement('button');b.type='button';b.className='voll';b.textContent=grund.knopf;b.onclick=grund.tun;p.after(b)}}
$('bt').scrollTop=0;fuelle(0);knopf()};
const LAGER='stimme-'+ausgabe;window.caches?.keys().then(l=>l.forEach(n=>{if(n.startsWith('stimme-')&&n!==LAGER&&n!=='stimme-proben')caches.delete(n)})).catch(()=>{});
const tonVon=q=>{if(q.ton?.wer!==wahl||q.ton.fehler){q.ton=lade(q.saetze.join(' '),wahl,LAGER);q.ab=0}return q.ton};
const grenzen=q=>{const t=q.ton,z=q.saetze.map(x=>x.length+6),summe=z.reduce((a,b)=>a+b),ganz=t.fertig?t.laenge:Math.max(t.laenge,summe*RATE/15);let a=0;
return z.map(n=>{const soll=a/summe*ganz;a+=n;if(!soll)return 0;const nah=t.pausen.filter(p=>Math.abs(p[1]-soll)<RATE*1.4).sort((x,y)=>(y[1]-y[0]-Math.abs(y[1]-soll)*.18)-(x[1]-x[0]-Math.abs(x[1]-soll)*.18))[0];return nah?nah[1]:soll})};
const redeTon=()=>{const q=K[k];if(!q.zu){wartet=true;return knopf()}const n=++runde,t=tonVon(q);let alt=-1;if(q.sprung!=null&&t.laenge)q.ab=grenzen(q)[q.sprung];else if(q.sprung!=null)q.ab=0;q.sprung=null;
spieler=spieleAb(t,q.ab||0,()=>{if(n!==runde)return;clearInterval(uhr);spieler=null;if(t.fehler&&!t.laenge){tonFehler(t.fehler);$('bq').textContent='Natürliche Stimme gerade nicht erreichbar. '+t.fehler.message;return rede()}q.ab=0;s=q.saetze.length;rede()});
uhr=setInterval(()=>{if(n!==runde||!spieler?.laeuft())return;if(K[k+1]?.zu)tonVon(K[k+1]);const g=grenzen(q),p=spieler.wo(),i=Math.max(0,g.findLastIndex(x=>x<=p+RATE*.08));if(i!==alt){alt=s=i;markiere();fuelle(Math.max(300,((g[i+1]??(t.fertig?t.laenge:p+RATE*4))-p)/RATE*1000))}},90)};
nachWahl=auf=>{if(!brief.open)return;if(auf){vorher=modus;pausiere()}else if(vorher==='spricht'&&modus==='pause')spiele()};
const rede=()=>{const q=K[k];if(s<q.saetze.length&&natuerlich())return redeTon();if(s>=q.saetze.length){if(q.zu&&k+1<K.length){k++;s=0;zeige();uhr=setTimeout(rede,500)}else if(q.zu&&fertig)schluss();else{wartet=true;knopf()}return}
const n=++runde,t=q.saetze[s],ms=dauer(t);markiere();fuelle(ms);const fort=()=>{if(n!==runde)return;clearTimeout(uhr);s++;rede()};uhr=setTimeout(fort,ms*2.2+3000); // falls das Handy kein Satzende meldet
const u=window.satz=new SpeechSynthesisUtterance(t),v=besteStimme();u.lang='de-DE';if(v)u.voice=v;u.onend=fort;u.onerror=()=>{if(n===runde){clearTimeout(uhr);uhr=setTimeout(fort,ms)}};speechSynthesis.speak(u)};
const nimm=neu=>{K=[K[0],...neu];if(modus==='schluss'||modus==='aus')return;ergaenze();if(wartet){wartet=false;knopf();if(modus==='spricht')rede()}};
const erzeuge=async()=>{let text='';grund=null;fertig=false;const alt=JSON.parse(localStorage.getItem('mb-briefing')||'null');
if(alt?.stand===ausgabe){const l=lies(alt.text,true);if(l.length>2){fertig=true;return nimm(l)}}
try{for await(const t of dienst.briefing(liste)){text+=t;nimm(lies(text,false))}const l=lies(text,true);if(l.length<3)throw Error('Die Antwort war unvollständig.');fertig=true;nimm(l);localStorage.setItem('mb-briefing',JSON.stringify({stand:ausgabe,text}))}
catch(x){grund=x;const l=lies(text,true);fertig=true;nimm(l.length<3?ersatz():l)}};
const spiele=()=>{modus='spricht';licht(true);knopf();clearTimeout(uhr);uhr=setTimeout(rede,120)},pausiere=()=>{if(modus!=='spricht')return;halt();modus='pause';licht(false);knopf()};
const springe=d=>{if(modus==='schluss'){if(d>0)return;modus='spricht';licht(true);halt();k=K.length-1;s=0;K[k].ab=0;zeige();knopf();uhr=setTimeout(rede,120);return}
halt();if(d<0){if(!s&&k)k--;s=0}else if(k+1<K.length){k++;s=0}else if(fertig)return schluss();else{s=K[k].saetze.length;wartet=true;return knopf()}K[k].ab=0;zeige();knopf();if(modus==='spricht')uhr=setTimeout(rede,250)};
$('start').onclick=async()=>{ende();if(natuerlich())ton();tip.style.opacity=0;if(!liste.length)liste=await sammle();if(!K.length||grund){K=[auftakt()];k=s=0;brief.showModal();modus='spricht';zeige();erzeuge()}else{brief.showModal();if(k+1>=K.length&&fertig)k=0;s=0;K[k].ab=0;zeige()}spiele()};
$('bp').onclick=()=>{if(modus==='spricht')return pausiere();if(modus==='schluss'){k=s=0;K[0].ab=0;modus='spricht';zeige()}spiele()};$('bz').onclick=()=>springe(-1);$('bw').onclick=()=>springe(1);
$('bb').onclick=e=>springe(e.clientX-$('bb').getBoundingClientRect().left<$('bb').clientWidth*.35?-1:1);
// Nachfragen: Claude weiß, was es gerade erzählt hat
$('bf').onclick=async()=>{const q=K[k],amEnde=modus==='schluss';pausiere();if(q?.id&&!amEnde){const m=await dienst.artikel(q.id),t=q.saetze.join(' ');oeffne(q.id,m);verlauf=[{rolle:'claude',text:t}];blase(t)}else zumTag();if(Erkennung)beginne();else $('frage').focus()};
$('bzu').onclick=()=>brief.close();brief.onclose=()=>{halt();modus='aus';licht(false);$('start').querySelector('span').textContent=K.length&&!(fertig&&k+1>=K.length)?'Weiterhören':'Anhören'};
}
$('zu').onclick=()=>fenster.close();fenster.onclick=e=>{if(e.target===fenster)fenster.close()};fenster.onclose=()=>{abbrechen();ende()};
}
'''


def seite(meldungen, fehler, quellen, kurse, strom, jetzt):
    themen = [t for t in gruppiere([m for m in meldungen if m['vergleich']]) if len({m['quelle'] for m in t}) > 1]
    # zwei Themen aus demselben kleinen Land sind meist dasselbe Ereignis, das größere steht vorn
    themen = [t for i, t in enumerate(themen) if not any(set(laender(t[0], KLEIN)) & set(laender(u[0], KLEIN)) for u in themen[:i])]
    oben = {id(m) for t in themen[:10] for m in t}
    rest = [m for m in meldungen if id(m) not in oben]
    vorhanden = {m['quelle'] for m in meldungen}
    spalten = [('dpa', 'dpa')] * ('dpa' in vorhanden) + [
        (q['name'], q['kurz']) for q in quellen if q.get('vergleich') and q['name'] in vorhanden]
    neueste = lambda ms, n: sorted(ms, key=lambda m: m['zeit'], reverse=True)[:n]
    bereich = lambda b: [m for m in rest if m['bereich'] == b]
    kurse = ''.join(diagramm_linie(r) for r in kurse if len(r['werte']) > 1)
    # Die NZZ bekommt feste Plätze in Welt und Wirtschaft: Politik und Hintergründe zuerst, Kultur danach, Lokales aus Zürich zuletzt
    nzz = sorted([m for m in rest if m['quelle'] == 'NZZ' and m['bereich'] != 'wissenschaft'], key=lambda m: (
        2 * bool(re.search(r'nzz\.ch/(zuerich|sport|panorama|infoscreens)/', m['link'])) + ('/feuilleton/' in m['link']), not m['bild'], -m['zeit'].timestamp()))
    nzz_wirt = [m for m in nzz if m['wirtschaft'] or m['boerse']][:1]
    nzz_welt = [m for m in nzz if m not in nzz_wirt][:4]
    # deutsche Redaktionen, internationale Presse und NZZ im Wechsel
    deutsch = mische([m for m in rest if m['welt'] and m['bild'] and m['bereich'] == 'nachrichten' and m['quelle'] not in ('dpa', 'NZZ')], 9)
    welt = [m for reihe in zip_longest(deutsch, mische([m for m in bereich('welt') if m['bild']], 16), nzz_welt) for m in reihe if m]
    welt = ohne_wiederholung(welt, themen[:10], 15)
    vergeben = {id(m) for m in welt + nzz_wirt}
    technik = {}
    for m in bereich('technik'):
        technik.setdefault(rubrik(m), []).append(m)
    fach = lambda name, n: mische([m for m in technik.get(name, []) if m['bild']], n)
    def news(name, n):
        alle = [m for m in technik.get(name, []) if m['bild']]
        vorn = mische([m for m in alle if m['quelle'] in NACHRICHTEN], n - 2)
        return vorn + mische([m for m in alle if m['quelle'] not in NACHRICHTEN], n - len(vorn))
    linux = mische([m for m in technik.get('Linux', []) if m['bild']], 3)
    linux += mische([m for m in technik.get('Linux', []) if not m['bild']], 6 - len(linux))
    lokal = [m for m in rest if m['lokal'] and '+++' not in m['titel']]
    lokal = mische([m for m in lokal if m['bild']], 4) + mische([m for m in lokal if not m['bild']], 2)
    wirt = [m for m in rest if id(m) not in vergeben and (m['wirtschaft'] or m['boerse']) and m['bereich'] == 'nachrichten' and m['quelle'] != 'dpa'
            and not re.search(r'\b(Serien?|Kinos?|Filme?|Streaming)\b', m['titel'])]
    wirtschaft = neueste([m for m in wirt if m['quelle'] == 'Handelsblatt'], 3) + nzz_wirt + mische(
        [m for m in wirt if m['quelle'] != 'Handelsblatt'], 2) + mische(bereich('wirtschaft'), 2)
    # Politik und Wirtschaft vor Ratgeberstücken
    dpa = sorted([m for m in rest if m['quelle'] == 'dpa'], key=lambda m: (
        not any(f'.com/{r}/' in m['link'] for r in ('politik', 'unternehmen', 'finanzen')), -m['zeit'].timestamp()))[:5]
    stumm = sorted({n for n, _ in fehler})
    return f'''<!DOCTYPE html><html lang="de" class="reiter"><head><meta charset="utf-8"><title>Morgenblick</title>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover,interactive-widget=resizes-content">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';img-src 'self' https:;style-src 'unsafe-inline' https://fonts.googleapis.com;font-src https://fonts.gstatic.com;script-src 'unsafe-inline';connect-src 'self';manifest-src 'self';worker-src 'self'">
{SCHRIFT}<style>{STIL}</style></head><body>
<header><div><h1>Morgenblick</h1><p><span>{datum(jetzt)},</span> <span>Stand {jetzt:%H:%M} Uhr</span></p></div><button id="start" type="button" hidden>{PLAY}<span>Anhören</span></button></header>
<nav aria-label="Bereiche">{''.join(f'<a href="#{i}">{n}</a>' for i, n in BEREICHE)}</nav>
{buehne(themen[:7]) if themen else ''}
{vergleich(themen[:10], spalten) if themen else ''}
<section id="welt" class="r" data-r="welt"><h2 class="nur">Weltnachrichten</h2>{liste(welt[:7], jetzt, 7, 'fuehrt')}{liste(welt[7:], jetzt, 8, 'raster') if welt[7:] else ''}</section>
<section id="technik" class="r" data-r="technik"><h2 class="nur">Technik</h2>
<h3 class="t">Künstliche Intelligenz</h3>{liste(news('KI', 7), jetzt, 7, 'fuehrt')}
<h3 class="t">Android</h3>{liste(fach('Android', 8), jetzt, 8, 'raster')}
<h3 class="t">Linux</h3>{liste(linux, jetzt, 6, 'paare')}
<h3 class="t">Windows</h3>{liste(fach('Windows', 4), jetzt, 4, 'raster')}
<h3 class="t">IT und Sicherheit</h3>{liste(news('IT und Sicherheit', 8), jetzt, 8, 'raster')}</section>
<section id="wirtschaft" class="zwei r" data-r="wirtschaft"><div><h2>Wirtschaft</h2>{liste(wirtschaft, jetzt, 8, 'spalte')}</div>
<div><h2>Börse</h2><div style="margin-top:18px">{kurse or '<p>Heute keine Kursdaten erreichbar.</p>'}</div></div></section>
<section id="dpa" class="zwei r" data-r="dpa"><div><h2>Neu von der dpa</h2>{liste(dpa, jetzt, 5, 'spalte')}</div>
<div><h2>Zahlen des Tages</h2><div style="margin-top:18px">{diagramm_strom(strom) if strom else ''}</div>
<h3 class="t">Vom Statistischen Bundesamt</h3>{liste(neueste(bereich('zahlen'), 3), jetzt)}</div></section>
<section id="thueringen" class="r" data-r="thueringen"><h2 class="nur">Thüringen</h2>{liste(lokal[:4], jetzt, 4, 'fuehrt um')}</section>
<section id="wissenschaft" class="r" data-r="wissenschaft"><h2 class="nur">Wissenschaft</h2>{wissenschaft(bereich('wissenschaft'), jetzt) if bereich('wissenschaft') else ''}</section>
<div id="weiter" hidden><button type="button">Weiter mit <b></b></button></div>
<footer>{len(meldungen)} Meldungen aus {len(vorhanden)} Quellen. {'Heute nicht erreichbar: ' + e(', '.join(stumm)) + '. ' if stumm else ''}dpa-Meldungen stammen aus dem Handelsblatt-Feed. Texte und Bilder gehören den jeweiligen Redaktionen.</footer>
<div id="tip" role="status"></div>{LESEFENSTER}<script>{SKRIPT}</script></body></html>'''


def versuch(fn, *args):
    try:
        return fn(*args)
    except Exception as grund:
        print(f'{fn.__name__}: {grund}', file=sys.stderr)
        return []


def tag(themen, erlaubt):
    """Die wichtigsten Themen des Tages als Grundlage für Fragen ohne bestimmten Artikel."""
    return {'titel': 'Die Nachrichten von heute', 'kopf': '', 'teaser': '', 'link': '', 'quelle': 'Morgenblick', 'via': '', 'bild': '',
            'plus': False, 'andere': [k for k in (kennung(t[0]) for t in themen) if k in erlaubt][:30]}


def main():
    config = tomllib.loads((ORDNER / 'quellen.toml').read_text(encoding='utf-8'))
    utc = datetime.now(timezone.utc)
    meldungen, fehler = sammle(config['quelle'], config['stunden'], utc)
    for name, grund in fehler:
        print(f'{name}: {grund}', file=sys.stderr)
    if not meldungen:
        sys.exit('Keine Quelle erreichbar. Die letzte Ausgabe bleibt stehen.')
    jetzt = utc.astimezone(BERLIN)
    kurse, strom = [k for k in (versuch(sp500), versuch(eurokurs)) if k], versuch(strompreis, utc)
    html = seite(meldungen, fehler, config['quelle'], kurse, strom, jetzt)
    if '--claude' in sys.argv:
        import claude_seite
        claude_seite.baue(meldungen, fehler, config['quelle'], kurse, strom, jetzt)
    # Nachschlagewerk für das Lesefenster (dienst.py)
    artikel = {kennung(m): {f: m[f] for f in ('titel', 'kopf', 'teaser', 'link', 'quelle', 'via', 'bild', 'plus')} | {'andere': []}
               for m in meldungen}
    themen = gruppiere([m for m in meldungen if m['vergleich']])
    for thema in themen:
        for m in thema:
            artikel[kennung(m)]['andere'] = [kennung(x) for x in thema if x is not m][:6]
    artikel['heute'] = tag(themen, artikel)
    (ORDNER / 'heute.json').write_text(json.dumps(artikel, ensure_ascii=False), encoding='utf-8')
    ziel = ORDNER / 'heute.html'
    (ORDNER / 'archiv').mkdir(exist_ok=True)
    (ORDNER / 'archiv' / f'{jetzt:%Y-%m-%d}.html').write_text(html, encoding='utf-8')
    neu = ziel.with_suffix('.neu')
    neu.write_text(html, encoding='utf-8')
    neu.replace(ziel)
    print(f'{len(meldungen)} Meldungen, gespeichert in {ziel}')
    if '--oeffnen' in sys.argv:
        webbrowser.open(ziel.as_uri())


if __name__ == '__main__':
    sys.modules['morgenblick'] = sys.modules['__main__']
    main()
