# RXDE: one-time/static alphabetic product navigation; stdlib only.
# Run from repo root, or pass repository root as first argument.
# Bilingual alphabet: one item can appear in two letter pages, but only one product exists.
from pathlib import Path
from urllib.parse import urlparse
from collections import defaultdict
import re, sys, html, xml.etree.ElementTree as ET
from datetime import date
from sync_seo_products import active_rows, category_of, CATEGORY_NAMES
# Use the same identifier rules as sync_seo_products.py without importing the
# publisher (this script must remain independently executable).
PRODUCT_ID_RE = r'(?:[0-9]{8}|[ABI][0-9]{7}|[0-9]{13})'

def valid_product_id(raw):
    if not re.fullmatch(PRODUCT_ID_RE, raw):
        return False
    if len(raw) != 13:
        return True
    digits = [int(ch) for ch in raw]
    return digits[-1] == (10 - (sum(digits[:12:2]) + 3 * sum(digits[1:12:2])) % 10) % 10

def id_label(raw):
    return 'EAN' if len(raw) == 13 else ('Код' if raw[:1] in 'ABI' else 'PZN')

root = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parent
active = active_rows(root)
sitemap = root/'sitemap.xml'
if not sitemap.is_file(): sys.exit('ОШИБКА: sitemap.xml не найден в '+str(root))
tree=ET.parse(sitemap); sr=tree.getroot(); ns='{http://www.sitemaps.org/schemas/sitemap/0.9}'
urls=[(e.findtext(ns+'loc') or '').strip() for e in sr.findall(ns+'url')]
# New product files must be discoverable even before their URLs are added to sitemap.
# This is a static build step: never invoked by visitors or price changes.
known_products={url for url in urls if (m := re.fullmatch(r'https://rxde\.online/p/('+PRODUCT_ID_RE+r')/',url)) and valid_product_id(m.group(1))}
folder_products={'https://rxde.online/p/'+d.name+'/' for d in (root/'p').iterdir() if d.is_dir() and valid_product_id(d.name) and (d/'index.html').is_file()} if (root/'p').is_dir() else set()
for u in sorted(folder_products-known_products): urls.append(u)
products=[]; missing=[]
for url in urls:
    m=re.fullmatch(r'https://rxde\.online/p/('+PRODUCT_ID_RE+r')/',url)
    if not m or not valid_product_id(m.group(1)): continue
    pzn=m.group(1)
    if pzn not in active: continue
    path=root/'p'/pzn/'index.html'
    if not path.is_file(): missing.append(pzn); continue
    # The CSV is authoritative for navigation labels, including custom HTML cards.
    de=(active[pzn].get('Name_DE') or '').strip()
    ru=(active[pzn].get('Name_RU') or '').strip()
    if not de: missing.append(pzn); continue
    # One unique card per PZN. List it under both the German/Latin and
    # Russian/Cyrillic initial, using the matching name as link text.
    products.append((ru, de, pzn))
if not products: sys.exit('ОШИБКА: нет карточек из sitemap.xml. Ничего не записано.')
if missing and len(missing) > max(5,int((len(products)+len(missing))*.02)):
    sys.exit(f'ОШИБКА: не найдены {len(missing)} страниц из sitemap.xml, например {missing[:6]}; публикация остановлена.')
# Letter pages may contain the same PZN twice across DIFFERENT groups.
# The total product count remains the number of unique individual cards.
unique_by_pzn={pzn:(ru,de,pzn) for ru,de,pzn in products}
products=list(unique_by_pzn.values())
groups=defaultdict(list)
for ru,de,pzn in products:
    letters_for_pzn=set()
    for name,other in ((ru,de),(de,ru)):
        if not name: continue
        match=re.search('[А-ЯЁA-Z0-9]',name.upper())
        letter=match.group() if match else '#'
        if letter in letters_for_pzn: continue
        letters_for_pzn.add(letter)
        groups[letter].append((letter,name,other,pzn))
for items in groups.values():
    items.sort(key=lambda r:(r[1].casefold(),r[3]))
