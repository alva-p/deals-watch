#!/usr/bin/env python3
"""deals-watch: vigila precios en tiendas y los muestra en un dashboard local.

  python deals.py        scanner + dashboard (puerto 8090)
  python deals.py test   self-check
"""
import gzip, hashlib, html, json, os, re, sqlite3, statistics, sys, threading, time
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = os.environ.get("DATA", "data")
PORT = int(os.environ.get("PORT", 8090))
MIN_OFF = float(os.environ.get("MIN_OFF", .40))   # "descuento": 40%+
BUG_OFF = float(os.environ.get("BUG_OFF", .60))   # "posible bug": cae 60%+ contra el historial
MIN_DAYS = 3             # días de historial antes de confiar en la mediana
WINDOW_DAYS = 30         # ventana de la mediana
MAX_PER_DEPT = 1000      # VTEX: top de descuentos por departamento
STORE_PAUSE = 3600       # segundos entre scans de una tienda
FEED_PAUSE = 1800        # segundos entre lecturas de un feed
UA = "deals-watch/1.0 (uso personal)"

# nombre, host, moneda, país, categoría fija (o None).
# Afuera por robots.txt: Carrefour, Éxito, Compugarden. Reddit: idem. Mercado Libre: sin conexión, decisión del usuario (el dashboard enlaza a su búsqueda).
VTEX = [
    ("Frávega", "www.fravega.com", "ARS", "AR", None),
    ("Cetrogar", "www.cetrogar.com.ar", "ARS", "AR", None),
    ("Jumbo", "www.jumbo.com.ar", "ARS", "AR", None),
    ("Disco", "www.disco.com.ar", "ARS", "AR", None),
    ("Vea", "www.vea.com.ar", "ARS", "AR", None),
    ("Naldo", "www.naldo.com.ar", "ARS", "AR", None),
    ("Farmacity", "www.farmacity.com", "ARS", "AR", None),
    ("Easy", "www.easy.com.ar", "ARS", "AR", None),
    ("OnCity", "www.oncity.com", "ARS", "AR", None),
    ("Pardo", "www.pardo.com.ar", "ARS", "AR", None),
    ("BGH", "www.bgh.com.ar", "ARS", "AR", None),
    ("Electrolux", "www.tienda.electrolux.com.ar", "ARS", "AR", "Hogar"),
    ("Liliana", "www.liliana.com.ar", "ARS", "AR", "Hogar"),
    ("TeVeCompras", "www.tevecompras.com", "ARS", "AR", None),
    ("Sportline", "www.sportline.com.ar", "ARS", "AR", "Deportes"),
    ("Topper", "www.topper.com.ar", "ARS", "AR", "Indumentaria"),
    ("Mimo", "www.mimo.com.ar", "ARS", "AR", "Indumentaria"),
    ("Levi's", "www.levi.com.ar", "ARS", "AR", "Indumentaria"),
    ("Plaza Vea", "www.plazavea.com.pe", "PEN", "PE", None),
    ("Promart", "www.promart.pe", "PEN", "PE", None),
    ("Elektra", "www.elektra.com.mx", "MXN", "MX", None),
    ("Americanas", "www.americanas.com.br", "BRL", "BR", None),
]
WOO = [
    ("Katech", "www.katech.com.ar", "ARS", "AR", "Electrónica"),
    ("Hardcore", "www.hardcorecomputacion.com.ar", "ARS", "AR", "Electrónica"),
]
SHOPIFY = [
    ("UGREEN", "www.ugreen.com", "USD", "US", "Electrónica"),
    ("Keychron", "www.keychron.com", "USD", "US", "Electrónica"),
    ("Nomad", "www.nomadgoods.com", "USD", "US", "Electrónica"),
    ("Allbirds", "www.allbirds.com", "USD", "US", "Indumentaria"),
    ("Tentree", "www.tentree.com", "USD", "US", "Indumentaria"),
    ("MVMT", "www.mvmt.com", "USD", "US", "Indumentaria"),
    ("Brooklinen", "www.brooklinen.com", "USD", "US", "Hogar"),
    ("ColourPop", "www.colourpop.com", "USD", "US", "Belleza y salud"),
    ("Kylie", "www.kyliecosmetics.com", "USD", "US", "Belleza y salud"),
]
RSS = [
    ("dealnews", "https://www.dealnews.com/?rss=1", None),
]

