#!/usr/bin/env python3
"""RXDE: create missing cards and sync managed SEO fields from db.csv.

Usage from D:\\RX:  py -3 sync_seo_products.py            (report only)
                   py -3 sync_seo_products.py --apply    (create missing)
Requires only Python standard library. Does not change prices, existing product cards,
or the existing catalog interface. Reads the local current db.csv only.
"""
from __future__ import annotations
import argparse
import csv
import html
import json
from pathlib import Path
import re
import subprocess
import sys

SITE = 'https://rxde.online'
# Supported URL identities: German 8-digit PZN, A/B/I + 7 digits, valid EAN-13.
ID_PATTERN = re.compile(r'(?:[0-9]{8}|[ABI][0-9]{7}|[0-9]{13})\Z')

def valid_product_id(raw: str) -> bool:
    raw = (raw or '').strip().upper()
    if not ID_PATTERN.fullmatch(raw):
        return False
    if len(raw) != 13:
        return True
    digits = [int(ch) for ch in raw]
    check = (10 - (sum(digits[:12:2]) + 3 * sum(digits[1:12:2])) % 10) % 10
    return digits[-1] == check

def identity_label(raw: str) -> str:
    return 'EAN' if len(raw) == 13 and raw.isdigit() else ('Код' if raw[:1] in 'ABI' else 'PZN')


def replace_once(text: str, pattern: str, replacement: str, purpose: str, flags=re.I | re.S) -> str:
    text, count = re.subn(pattern, lambda m: re.sub(r"\\g<(\d+)>", lambda g: m.group(int(g.group(1))), replacement) if "\\g<" in replacement else replacement, text, count=1, flags=flags)
    if count != 1:
        raise ValueError(f'Template incompatible: {purpose} (matches {count})')
    return text


def esc(value: str) -> str:
    return html.escape(str(value or '').strip(), quote=True)


import unicodedata
from collections import defaultdict

CATEGORY_RULES = [('Товары для животных', 'ветеринар|животн|hund|katze|pet\\b|tierarzt'), ('Уход за полостью рта', 'стоматолог|полост[ьи] рта|зуб|дес[её]н|mundsp[üu]l|zahnpast|dent'), ('Глаза', 'глаз|офтальм|eye|augen|ophtalm'), ('Аллергия', 'аллерг|антигистамин|heuschnupfen'), ('Детские товары', 'детск|младен|ребен|baby|kindern|kinder\\b'), ('Волосы и кожа головы', 'волос|кож[иа] головы|шампун|haare|shampoo'), ('Пищеварение', 'пищевар|желуд|кишеч|запор|колит|гастрит|печен|метеоризм|darm|magen'), ('Боль, мышцы и суставы', 'сустав|артрит|артроз|ревмат|мышц|спин[аы]|обезбол|schmerz|gelenk'), ('Простуда и дыхание', 'простуд|кашел|бронх|астм|дыхани|грипп|husten|erk[aä]lt'), ('Кожа и заживление', 'дермат|кож[иае] |крем|маз[ьи]|ран[аы]|ожог|haut|wund|pflaster'), ('Уход и косметика', 'космет|уход|гигиен|beauty|pflege|parf[üu]m'), ('Витамины и минералы', 'витамин|минерал|магни|цинк|кальци|омега|omega|nahrungserg|vitamin')]
TITLE_RULES = [('Витамины и минералы', 'vitamin|витамин|omega[ -]?3|омега[ -]?3|magnesium|магний'), ('Глаза', 'augentropfen|глазные капли'), ('Уход за полостью рта', 'zahnpasta|зубная паста'), ('Товары для животных', '\\bvet\\b|ветеринар')]
CATEGORY_NAMES = ['Витамины и минералы','Уход и косметика','Пищеварение','Боль, мышцы и суставы','Глаза','Простуда и дыхание','Детские товары','Волосы и кожа головы','Кожа и заживление','Товары для животных','Аллергия','Уход за полостью рта','Другие препараты']
def category_of(r):
    explicit = (r.get('PrimaryCategory') or '').strip()
    if explicit in CATEGORY_NAMES: return explicit
    for value, rules in [(r.get('Category') or '', CATEGORY_RULES), ((r.get('Name_DE') or '')+' '+(r.get('Name_RU') or ''), TITLE_RULES)]:
        value = unicodedata.normalize('NFKC',value).lower().replace('ё','е')
        for name, pattern in rules:
            if re.search(pattern,value,re.I): return name
    return 'Другие препараты'