css='''*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",Arial,sans-serif;background:#f4f8fa;color:#243c46}a{color:#216e94}a:hover{text-decoration:underline}.wrap{max-width:1100px;margin:auto;padding:24px 18px 70px}.head{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px}.brand{font-size:22px;font-weight:750;text-decoration:none;color:#244657}.brand b{border:1px solid #c6474c;border-radius:6px;padding:5px;color:#c6474c;margin-right:4px}.card{background:#fff;border:1px solid #d9e7ec;border-radius:15px;padding:20px;margin:15px 0}.nav{display:flex;flex-wrap:wrap;gap:7px}.nav a{display:inline-block;background:#eaf4f9;border:1px solid #cbdfe9;border-radius:8px;padding:5px 11px;text-decoration:none}.nav a:hover{background:#d9edf7}h1{font-size:clamp(23px,4vw,34px);line-height:1.2;margin:25px 0 10px}h2{font-size:21px}ul{list-style:none;padding:0;margin:0}li{padding:10px 0;border-bottom:1px solid #eef1f3}li:last-child{border:0}.meta{font-size:13px;color:#637b86;margin-left:7px}.muted{color:#637b86;font-size:14px}.count{color:#668; font-size:13px}'''
def page(title,body,canonical):
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
      +'<title>'+html.escape(title)+'</title><meta name="description" content="'+html.escape(title+' — названия и ссылки на индивидуальные карточки.',quote=True)+'">'
      +'<meta name="robots" content="index,follow"><link rel="canonical" href="'+html.escape(canonical,quote=True)+'">'
      +'<style>'+css+'</style></head><body><div class="wrap"><header class="head"><a class="brand" href="/"><b>RX</b> DE</a><a href="/">← В каталог RXDE</a></header>'
      +body+'<footer class="muted">Справочный перечень товаров. Актуальные расчёты отображаются в карточках. Информация не заменяет назначение врача.</footer></div></body></html>\n')

def write_if_changed(path,content):
    if not path.exists() or path.read_text('utf-8') != content:
        path.write_text(content,'utf-8')
out=root/'p'; out.mkdir(exist_ok=True)
links=[]; alphabet_entries=0; created=[]
for letter,items in sorted(groups.items(),key=lambda x:x[0]):
    chunks=[items[i:i+250] for i in range(0,len(items),250)]
    for num,chunk in enumerate(chunks,1):
        slug= 'other' if letter=='#' else ('num' if letter.isdigit() else ('ru-'+str(ord(letter)) if 'А'<=letter<='Я' or letter=='Ё' else 'en-'+letter.lower()))
        name=slug+('-'+str(num) if num>1 else '')+'.html'
        body='<h1>Товары на букву '+html.escape(letter)+'</h1><p class="muted">'+str(len(items))+' позиций в группе. Выберите товар для просмотра описания и актуальной цены.</p><nav class="nav" aria-label="Буквы"><a href="/p/">Все буквы</a></nav><div class="card"><ul>'
        for _,display_name,other,pzn in chunk:
            label=html.escape(display_name); sub=(f'<span class="meta">{html.escape(other)}</span>' if other and display_name.casefold()!=other.casefold() else '')
            body+=f'<li><a href="/p/{pzn}/">{label}</a> {sub} <span class="meta">{id_label(pzn)} {pzn}</span></li>'
        body+='</ul></div>'
        if len(chunks)>1:
            body+='<nav class="nav" aria-label="Страницы группы">'
            for j in range(1,len(chunks)+1):
                part=slug+('-'+str(j) if j>1 else '')+'.html'
                body+=f'<a href="{part}">Страница {j}</a>'
            body+='</nav>'
        write_if_changed(out/name,page('RXDE — товары на букву '+letter,body,'https://rxde.online/p/'+name))
        created.append(name)
        alphabet_entries+=len(chunk)
        if num==1: links.append((letter,name,len(items)))