CATS = [
    ("Juegos y juguetes", r"videojuego|video ?game|gaming|consola|playstation|\bps[45]\b|xbox|nintendo|juguet|\btoys?\b"),
    ("Electrónica", r"electr[oó]nica|tecnolog|inform[aá]tica|comput|notebook|laptop|monitor|\btvs?\b|televis|smart ?tv|"
                    r"audio|bluetooth|auricular|headphone|earbud|parlante|speaker|celular|smartphone|iphone|tablet|c[aá]mara|"
                    r"placa de video|\bgpu\b|\bcpu\b|\bssd\b|teclado|keyboard|mouse|router|impresora|smartwatch|"
                    r"cargador|charger|power ?bank|\bcables?\b|\busb\b"),
    ("Indumentaria", r"indumentaria|\bropa\b|\bmoda\b|remera|camis|pantal[oó]n|\bjeans?\b|campera|buzo|vestido|calzado|"
                     r"zapat|sneaker|\bshoes?\b|shirt|hoodie|apparel|clothing|\bfashion\b|mochila|cartera|\breloj"),
    ("Deportes", r"deporte|fitness|\bbici|casco|running|camping|outdoor|pesca|\bsports?\b"),
    ("Belleza y salud", r"belleza|perfum|fragancia|cosm[eé]tic|maquill|farmacia|\bsalud\b|cuidado personal|shampoo|"
                        r"beauty|makeup|skincare|protector solar|s[eé]rum|capilar"),
    ("Alimentos y súper", r"almac[eé]n|alimento|bebida|l[aá]cteo|congelado|frescos?\b|\bcarnes?\b|verdura|limpieza|"
                          r"desayuno|\bvinos?\b|cerveza|mascota|grocery"),
    ("Hogar", r"hogar|cocina|electrodom|heladera|lavarropas|lavavajillas|climatiz|aire acondicionado|estufa|mueble|"
              r"colch[oó]n|sommier|dormitorio|\bba[nñ]o\b|bazar|\bdeco|jard[ií]n|ferreter|herramienta|construcci|"
              r"pintur|iluminaci|aspiradora|lavadora|calentador|piscina|ducha|bedding|\bsheets?\b|furniture|\bhome\b"),
]
CATS = [(n, re.compile(p, re.I)) for n, p in CATS]


TV_FURNITURE = re.compile(r"\b(rack|modular|mueble|mesa)\b.*\btv\b", re.I)


def categorize(trail, name):
    if TV_FURNITURE.search(name):  # el mueble no es electrónica aunque la tienda lo ponga en "TV"
        return "Hogar"
    for text in (trail or "", name):
        for cat, rx in CATS:
            if rx.search(text):
                return cat
    return "Otros"


def classify(price, listed, ref, days):
    """Devuelve (kind, pct). La lista la pone la tienda; el historial es nuestro y manda."""
    if not price:
        return ("listed", 1.0) if listed else ("", 0)
    pct = 1 - price / listed if listed > price else 0
    ratio = listed / price
    # Lista rota (leche a 340.000 → 3.400): ×10/×100/×1000 exactos o ratios absurdos.
    broken = ratio >= 50 or any(abs(ratio / n - 1) < .01 for n in (10, 100, 1000))
    if days >= MIN_DAYS and ref:
        drop = 1 - price / ref
        if drop >= BUG_OFF:
            return "bug", drop
        if drop >= MIN_OFF:
            return "real", drop
        return ("vidriera", pct) if pct >= MIN_OFF and not broken else ("", 0)
    if broken:
        return "", 0
    if ratio >= 5:
        return "suspect", pct
    return ("listed", pct) if pct >= MIN_OFF else ("", 0)


# --- red ---------------------------------------------------------------------

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "*/*"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                body = r.read()
                return gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise
        except OSError:
            if attempt == 3:
                raise
        time.sleep(30 * (attempt + 1))


def web_url(u):
    return u if isinstance(u, str) and re.match(r"https?://", u) else ""