def category_url(r):
    return SITE+'/p/category-'+str(CATEGORY_NAMES.index(category_of(r))+1)+'.html'
def active_rows(root):
    with (root/'db.csv').open(encoding='utf-8-sig',newline='') as f:
        return {r['PZN'].strip():r for r in csv.DictReader(f) if (r.get('PZN') or '').strip() and (r.get('Name_DE') or '').strip() and not r['Name_DE'].startswith('❌')}
def related_key(r):
    # Exact first brand token + active ingredient; no therapeutic alternatives inferred.
    name=(r.get('Name_DE') or '').strip().split()
    substance=(r.get('Substance_DE') or r.get('Substance_RU') or '').strip().casefold()
    maker=(r.get('Hersteller') or '').strip().casefold()
    return (name[0].casefold().strip('®™,:;'), substance, maker) if name and substance and maker else None

def seo_metadata(r,root,include_schema=True):
    pid=r['PZN'].strip(); name=r['Name_DE'].strip(); url=SITE+'/p/'+pid+'/'
    desc=' · '.join(dict.fromkeys(x.strip() for x in [r.get('Name_RU') or '',r.get('Dosage') or '',r.get('Size') or '',r.get('Hersteller') or '',identity_label(pid)+' '+pid] if x.strip()))
    photo=root/'img'/f'{pid}.jpg'; has_photo=photo.is_file() and photo.stat().st_size>0
    image=SITE+'/img/'+pid+'.jpg'
    props={'og:title':name,'og:description':desc,'og:url':url,'og:type':'website','og:site_name':'RXDE','og:locale':'ru_RU'}
    if has_photo: props.update({'og:image':image,'og:image:alt':name})
    tags='\n'.join(f'  <meta property="{k}" content="{esc(v)}">' for k,v in props.items())
    tags+='\n  <meta name="twitter:card" content="'+('summary_large_image' if has_photo else 'summary')+'">'
    # Neutral breadcrumb structured data, no claims about offer/availability.
    crumb={'@context':'https://schema.org','@type':'BreadcrumbList','itemListElement':[{'@type':'ListItem','position':1,'name':'Каталог RXDE','item':SITE+'/'},{'@type':'ListItem','position':2,'name':category_of(r),'item':category_url(r)},{'@type':'ListItem','position':3,'name':name,'item':url}]}
    if include_schema: tags+='\n  <script type="application/ld+json">'+json.dumps(crumb,ensure_ascii=False).replace('<','\\u003c')+'</script>'
    return tags, has_photo, image, name

def enrich(s,r,root,related):
    tags,has_photo,image,name=seo_metadata(r,root)
    s=re.sub(r'\n?<!-- RXDE SEO EXTRA BEGIN -->.*?<!-- RXDE SEO EXTRA END -->\n?', '\n',s,flags=re.S)
    if not (root/'favicon.ico').is_file():
        s=re.sub(r'\s*<link rel="icon" href="favicon.ico" sizes="any">','',s)
    s=replace_once(s,r'</head>','<!-- RXDE SEO EXTRA BEGIN -->\n'+tags+'\n<!-- RXDE SEO EXTRA END -->\n</head>','SEO extras')
    # Only the generator-owned empty/static media slot is changed.
    im=f'<img id="productImage" src="{esc(image)}" alt="{esc(name)}" decoding="async">' if has_photo else ''
    s=replace_once(s,r'<div class="media-main" id="mediaMain"(?: data-rxde-photo="(?:yes|no)")?>(?:<img\b[^>]*>)?</div>',f'<div class="media-main" id="mediaMain" data-rxde-photo="{"yes" if has_photo else "no"}">{im}</div>','photo')
    s=re.sub(r'\n?<!-- RXDE SEO LINKS BEGIN -->.*?<!-- RXDE SEO LINKS END -->\n?', '\n',s,flags=re.S)
    nav='<nav aria-label="Разделы каталога"><a href="/p/">Алфавитный указатель</a> · <a href="'+esc(category_url(r))+'">'+esc(category_of(r))+'</a></nav>'
    if related:
        nav+='<section><h2>Другие позиции той же линейки</h2><ul>'+''.join(f'<li><a href="/p/{esc(x["PZN"].strip())}/">{esc(x["Name_DE"])}</a></li>' for x in related)+'</ul></section>'
    s=replace_once(s,r'</main>','<!-- RXDE SEO LINKS BEGIN -->\n'+nav+'\n<!-- RXDE SEO LINKS END -->\n</main>','links')
    return s