body='<h1>Алфавитный указатель товаров RXDE</h1><p class="muted">'+str(len(products))+' уникальных позиций. Выберите первую букву названия. Информация о цене обновляется в индивидуальных карточках товаров.</p>'
body+='<nav class="card nav" aria-label="Алфавит">'
for letter,name,n in links: body+=f'<a href="{name}">{html.escape(letter)} <span class="count">{n}</span></a>'
body+='</nav><h2>Категории</h2><nav class="card nav">'
category_pages=[]
for i,cat in enumerate(CATEGORY_NAMES,1):
    items=sorted([(ru,de,pzn) for ru,de,pzn in products if category_of(active[pzn])==cat],key=lambda x:x[1].casefold())
    name=f'category-{i}.html'
    if not items: continue
    category_pages.append(name)
    body+=f'<a href="{name}">{html.escape(cat)} <span class="count">{len(items)}</span></a>'
    catbody='<h1>'+html.escape(cat)+'</h1><p><a href="/p/">Алфавитный указатель и категории</a></p><div class="card"><ul>'
    for ru,de,pzn in items:
        catbody+=f'<li><a href="/p/{pzn}/">{html.escape(de)}</a> <span class="meta">{html.escape(ru)} · {id_label(pzn)} {pzn}</span></li>'
    catbody+='</ul></div>'
    write_if_changed(out/name,page(cat+' | RXDE',catbody,'https://rxde.online/p/'+name))
body+='</nav><p>Не нашли препарат? <a href="/">Воспользуйтесь поиском в основном каталоге RXDE</a>.</p>'
write_if_changed(out/'index.html',page('Алфавитный указатель препаратов и товаров из Германии | RXDE',body,'https://rxde.online/p/'))
# Prune only generated alphabet pages that no longer have corresponding product groups.
# Never delete individual product cards or other manual files.
for stale in out.glob('*.html'):
    if stale.name != 'index.html' and re.fullmatch(r'(?:ru-\d+|en-[a-z]|num|other)(?:-\d+)?\.html',stale.name) and stale.name not in created:
        stale.unlink()
# Add the navigation index and letter pages to XML, preserving all existing product URLs.
# Reconcile old generated URLs and existing product page URLs in sitemap.
# Do not touch other entries or metadata.
for node in list(sr.findall(ns+'url')):
    loc=(node.findtext(ns+'loc') or '').strip()
    match_product=re.fullmatch(r'https://rxde\.online/p/('+PRODUCT_ID_RE+r')/',loc)
    match_letters=re.fullmatch(r'https://rxde\.online/p/((?:ru-\d+|en-[a-z]|num|other)(?:-\d+)?\.html)',loc)
    if re.fullmatch(r"https://rxde\.online/p/category-\d+\.html",loc) and loc.rsplit("/",1)[-1] not in category_pages:
        sr.remove(node)
        continue
    if (match_product and valid_product_id(match_product.group(1)) and (loc not in folder_products or match_product.group(1) not in active)) or (match_letters and match_letters.group(1) not in created):
        sr.remove(node)
existing={(node.findtext(ns+'loc') or '').strip() for node in sr.findall(ns+'url')}
extra=sorted(u for u in folder_products if u.rstrip('/').split('/')[-1] in active)+['https://rxde.online/p/']+['https://rxde.online/p/'+n for n in created+category_pages]
for u in extra:
    if u not in existing:
        node=ET.SubElement(sr,ns+'url'); ET.SubElement(node,ns+'loc').text=u
ET.register_namespace('', 'http://www.sitemaps.org/schemas/sitemap/0.9')
# XML serialization is deterministic; do not rewrite file if no URLs changed.
import io
buffer=io.BytesIO(); tree.write(buffer,encoding='utf-8',xml_declaration=True)
new_xml=buffer.getvalue()
if sitemap.read_bytes()!=new_xml: sitemap.write_bytes(new_xml)
print(f'ГОТОВО: {len(products)} уникальных товаров, {alphabet_entries} ссылок по двум алфавитам, {len(created)} алфавитных страниц, p/index.html, sitemap.xml обновлён.')
if missing: print('Предупреждение: пропущено карточек:',', '.join(missing[:20]))