# --- adaptadores: generan listas (una por página) de productos normalizados --

def vtex_items(page, s):
    name, _, currency, country, cat = s
    out = []
    for p in page:
        offers = [(o["commertialOffer"], o.get("sellerName", ""), it)
                  for it in p.get("items", []) for o in it.get("sellers", [])
                  if o["commertialOffer"].get("Price", 0) > 0 and o["commertialOffer"].get("AvailableQuantity", 0) > 0]
        if not offers:
            continue
        o, seller, it = min(offers, key=lambda x: x[0]["Price"])
        images = it.get("images") or [{}]
        trail = (p.get("categories") or [""])[0]
        out.append(dict(id=f"{name}:{p['productId']}", name=p["productName"], url=web_url(p.get("link")),
                        image=web_url(images[0].get("imageUrl")), category=cat or categorize(trail, p["productName"]),
                        seller=seller, price=o["Price"], listed=o.get("ListPrice") or 0))
    return out


def vtex(s):
    base = f"https://{s[1]}/api/catalog_system/pub"
    for dept in json.loads(fetch(f"{base}/category/tree/1")):
        for start in range(0, MAX_PER_DEPT, 50):
            q = f"_from={start}&_to={start + 49}&O=OrderByBestDiscountDESC&fq=C:/{dept['id']}/"
            page = json.loads(fetch(f"{base}/products/search?{q}"))
            yield vtex_items(page, s)
            if len(page) < 50:
                break
            time.sleep(1)


def shopify(s):
    name, host, _, _, cat = s
    for n in range(1, 41):
        page = json.loads(fetch(f"https://{host}/products.json?limit=250&page={n}"))["products"]
        out = []
        for p in page:
            variants = [v for v in p["variants"] if v.get("available") and float(v["price"]) > 0]
            if variants:
                v = min(variants, key=lambda v: float(v["price"]))
                images = p.get("images") or [{}]
                out.append(dict(id=f"{name}:{p['id']}", name=p["title"], url=f"https://{host}/products/{p['handle']}",
                                image=web_url(images[0].get("src")), category=cat, seller="", price=float(v["price"]),
                                listed=float(v.get("compare_at_price") or 0)))
        yield out
        if len(page) < 250:
            break
        time.sleep(5)


def woo(s):
    name, host, _, _, cat = s
    for n in range(1, 201):
        page = json.loads(fetch(f"https://{host}/wp-json/wc/store/v1/products?per_page=100&page={n}"))
        out = []
        for p in page:
            pr = p["prices"]
            cents = 10 ** pr.get("currency_minor_unit", 2)
            price = int(pr["price"] or 0) / cents
            if p.get("is_in_stock") and price > 0:
                images = p.get("images") or [{}]
                out.append(dict(id=f"{name}:{p['id']}", name=html.unescape(p["name"]), url=web_url(p["permalink"]),
                                image=web_url(images[0].get("src")), category=cat, seller="", price=price,
                                listed=int(pr["regular_price"] or 0) / cents))
        yield out
        if len(page) < 100:
            break
        time.sleep(2)


def cheapshark(_):
    for n in range(5):
        page = json.loads(fetch(f"https://www.cheapshark.com/api/1.0/deals?pageSize=60&sortBy=Savings&pageNumber={n}"))
        yield [dict(id=f"CheapShark:{d['dealID']}", name=d["title"], image=web_url(d.get("thumb")),
                    url="https://www.cheapshark.com/redirect?dealID=" + urllib.parse.quote(d["dealID"], safe=""),
                    category="Juegos y juguetes", seller="", price=float(d["salePrice"]), listed=float(d["normalPrice"]))
               for d in page]
        time.sleep(3)


ATOM = "{http://www.w3.org/2005/Atom}"