from html.parser import HTMLParser
from urllib.parse import urljoin

class HeadTags(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags=[]
    def handle_starttag(self, tag, attrs):
        if tag in ('meta','link','script','base','title'):
            self.tags.append((tag,dict(attrs),self.get_starttag_text()))
    handle_startendtag=handle_starttag

def enrich_legacy(contents,r,root,related):
    """Update social metadata and append navigation; never rewrite existing body fields."""
    pid=r['PZN'].strip(); url=SITE+'/p/'+pid+'/'
    m=re.search(r'(<head\b[^>]*>)(.*?)(</head\s*>)',contents,re.I|re.S)
    if not m: raise ValueError('missing head')
    h=m.group(2)
    if h.count('<!-- RXDE LEGACY SEO BEGIN -->')!=h.count('<!-- RXDE LEGACY SEO END -->'):
        raise ValueError('incomplete SEO marker')
    h=re.sub(r'<!-- RXDE LEGACY SEO BEGIN -->.*?<!-- RXDE LEGACY SEO END -->\n?', '',h,flags=re.S)
    parser=HeadTags(); parser.feed(h)
    canonical=[]; bases=[]
    for tag,a,raw in parser.tags:
        if tag=='base' and a.get('href'): bases.append(a['href'])
        if tag=='link' and 'canonical' in (a.get('rel') or '').lower().split(): canonical.append(a.get('href') or '')
        if tag=='meta' and (a.get('name') or '').lower() in ('robots','googlebot') and re.search(r'\b(?:noindex|none)\b',a.get('content') or '',re.I):
            raise ValueError('existing noindex; review manually')
        if tag=='meta' and (a.get('http-equiv') or '').lower()=='refresh': raise ValueError('existing refresh; review manually')
    if len(canonical)>1: raise ValueError('multiple canonical tags')
    base=urljoin(url,bases[0]) if bases else url
    if canonical and urljoin(base,canonical[0]) not in (url,url+'index.html'):
        raise ValueError('different canonical: '+canonical[0])
    if canonical and urljoin(base,canonical[0])==url+'index.html':
        for tag,a,raw in parser.tags:
            if tag=='link' and 'canonical' in (a.get('rel') or '').lower().split(): h=h.replace(raw,'<link rel="canonical" href="'+esc(url)+'">',1)
    tags,has_photo,image,name=seo_metadata(r,root,include_schema=not any(tag=='script' and (a.get('type') or '').lower()=='application/ld+json' for tag,a,raw in parser.tags))
    # Replace existing OG tags, preserving unrelated head tags and structured data.
    for tag,a,raw in parser.tags:
        key=(a.get('property') or a.get('name') or '').lower()
        if tag=='meta' and (key.startswith('og:') or key in ('twitter:card','twitter:title','twitter:description','twitter:image','twitter:image:alt')):
            h=h.replace(raw,'',1)
    if not canonical: tags+='\n  <link rel="canonical" href="'+esc(url)+'">'
    if not any(tag=='meta' and (a.get('name') or '').lower()=='description' for tag,a,raw in parser.tags):
        tags+='\n  <meta name="description" content="'+esc(name+' · '+identity_label(pid)+' '+pid)+'">'
    if not any(tag=='title' for tag,a,raw in parser.tags): tags+='\n  <title>'+esc(name+' · '+identity_label(pid)+' '+pid+' | RXDE')+'</title>'
    h+='<!-- RXDE LEGACY SEO BEGIN -->\n'+tags+'\n<!-- RXDE LEGACY SEO END -->\n'
    result=contents[:m.start(2)]+h+contents[m.end(2):]
    # Preserve original layout, photos, scripts, and clinical content. Add only a navigation block.
    begin='<!-- RXDE LEGACY LINKS BEGIN -->'; end='<!-- RXDE LEGACY LINKS END -->'
    if result.count(begin)!=result.count(end): raise ValueError('incomplete navigation marker')
    result=re.sub(re.escape(begin)+r'.*?'+re.escape(end)+r'\n?', '',result,flags=re.S)
    nav='<nav aria-label="Разделы каталога"><a href="/p/">Алфавитный указатель</a> · <a href="'+esc(category_url(r))+'">'+esc(category_of(r))+'</a></nav>'
    if related: nav+='<section><h2>Другие позиции той же линейки</h2><ul>'+''.join(f'<li><a href="/p/{esc(x["PZN"].strip())}/">{esc(x["Name_DE"])}</a></li>' for x in related)+'</ul></section>'
    # Only insert into an unambiguous main or body boundary.
    pattern=r'</main\s*>' if len(re.findall(r'</main\s*>',result,re.I))==1 else r'</body\s*>'
    if len(re.findall(pattern,result,re.I))!=1: raise ValueError('ambiguous navigation insertion point')
    result=re.sub(pattern,lambda x:begin+'\n'+nav+'\n'+end+'\n'+x.group(),result,count=1,flags=re.I)
    return result

def make_card(template: str, r: dict[str, str], root: Path) -> str:
    pid = r['PZN'].strip()
    name = r['Name_DE'].strip()
    russian = r.get('Name_RU', '').strip()
    category = category_of(r)
    title = f'{name} · {identity_label(pid)} {pid} | RXDE'
    desc = ' '.join(x for x in [name + '.', russian + '.' if russian else '',
                               f'{identity_label(pid)} {pid}.', category + '.',
                               r.get('Size', '').strip() + '.' if r.get('Size', '').strip() else '',
                               'Информация о товаре RXDE.'] if x)
    url = f'{SITE}/p/{pid}/'

    # product.html is the canonical current UI template; its search redirect
    # is only for the generic /product.html?pzn=... route and must not run here.
    s = re.sub(r'<script>\s*/\* Redirect known products to their canonical individual pages\..*?</script>\s*', '', template,
               flags=re.I | re.S)
    if '<html' not in s.lower() or 'id="pagePrice"' not in s or 'id="pageQtySlot"' not in s:
        raise ValueError('The local product.html is not the expected current RXDE template')
    s = replace_once(s, r'<title\b[^>]*>.*?</title>',
        '<title>' + esc(title) + '</title>', 'title')
    # base ensures config.js, rates.js, db-live.js and product-page.css load from root.
    # It also ensures product-generic.js resolves images and navigation correctly.
    seo_head = ('\n  <base href="../../">\n'
        f'  <link rel="canonical" href="{esc(url)}">\n'
        f'  <meta name="description" content="{esc(desc)}">\n'
        '  <meta name="robots" content="index,follow">\n'
        '  <link rel="icon" href="favicon.ico" sizes="any">\n')
    # Base MUST precede stylesheet and script references: otherwise the browser
    # resolves their URLs from /p/PZN/ before seeing <base>.
    s = replace_once(s, r'<head\b[^>]*>', '<head>' + seo_head, 'head opening tag')
    s = replace_once(s, r'<body\b[^>]*>', f'<body data-pzn="{pid}" data-rxde-seo-managed="1">', 'body PZN')
    s = replace_once(s, r'(<span\s+id="headSubtitle"[^>]*>).*?(</span>)',
                     rf'\g<1>{identity_label(pid)} {pid}\g<2>', 'head subtitle')
    s = replace_once(s, r'(<h1\s+id="title"[^>]*>).*?(</h1>)',
                     rf'\g<1>{esc(name)}\g<2>', 'product title')
    s = replace_once(s, r'(<p\s+id="titleRu"[^>]*>).*?(</p>)',
                     rf'\g<1>{esc(russian)}\g<2>', 'Russian title')
    facts = [
        ('Действующее вещество', r.get('Substance_DE') or r.get('Substance_RU')),
        ('Форма', r.get('Form_DE') or r.get('Form_RU')),
        ('Дозировка', r.get('Dosage')),
        ('Упаковка', r.get('Size')),
        ('Производитель', r.get('Hersteller')),
        ('Категория', category),
        (identity_label(pid), pid),
    ]
    facts_html = ''.join(f'<div class="generic-fact"><span>{esc(label)}</span><b>{esc(value)}</b></div>'
                         for label, value in facts if str(value or '').strip())
    s = replace_once(s, r'<div\b(?=[^>]*\bid="facts")[^>]*>\s*</div>',
                     f'<div class="generic-facts" id="facts">{facts_html}</div>', 'static product facts')
    # Existing product-generic.js attaches cart/favorite/share handlers. Keep
    # price placeholders; they are updated from db.csv on every page load.
    crumbs = ('<nav aria-label="Навигация" class="rxde-generated-crumbs" '
              'style="font-size:13px;color:#667982;margin:0 0 12px">'
              '<a href="index.html">Каталог RXDE</a> / '
              f'{esc(category)} / {identity_label(pid)} {pid}</nav>\n')
    s = replace_once(s, r'(<div class="generic-back-row">.*?</div>)',
                     rf'\g<1>\n{crumbs}', 'breadcrumbs')
    # Include only a short truthful note; no invented composition or PDF.
    note = ('<section class="rxde-minimal-content" style="margin:26px 0 40px;line-height:1.6">'
            '<h2>Информация о товаре</h2><p>Характеристики приведены для справки. '
            'Перед применением ознакомьтесь с инструкцией производителя.</p></section>\n')
    s = replace_once(s, r'</main>', note + '</main>', 'main closing tag')
    # The generic PDF link is hidden by default; no claim that a PDF exists.
    # Images are loaded by product-generic.js from img/<PZN>.jpg if present.
    if '<base href="../../">' not in s or f'data-pzn="{pid}"' not in s:
        raise ValueError('Generated HTML failed basic validation')
    return s



def update_generated_page(contents: str, r: dict[str, str]) -> str | None:
    """Sync only generator-owned SEO slots. Return None for manual/legacy pages.

    Reject unexpected markup, rather than overwriting a custom page.
    """
    if 'class="rxde-generated-crumbs"' not in contents or 'class="rxde-minimal-content"' not in contents:
        return None
    pid = (r.get('PZN') or '').strip()
    if f'data-pzn="{pid}"' not in contents:
        raise ValueError(f'{pid}: generated card PZN does not match CSV')
    name = (r.get('Name_DE') or '').strip()
    russian = (r.get('Name_RU') or '').strip()
    category = category_of(r)
    size = (r.get('Size') or '').strip()
    title = f'{name} · {identity_label(pid)} {pid} | RXDE'
    desc = ' '.join(x for x in [name + '.', russian + '.' if russian else '',
        f'{identity_label(pid)} {pid}.', category + '.', size + '.' if size else '',
        'Информация о товаре RXDE.'] if x)
    facts = [
        ('Действующее вещество', r.get('Substance_DE') or r.get('Substance_RU')),
        ('Форма', r.get('Form_DE') or r.get('Form_RU')),
        ('Дозировка', r.get('Dosage')),
        ('Упаковка', r.get('Size')),
        ('Производитель', r.get('Hersteller')),
        ('Категория', category),
        (identity_label(pid), pid),
    ]
    facts_html = ''.join(f'<div class="generic-fact"><span>{esc(label)}</span><b>{esc(value)}</b></div>'
                         for label, value in facts if str(value or '').strip())
    replacements = [
        (r'<title\b[^>]*>.*?</title>', '<title>'+esc(title)+'</title>', 'title'),
        (r'(<h1\s+id="title"[^>]*>).*?(</h1>)',
            lambda m: m.group(1)+esc(name)+m.group(2), 'name'),
        (r'(<p\s+id="titleRu"[^>]*>).*?(</p>)',
            lambda m: m.group(1)+esc(russian)+m.group(2), 'Russian name'),
        (r'(<span\s+id="headSubtitle"[^>]*>).*?(</span>)',
            lambda m: m.group(1)+identity_label(pid)+' '+pid+m.group(2), 'subtitle'),
        (r'<div\s+class="generic-facts"\s+id="facts">.*?</div>(?=\s*(?:<|$))', None, ''),
    ]
    # The facts section contains nested div elements; never use a regex that stops at
    # its first closing div. Match the exact sequence of generated fact rows instead.
    replacements.pop()
    facts_pattern = (r'<div class="generic-facts" id="facts">'
                     r'(?:<div class="generic-fact"><span>.*?</span><b>.*?</b></div>)*</div>')
    replacements.extend([
        (facts_pattern, '<div class="generic-facts" id="facts">'+facts_html+'</div>', 'facts'),
        (r'(<nav aria-label="Навигация" class="rxde-generated-crumbs"[^>]*>\s*<a[^>]*>Каталог RXDE</a> / )(.*?)( / (?:PZN|EAN|Код) '+re.escape(pid)+r'</nav>)',
            lambda m: m.group(1)+esc(category)+m.group(3), 'breadcrumbs'),
        (r'<meta name="description" content="[^"]*">',
            '<meta name="description" content="'+esc(desc)+'">', 'description'),
    ])
    result = contents
    for pattern, value, label in replacements:
        result, n = re.subn(pattern, value if callable(value) else lambda m: value, result, count=1, flags=re.I | re.S)
        if n != 1:
            raise ValueError(f'{pid}: generated {label} field does not match expected markup ({n})')
    return result


def update_mapping(root: Path, ids: list[str]) -> None:
    f = root / 'product-pages.js'
    if not f.is_file():
        raise FileNotFoundError('product-pages.js not found; refusing to publish incomplete cards')
    old = f.read_text(encoding='utf-8-sig')
    m = re.search(r'window\.RXDE_PRODUCT_PAGES\s*=\s*(\{.*?\})\s*;', old, flags=re.S)
    if not m:
        raise ValueError('product-pages.js mapping format not recognized; no safe rewrite')
    current = json.loads(m.group(1))
    if not isinstance(current, dict):
        raise ValueError('Unexpected product-pages mapping')
    for pid in ids: current[pid] = True
    new_obj = json.dumps(dict(sorted(current.items())), ensure_ascii=False, separators=(',', ':'))
    new = old[:m.start(1)] + new_obj + old[m.end(1):]
    if new != old: f.write_text(new, encoding='utf-8')


def main() -> int:
    parser = argparse.ArgumentParser(description='RXDE: create only missing SEO product pages from local db.csv')
    parser.add_argument('--apply', action='store_true', help='Create missing pages, then refresh alphabet and sitemap')
    parser.add_argument('--all-seo', action='store_true', help='Also enrich legacy pages without rewriting their original body')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    root = args.root.resolve()
    db = root / 'db.csv'
    templ = root / 'product.html'
    if not db.is_file() or not templ.is_file():
        print('ERROR: db.csv and product.html must exist in the same RXDE root folder:', root)
        return 2
    with db.open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        if not {'PZN', 'Name_DE', 'Name_RU', 'Price'}.issubset(set(reader.fieldnames or [])):
            print('ERROR: db.csv columns are not compatible with RXDE')
            return 2
        rows = list(reader)
    eligible = [r for r in rows if valid_product_id((r.get('PZN') or '').strip()) and (r.get('Name_DE') or '').strip() and not r['Name_DE'].startswith('❌')]
    families = defaultdict(list)
    for r in eligible:
        if related_key(r): families[related_key(r)].append(r)
    def related_for(r):
        return sorted([x for x in families.get(related_key(r),[]) if x['PZN'].strip()!=r['PZN'].strip()],key=lambda x:x['Name_DE'])[:6]
    existing, new, skipped, duplicates, updates, unknown_manual, fallback = [], [], [], [], [], [], []
    legacy_updates=[]; legacy_unchanged=[]; review=[]
    encountered = set()
    for row in rows:
        raw = (row.get('PZN') or '').strip()
        row['PZN'] = raw
        if (row.get('Name_DE') or '').startswith('❌'): continue
        if not raw: skipped.append(('EMPTY', 'no PZN'));continue
        if raw in encountered: duplicates.append(raw);continue
        encountered.add(raw)
        if not valid_product_id(raw):
            skipped.append((raw, 'unsupported code or invalid EAN-13 checksum'));continue
        if not (row.get('Name_DE') or '').strip():
            skipped.append((raw, 'missing Name_DE'));continue
        target = root / 'p' / raw / 'index.html'
        if target.is_file():
            existing.append(row)
            raw_html = target.read_text(encoding='utf-8-sig')
            proposed = update_generated_page(raw_html, row)
            if proposed is None:
                if args.all_seo or '<!-- RXDE LEGACY SEO BEGIN -->' in raw_html:
                    try:
                        proposed=enrich_legacy(raw_html,row,root,related_for(row))
                        if proposed!=raw_html: legacy_updates.append((target,proposed,raw,raw_html))
                        else: legacy_unchanged.append(raw)
                        proposed=None
                    except ValueError as exc:
                        review.append((raw,str(exc)))
                else: unknown_manual.append(raw)
            else:
                proposed = enrich(proposed,row,root,related_for(row))
            if proposed is not None and proposed != raw_html:
                updates.append((target, proposed, raw, raw_html))
            if not (row.get('Category') or '').strip():
                fallback.append(raw)
        else:
            new.append(row)
            if not (row.get('Category') or '').strip():
                fallback.append(raw)
    print(f'RXDE SEO: {len(rows)} CSV rows; {len(existing)} existing HTML cards; '
          f'{len(new)} missing cards; {len(updates)} generated-card updates; '
          f'{len(unknown_manual)} manually maintained cards; '
          f'{len(skipped)} skipped; {len(duplicates)} duplicates')
    for _, proposed, pid, old in updates[:100]:
        fields = []
        for label, regex in [('name', r'<h1\s+id="title"[^>]*>.*?</h1>'),
            ('category/facts', r'<div class="generic-facts" id="facts">.*?</div>(?=\s*<)')]:
            # Diagnostic only; differences outside these slots can also trigger the update.
            if label == 'name':
                a=re.search(regex,old,re.S|re.I); b=re.search(regex,proposed,re.S|re.I)
                if a and b and a.group()!=b.group(): fields.append(label)
        print('  UPDATE:', pid, 'SEO fields', ', '.join(fields) if fields else '(details/metadata)')
    print(f'LEGACY SEO: {len(legacy_updates)} updates; {len(legacy_unchanged)} unchanged; {len(review)} require manual review')
    for pid,reason in review: print('  REVIEW:',pid,reason)
    if unknown_manual:
        print('  PRESERVED manual/legacy pages:', len(unknown_manual), '(not rewritten)')
    if fallback:
        print('  WARNING: Category empty; resolved by catalog category rules:', ', '.join(fallback[:50]))
    for r in new[:60]:
        pid = r['PZN'].strip()
        print('  NEW:', pid, (r.get('Name_RU') or r['Name_DE'])[:75],
              '[img/PZN.jpg missing]' if not (root/'img'/f'{pid}.jpg').is_file() else '')
    for raw, reason in skipped[:40]: print('  SKIP:', raw, '-', reason)
    if duplicates: print('  DUPLICATE PZN:', ', '.join(duplicates[:25]))
    if duplicates:
        print('ERROR: duplicate identifiers; no files written.')
        return 3
    if not args.apply:
        print('DRY RUN. No files changed. Run with --apply after checking the list.')
        return 0
    if duplicates:
        print('ERROR: duplicate PZN values in db.csv; no files written. Resolve first.')
        return 3
    if skipped:
        print('NOTE: unsupported identifiers are not generated; legacy files and their existing sitemap entries are preserved.')
    if not (root / 'product-pages.js').is_file() or not (root / 'build_catalog_index.py').is_file():
        print('ERROR: missing product-pages.js or build_catalog_index.py; no files written.')
        return 3
    if not (root / 'sitemap.xml').is_file():
        print('ERROR: sitemap.xml missing; no files written.')
        return 3
    template = templ.read_text(encoding='utf-8-sig')
    pages = []
    try:
        for r in new:
            pages.append((r['PZN'].strip(), enrich(make_card(template, r, root),r,root,related_for(r))))
    except Exception as exc:
        print('ERROR: template compatibility check failed:', exc)
        return 4
    for pid, contents in pages:
        folder = root / 'p' / pid
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / 'index.html'
        # Exclusive create: prevents accidental overwrite of existing cards.
        with path.open('x', encoding='utf-8', newline='\n') as f: f.write(contents)
    for path, html_text, pid, old_html in updates+legacy_updates:
        path.write_text(html_text, encoding='utf-8', newline='\n')
    print(f'CREATED: {len(pages)} new HTML cards; UPDATED: {len(updates)} managed SEO pages; legacy SEO updates: {len(legacy_updates)}; review: {len(review)}.')
    try:
        update_mapping(root, [r['PZN'].strip() for r in eligible if (root/'p'/r['PZN'].strip()/'index.html').is_file()])
        # Reconcile navigation on every confirmed run, including recovery after failure.
        subprocess.run([sys.executable, str(root/'build_catalog_index.py')], cwd=root, check=True)
    except Exception as exc:
        print('ERROR: index/update failed:', exc)
        print('New cards have been created; DO NOT COMMIT until the error is fixed and the script re-run.')
        return 5
    print('SUCCESS: cards synchronized; alphabet/categories/sitemap reconciled.')
    print('Review git diff/status in VS Code before Commit / Sync Changes.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