def rss(s):
    name, url, cat = s
    root = ET.fromstring(fetch(url))
    out = []
    for e in list(root.iter("item")) + list(root.iter(ATOM + "entry")):
        title = (e.findtext("title") or e.findtext(ATOM + "title") or "").strip()
        link = e.findtext("link") or ""
        atom_link = e.find(ATOM + "link")
        if atom_link is not None:
            link = atom_link.get("href", "")
        body = e.findtext("description") or e.findtext(ATOM + "content") or ""
        off = re.search(r"(\d{1,3})\s*%\s*off", title, re.I)
        price = re.search(r"\$\s?(\d[\d,]*(?:\.\d+)?)", title)
        img = re.search(r"<img[^>]+src=['\"]([^'\"]+)", html.unescape(body))
        if title and web_url(link):
            pct = min(int(off.group(1)), 100) / 100 if off else 0
            out.append(dict(id=f"{name}:{hashlib.sha1(link.encode()).hexdigest()[:16]}", name=html.unescape(title),
                            url=link, image=web_url(img and img.group(1)), category=cat or categorize("", title),
                            seller="", price=float(price.group(1).replace(",", "")) if price else 0, listed=0, pct=pct))
    yield out


# --- base ---------------------------------------------------------------------

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY, source TEXT, country TEXT, currency TEXT, name TEXT, url TEXT,
  image TEXT, category TEXT, seller TEXT, price REAL, listed REAL, ref REAL, days INT, kind TEXT, pct REAL,
  deal_since REAL, first_seen REAL, last_seen REAL);
CREATE INDEX IF NOT EXISTS deals ON products(kind, last_seen);
CREATE TABLE IF NOT EXISTS prices(id TEXT, day TEXT, price REAL, PRIMARY KEY(id, day)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, country TEXT, status TEXT, last_ok REAL, seconds REAL,
  items INT, error TEXT, error_at REAL);
"""
lock = threading.Lock()  # ponytail: un escritor global; alcanza para SQLite + estos volúmenes
db = None


def connect(path):
    con = sqlite3.connect(path, check_same_thread=False, timeout=60)
    con.row_factory = sqlite3.Row
    return con


def save(items, source, currency, country, feed=False):
    now, today = time.time(), date.today()
    since = (today - timedelta(days=WINDOW_DAYS)).isoformat()
    deals = 0
    with lock, db:
        for it in items:
            if feed:
                ref, days = None, 0
                kind, pct = "feed", it.get("pct", 0)
            else:
                old = [r[0] for r in db.execute("SELECT price FROM prices WHERE id=? AND day>=? AND day<?",
                                                (it["id"], since, today.isoformat()))]
                ref, days = (statistics.median(old), len(old)) if old else (None, 0)
                kind, pct = classify(it["price"], it["listed"], ref, days)
                if kind == "suspect" and source == "CheapShark":  # 90% off en juegos viejos es normal, no un bug
                    kind = "listed"
                db.execute("INSERT INTO prices VALUES(?,?,?) ON CONFLICT(id,day) DO UPDATE SET price=min(price,excluded.price)",
                           (it["id"], today.isoformat(), it["price"]))
            deals += bool(kind)
            db.execute("""INSERT INTO products VALUES(:id,:source,:country,:currency,:name,:url,:image,:category,:seller,
                            :price,:listed,:ref,:days,:kind,:pct,:deal,:now,:now)
                          ON CONFLICT(id) DO UPDATE SET name=excluded.name, url=excluded.url, image=excluded.image,
                            category=excluded.category, seller=excluded.seller, price=excluded.price, listed=excluded.listed,
                            ref=excluded.ref, days=excluded.days, pct=excluded.pct, last_seen=excluded.last_seen,
                            deal_since=CASE WHEN kind=excluded.kind THEN deal_since ELSE excluded.deal_since END,
                            kind=excluded.kind""",
                       {**it, "source": source, "country": country, "currency": currency, "ref": ref, "days": days,
                        "kind": kind, "pct": pct, "deal": now if kind else None, "now": now})
    return deals


def report(name, **f):
    keys = ",".join(f"{k}=?" for k in f)
    with lock, db:
        db.execute(f"UPDATE sources SET {keys} WHERE name=?", (*f.values(), name))


def watch(name, gen, cfg, currency, country, pause, feed=False):
    with lock, db:
        db.execute("INSERT OR IGNORE INTO sources(name,country,status) VALUES(?,?,'esperando')", (name, country))
    time.sleep(hash(name) % 60)  # no arrancar todas juntas
    while True:
        start, count = time.time(), 0
        report(name, status="escaneando")
        try:
            for items in gen(cfg):
                save(items, name, currency, country, feed)
                count += len(items)
                report(name, items=count)
            report(name, status="ok", last_ok=time.time(), seconds=time.time() - start, error=None)
        except Exception as e:  # una tienda caída no puede frenar al resto; queda visible en el panel
            report(name, status="error", error=f"{type(e).__name__}: {e}"[:200], error_at=time.time())
        time.sleep(pause)


def janitor():
    while True:
        cutoff = (date.today() - timedelta(days=90)).isoformat()
        with lock, db:
            db.execute("DELETE FROM prices WHERE day<?", (cutoff,))
            db.execute("DELETE FROM products WHERE last_seen<?", (time.time() - 30 * 86400,))
        time.sleep(86400)


# --- dashboard ----------------------------------------------------------------

FRESH = 36 * 3600  # lo no visto hace más que esto ya no se muestra
PAGE = 24
RAIL = 12
CAT_ORDER = ["Electrónica", "Hogar", "Indumentaria", "Deportes", "Belleza y salud", "Juegos y juguetes",
             "Alimentos y súper", "Otros"]
# Prioriza caídas reales y productos con valor: un tornillo al 90% no le gana a un monitor al 50%.
SCORE = ("pct*log10(price+10)*CASE kind WHEN 'bug' THEN 3 WHEN 'real' THEN 2 WHEN 'suspect' THEN .5 ELSE 1 END")
KEY = "lower(substr(name,1,24))"  # ponytail: agrupa variantes por prefijo; alcanza sin matching de EAN
OFFICIAL = "instr(lower(seller),lower(source))>0"
COLS = f"source,country,currency,name,url,image,category,seller,price,listed,ref,days,kind,pct,deal_since,{SCORE} score"
SORTS = {"best": "score DESC", "off": "pct DESC", "new": "deal_since DESC", "cheap": "price ASC"}


def filters(q):
    """Filtros comunes, sin categoría ni tipo. Valores siempre parametrizados."""
    get = lambda k: (q.get(k) or [""])[0]
    where, args = ["last_seen>?", "kind!=''"], [time.time() - FRESH]
    for col, key in (("source", "store"), ("country", "country")):
        if get(key):
            where.append(f"{col}=?")
            args.append(get(key))
    if get("min"):
        where.append("pct>=?")
        args.append(float(get("min")) / 100)
    if get("official"):
        where.append(OFFICIAL)
    if get("q"):
        where.append("name LIKE ? ESCAPE '\\'")
        args.append("%" + re.sub(r"([%_\\])", r"\\\1", get("q")) + "%")
    return where, args


def nav_counts(con, where, args):
    w = " AND ".join(where + ["kind NOT IN ('vidriera','feed')"])
    rows = con.execute(f"SELECT category, COUNT(DISTINCT {KEY}) c FROM products WHERE {w} GROUP BY category", args)
    return {r["category"]: r["c"] for r in rows}


def query_deals(con, q):
    get = lambda k: (q.get(k) or [""])[0]
    where, args = filters(q)
    cats = nav_counts(con, where, args)
    if get("cat"):
        where.append("category=?")
        args.append(get("cat"))
    by_kind = con.execute(f"SELECT kind, COUNT(DISTINCT {KEY}) c FROM products WHERE {' AND '.join(where)} GROUP BY kind", args)
    kinds = {r["kind"]: r["c"] for r in by_kind}
    wanted = [k for k in get("kind").split(",") if k]
    where.append(f"kind IN ({','.join('?' * len(wanted))})" if wanted else "kind NOT IN ('vidriera','feed')")
    args += wanted
    w = " AND ".join(where)
    total = con.execute(f"SELECT COUNT(DISTINCT {KEY}) FROM products WHERE {w}", args).fetchone()[0]
    offset = max(int(get("offset") or 0), 0)
    rows = con.execute(f"""SELECT * FROM (SELECT {COLS}, MAX({SCORE}) FROM products WHERE {w} GROUP BY {KEY})
                           ORDER BY {SORTS.get(get("sort"), SORTS["best"])} LIMIT ? OFFSET ?""", (*args, PAGE, offset))
    return {"deals": [dict(r) for r in rows], "total": total, "cats": cats, "kinds": kinds}


def diverse(rows, n, seller_cap=2, per_cat=None):
    """Toma las mejores sin repetir producto y sin que un vendedor cope la selección."""
    out, seen, sellers, cats = [], set(), {}, {}
    for r in rows:
        key = " ".join(r["name"].lower().split()[:3])
        who = (r["source"], r["seller"])
        if key in seen or sellers.get(who, 0) >= seller_cap or (per_cat and cats.get(r["category"], 0) >= per_cat):
            continue
        seen.add(key)
        sellers[who] = sellers.get(who, 0) + 1
        cats[r["category"]] = cats.get(r["category"], 0) + 1
        out.append(r)
        if len(out) == n:
            break
    return out


def query_home(con, q):
    where, args = filters(q)
    w = " AND ".join(where)
    good = [dict(r) for r in con.execute(f"""SELECT * FROM (SELECT {COLS},
              ROW_NUMBER() OVER (PARTITION BY category ORDER BY {SCORE} DESC) n
              FROM products WHERE {w} AND kind IN ('bug','real','listed') AND pct<.85) WHERE n<=500
              ORDER BY score DESC""", args)]
    review = [dict(r) for r in con.execute(f"SELECT {COLS} FROM products WHERE {w} AND kind='suspect' ORDER BY price DESC LIMIT 200", args)]
    rails = []
    for cat in CAT_ORDER:
        items = diverse([r for r in good if r["category"] == cat], RAIL)
        if len(items) >= 4:
            rails.append({"category": cat, "items": items})
    cats = nav_counts(con, where, args)
    src = con.execute("SELECT COUNT(*) total, SUM(error IS NULL AND last_ok IS NOT NULL) ok, MAX(last_ok) last FROM sources").fetchone()
    days = con.execute("SELECT COALESCE(MAX(days),0) FROM products").fetchone()[0]
    return {"picks": sorted(diverse(good, 5, seller_cap=1, per_cat=1), key=lambda r: CAT_ORDER.index(r["category"])), "rails": rails, "review": diverse(review, RAIL), "cats": cats,
            "total": sum(cats.values()), "sources": dict(src), "history_days": days, "history_needed": MIN_DAYS}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        if url.path == "/":
            return self.send(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html"), "rb").read(),
                             "text/html; charset=utf-8")
        con = connect(f"{DATA}/deals.db")
        try:
            q = urllib.parse.parse_qs(url.query)
            if url.path == "/api/deals":
                data = query_deals(con, q)
            elif url.path == "/api/home":
                data = query_home(con, q)
            elif url.path == "/api/sources":
                data = [dict(r) for r in con.execute("SELECT * FROM sources ORDER BY country, name")]
            else:
                return self.send_error(404)
            self.send(json.dumps(data, ensure_ascii=False).encode(), "application/json")
        finally:
            con.close()


def main():
    global db
    os.makedirs(DATA, exist_ok=True)
    db = connect(f"{DATA}/deals.db")
    db.executescript(SCHEMA)
    jobs = [(s[0], vtex, s, s[2], s[3], STORE_PAUSE) for s in VTEX]
    jobs += [(s[0], woo, s, s[2], s[3], STORE_PAUSE) for s in WOO]
    jobs += [(s[0], shopify, s, s[2], s[3], STORE_PAUSE) for s in SHOPIFY]
    jobs += [("CheapShark", cheapshark, None, "USD", "US", FEED_PAUSE)]
    for job in jobs:
        threading.Thread(target=watch, args=job, daemon=True).start()
    for s in RSS:
        threading.Thread(target=watch, args=(s[0], rss, s, "USD", "US", FEED_PAUSE, True), daemon=True).start()
    threading.Thread(target=janitor, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


def test():
    assert classify(3400, 340000, None, 0) == ("", 0), "lista ×100 no es oferta"
    assert classify(68481, 78443336, None, 0) == ("", 0), "lista ×1145 no es oferta"
    assert classify(100, 200, None, 0) == ("listed", .5)
    assert classify(100, 150, None, 0) == ("", 0), "33% no llega al mínimo"
    assert classify(100, 600, None, 0)[0] == "suspect"
    assert classify(100, 0, 300, 5)[0] == "bug"
    assert classify(150, 0, 300, 5) == ("real", .5)
    assert classify(100, 200, 100, 5) == ("vidriera", .5), "siempre costó eso"
    assert classify(100, 10000, 1000, 5)[0] == "bug", "con historial manda la caída real"
    assert classify(0, 9.99, None, 0) == ("listed", 1.0)
    assert categorize("/Informática/Monitores/", "Monitor 24") == "Electrónica"
    assert categorize("", "Remera negra") == "Indumentaria"
    assert categorize("/Bazar/", "Juego de ollas") == "Hogar"
    assert categorize("", "algo raro") == "Otros"
    assert categorize("/TV y Video/", "Rack TV París EMC 2,20m") == "Hogar"
    assert categorize("", "Quaker Old Fashioned Oats") == "Otros"
    s = VTEX[0]
    assert vtex_items([{"productId": "1", "productName": "X", "link": "javascript:alert(1)", "items": [
        {"images": [], "sellers": [{"commertialOffer": {"Price": 5, "ListPrice": 10, "AvailableQuantity": 0}}]},
        {"images": [{"imageUrl": "https://a/b.jpg"}], "sellers": [
            {"sellerName": "A", "commertialOffer": {"Price": 9, "ListPrice": 10, "AvailableQuantity": 1}},
            {"sellerName": "B", "commertialOffer": {"Price": 7, "ListPrice": 10, "AvailableQuantity": 1}}]}]}], s) == [
        dict(id="Frávega:1", name="X", url="", image="https://a/b.jpg", category="Otros", seller="B", price=7, listed=10)]
    global db
    db = connect(":memory:")
    db.executescript(SCHEMA)
    a = dict(id="t:1", name="100% raro_x", url="u", image="", category="Hogar", seller="", price=100, listed=0)
    for d in range(1, 5):
        db.execute("INSERT INTO prices VALUES('t:1',?,300)", ((date.today() - timedelta(days=d)).isoformat(),))
    assert save([a], "t", "ARS", "AR") == 1
    r = query_deals(db, {"q": ["0% raro_"]})
    assert r["deals"][0]["kind"] == "bug" and r["cats"] == {"Hogar": 1} and r["total"] == 1
    assert not query_deals(db, {"q": ["0%xraro"]})["deals"], "LIKE escapado"
    assert query_deals(db, {"country": ["BR"]})["kinds"] == {}, "los contadores respetan los filtros"
    assert query_deals(db, {"kind": ["real"]})["kinds"] == {"bug": 1}, "elegir un tipo no borra los demás"
    for i in range(30):  # variantes del mismo producto: una sola oferta
        save([dict(a, id=f"t:v{i}", name=f"Flexible Mallado Litium 1/2 X {i}cm", seller="Spam", price=100 + i, listed=200)], "t", "ARS", "AR")
    r = query_deals(db, {"country": ["AR"]})
    assert r["total"] == 2 and len(r["deals"]) == 2, r["total"]
    assert query_deals(db, {"offset": ["1"]})["deals"][0]["kind"] == "listed", "paginación"
    for i, who in enumerate(["Spam"] * 6 + ["A", "B", "C"]):
        save([dict(a, id=f"t:c{i}", name=f"Producto {i} distinto", seller=who, category="Electrónica", price=1000, listed=2000)], "t", "ARS", "AR")
    h = query_home(db, {})
    assert [x["seller"] for x in h["rails"][0]["items"]].count("Spam") == 2, "tope por vendedor"
    assert len({x["category"] for x in h["picks"]}) == len(h["picks"]), "portada variada"
    assert query_deals(db, {"official": ["1"]})["total"] == 0
    assert diverse([dict(name="a b c d", source="s", seller="x", category="c"), dict(name="A B C e", source="s", seller="y", category="c")], 5) [1:] == []
    print("ok")


if __name__ == "__main__":
    test() if sys.argv[1:] == ["test"] else main()
