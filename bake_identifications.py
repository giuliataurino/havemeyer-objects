#!/usr/bin/env python3
"""
Tie everything the letters mention to a Met record or a Wikipedia article ONCE, on your
computer, and save the result (with small pictures) beside the site, so the interface no
longer has to reach the catalogs from the browser. Use this when the page says
"The Met catalog could not be reached from this page".

Run it inside the havemeyer-objects folder (where index.html and data.js are):

    python bake_identifications.py              # works and groups shown on the Objects wall, and every sentence
    python bake_identifications.py --no-images  # keep picture links instead of embedding small pictures

It writes  identified.js  next to index.html. Reload the page (or redeploy) and the
pictures and suggestions are there. Safe to stop and run again: finished lookups are kept
in bake_cache.json.

Python 3.9 or newer. Standard library only; if Pillow is installed the embedded pictures
are shrunk to thumbnails (pip install pillow), otherwise larger pictures stay as links.
"""
import argparse, base64, io, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request

MET = "https://collectionapi.metmuseum.org/public/collection/v1"
# The Met's catalog sits behind a filter that turns away clients that do not look like a browser,
# so send the headers an ordinary browser sends.
HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
           "Accept": "application/json, text/plain, */*", "Accept-Language": "en-US,en;q=0.9"}
OPT = {"prefix": "", "ctx": None}      # set from the command line: a relay address, and how certificates are checked
LAST = {"why": ""}                     # the most recent failure, in plain words
KW = {"Sculpture": ["bronze", "statuette", "marble", "relief", "terracotta", "bust", "wax", "statue"],
      "Asian art": ["lacquer", "screen", "bronze", "jade", "porcelain", "tea", "sword", "kakemono", "textile"],
      "Islamic and Near Eastern art": ["luster", "lustre", "bowl", "tile", "carpet", "rug", "jar", "pottery", "faience", "persian"],
      "Decorative arts and textiles": ["glass", "tapestry", "velvet", "brocade", "textile", "favrile", "vase", "chest", "cabinet"],
      "Egyptian, Greek and Roman art": ["glass", "helmet", "statuette", "head", "tanagra", "vase", "marble", "egyptian", "greek"],
      "Prints": ["etching", "drypoint", "lithograph", "aquatint", "print"],
      "Drawings, pastels and watercolors": ["pastel", "drawing", "watercolor", "charcoal", "sketch"],
      "Madonna or Virgin, artist not named": ["madonna", "virgin", "relief"],
      "Painting, artist not named": ["portrait", "landscape", "still life"],
      "Cassatt\u2019s own work (paintings, pastels, prints)": ["cassatt", "pastel", "drypoint", "mother"]}
DEPT = {"P": [11, 21], "Sculpture": [12], "Asian art": [6], "Islamic and Near Eastern art": [14],
        "Decorative arts and textiles": [12, 1], "Egyptian, Greek and Roman art": [10, 13], "Prints": [9],
        "Drawings, pastels and watercolors": [9, 11], "Madonna or Virgin, artist not named": [12, 11],
        "Cassatt\u2019s own work (paintings, pastels, prints)": [1, 9, 11], "Arms and armor": [4]}
CACHE_FILE = "bake_cache.json"
cache = {}


def fetch(url, binary=False, tries=4):
    target = OPT["prefix"] + urllib.parse.quote(url, safe="") if OPT["prefix"] else url
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(target, headers=HEADERS), timeout=60, context=OPT["ctx"]) as r:
                data = r.read()
            time.sleep(0.05)
            return data if binary else json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return None
            LAST["why"] = "the server answered %d %s" % (err.code, err.reason)
            if err.code in (401, 403):
                break                      # refused: trying again will not help
            time.sleep(2 * (attempt + 1))
        except urllib.error.URLError as err:
            reason = str(getattr(err, "reason", err))
            if "CERTIFICATE_VERIFY_FAILED" in reason:
                LAST["why"] = "certificate check failed (%s)" % reason
                break
            LAST["why"] = "could not connect (%s)" % reason
            time.sleep(2 * (attempt + 1))
        except (TimeoutError, json.JSONDecodeError) as err:
            LAST["why"] = "no usable answer (%s)" % (err.__class__.__name__)
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("No answer from %s: %s" % (url, LAST["why"] or "unknown reason"))


def cached(key, make):
    if key not in cache:
        cache[key] = make()
    return cache[key]


def words(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode().lower()
    return set(re.findall(r"[a-z]{4,}", t))


def base(acc):
    m = re.search(r"(\d+\.\d+\.\d+)", acc or "")
    return m.group(1) if m else (acc or "")


def rec(o):
    return {"museum": "The Metropolitan Museum of Art", "id": str(o.get("objectID", "")), "number": o.get("accessionNumber", ""),
            "title": o.get("title", ""), "who": o.get("artistDisplayName") or o.get("culture") or "", "date": o.get("objectDate", ""),
            "img": o.get("primaryImageSmall") or "", "url": o.get("objectURL", ""), "credit": o.get("creditLine", "")}


def met_object(oid):
    return cached("obj:%s" % oid, lambda: fetch("%s/objects/%s" % (MET, oid)))


def met_search(q, artist=False, dept=0):
    def run():
        p = {"q": q}
        if artist: p["artistOrCulture"] = "true"
        if dept: p["departmentId"] = dept
        res = fetch(MET + "/search?" + urllib.parse.urlencode(p))
        return (res or {}).get("objectIDs") or []
    return cached("s:%s:%s:%s" % (q, artist, dept), run)


def resolve(acc):
    def run():
        for q, n in (('"%s"' % base(acc), 8), (base(acc), 20)):
            for oid in met_search(q)[:n]:
                o = met_object(oid)
                if o and base(o.get("accessionNumber")) == base(acc):
                    return rec(o)
        return None
    return cached("acc:" + base(acc), run)


def met_havemeyer(q, artist, depts):
    def run():
        hav = set(met_search("Havemeyer"))
        ids = []
        for d in (depts or [0]):
            for oid in met_search(q, artist, d):
                if oid not in ids: ids.append(oid)
        both = [i for i in ids if i in hav]
        out = []
        for oid in (both or ids)[:40]:
            o = met_object(oid)
            if o and "havemeyer" in (o.get("creditLine") or "").lower():
                out.append(rec(o))
        return out
    return cached("hav:%s:%s:%s" % (q, artist, ",".join(map(str, depts or []))), run)


def wiki(q):
    def run():
        res = fetch("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "generator": "search", "gsrlimit": 1, "gsrsearch": q,
            "prop": "pageimages|info", "inprop": "url", "piprop": "thumbnail", "pithumbsize": 300}))
        pages = ((res or {}).get("query") or {}).get("pages") or {}
        if not pages: return None
        p = list(pages.values())[0]
        return {"museum": "Wikipedia", "id": str(p.get("pageid", "")), "number": "", "title": p.get("title", ""), "who": "", "date": "",
                "img": (p.get("thumbnail") or {}).get("source", ""), "url": p.get("fullurl", "")}
    return cached("wiki:" + q, run)


def best(lst, text):
    t, top = words(text), None
    for o in lst:
        n = len(words(o["title"]) & t) * 2 + (1 if o["img"] else 0)
        if top is None or n > top[0]: top = (n, o)
    return top


def with_basis(o, basis, strength):
    o = dict(o); o["basis"] = basis; o["strength"] = strength; return o


def identify_work(w):
    accs = [a.strip() for a in (w.get("acc") or "").split(";") if a.strip()]
    sur = re.sub(r"\s*\(.*$", "", w["artist"]).replace("After ", "").split(" ")[-1]
    firm = bool(re.search(r"number cited|another route", w["out"])); elsewhere = (w.get("met") or "").startswith("Not")
    s = None
    if accs:
        r = resolve(accs[0])
        if r: s = with_basis(r, "the Met number tied to this work" + ("" if firm else " (a tentative suggestion)"), "strong" if firm else "tentative")
    if s and s["img"]: return s
    m = None
    if not elsewhere and not s:
        b = best(met_havemeyer(sur, True, DEPT.get("P" if w["g"] == "P" else w["cat"], [])), w["label"] + " " + w["desc"])
        if b and b[0] >= 4: m = with_basis(b[1], "a Havemeyer work by %s at the Met whose title shares words with the letters\u2019 wording" % sur, "tentative")
    if m and m["img"]: return m
    p = wiki(w.get("wq") or (sur + " " + re.sub(r"\(.*?\)", "", w["label"])))
    if p and p["img"] and (w.get("wq") or words(p["title"]) & words(w["label"] + " " + sur)):
        return with_basis(p, "a Wikipedia article found by searching the artist and title" + ("; the work is not in the Met" if elsewhere else ""), "tentative" if w.get("wq") else "weak")
    return s or m


def identify_sentence(m, wby):
    w = wby.get(m["label"]) or wby.get(m["inf"].get("guess") or "")
    if w:
        s = identify_work(w)
        if not s: return None
        return with_basis(s, ("identified by wording as \u201c" if m["ident"] else "inferred to be \u201c") + w["label"] + "\u201d; " + s["basis"], s["strength"] if m["ident"] else "weak")
    guess = m["inf"].get("guess") or ""
    named = guess if guess.endswith(", work not identified") else (m["label"] if m["label"].endswith(", work not identified") else "")
    if named:
        a = named.replace(", work not identified", ""); sur = a.split(" ")[-1]
        b = best(met_havemeyer(sur, True, DEPT.get("P" if m["g"] == "P" else m["kind"], [])), m["t"])
        if b:
            return with_basis(b[1], "a Havemeyer work by %s at the Met" % a + (" whose title shares words with the sentence" if b[0] >= 3 else "; the sentence does not say which work"), "tentative" if b[0] >= 3 else "weak")
        p = wiki(a + (" painter" if m["g"] == "P" else " artist"))
        return with_basis(p, "the Wikipedia article on %s; no Havemeyer work by this artist was found at the Met" % a, "weak") if p and p["img"] else None
    kws = [k for k in KW.get(m["kind"], []) if k in m["t"].lower()][:2] or KW.get(m["kind"], [])[:1]
    if not kws: return None
    for q in ([" ".join(kws)] + ([kws[0]] if len(kws) > 1 else [])):
        b = best(met_havemeyer(q, False, DEPT.get(m["kind"], [])), m["t"])
        if b: return with_basis(b[1], "a Havemeyer object at the Met found with \u201c%s\u201d; an example of the kind, not necessarily the one meant" % q, "weak")
    return None


def thumbnail(url):
    """Return a small data: picture for url, or the url itself when it cannot be shrunk."""
    def run():
        try:
            data = fetch(url, binary=True, tries=2)
        except RuntimeError:
            return url
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB"); im.thumbnail((220, 220))
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=72); data = buf.getvalue()
        except Exception:
            if len(data) > 90000: return url     # too big to embed without Pillow
        return "data:image/jpeg;base64," + base64.b64encode(data).decode()
    return cached("img:" + url, run)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-images", action="store_true", help="keep picture links instead of embedding small pictures")
    ap.add_argument("--via", default="", help='send every request through a relay you already run, e.g. --via "http://localhost:8000/?url="')
    ap.add_argument("--insecure", action="store_true", help="do not check certificates (only for a work network that re-signs them)")
    args = ap.parse_args()
    OPT["prefix"] = args.via
    if args.insecure:
        import ssl
        OPT["ctx"] = ssl._create_unverified_context()
    else:
        try:
            import ssl, certifi                      # use certifi's certificates when it is installed
            OPT["ctx"] = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            OPT["ctx"] = None
    if not os.path.exists("data.js"):
        sys.exit("Run this inside the havemeyer-objects folder, next to data.js and index.html.")
    raw = open("data.js", encoding="utf-8").read()
    D = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    if os.path.exists(CACHE_FILE):
        try: cache.update(json.load(open(CACHE_FILE, encoding="utf-8")))
        except Exception: pass
    print("Checking that the Met catalog answers ...")
    try:
        n = len(met_search("Havemeyer"))
    except RuntimeError as err:
        why = LAST["why"]
        tip = ("This is a certificate problem, common on a work VPN that re-signs traffic, or on a Python without certificates.\n"
               "  Try:  python3 -m pip install certifi   and run again;\n"
               "  or, on the work network only:  python3 bake_identifications.py --insecure" if "certificate" in why else
               "The Met is refusing this computer or network (often a VPN or a shared office address).\n"
               "  Try once with the VPN off, or from another network;\n"
               "  or send requests through a relay you already run:  python3 bake_identifications.py --via \"http://localhost:PORT/?url=\"" if "answered 40" in why else
               "The computer could not connect at all. Check the internet connection, VPN or firewall;\n"
               "  if you run a relay that can reach the Met:  python3 bake_identifications.py --via \"http://localhost:PORT/?url=\"")
        sys.exit("The Met catalog did not answer from this computer.\n  Reason: %s\n%s\n\nQuick check in a browser: %s/objects/436573 should show a block of text starting with {\"objectID\"." % (why or err, tip, MET))
    print("  OK: %d records mention Havemeyer" % n)
    wby = {w["label"]: w for w in D["works"]}
    items = [("work:" + w["id"], "work", w) for w in D["works"]] + [(m["mid"], "sent", m) for m in D["mentions"]]
    out, tied, t0 = {}, 0, time.time()
    for k, (iid, kind, x) in enumerate(items, 1):
        try:
            s = identify_work(x) if kind == "work" else identify_sentence(x, wby)
        except RuntimeError as err:
            print("  stopped: %s\nRun the script again to continue." % err); break
        except KeyboardInterrupt:
            print("\nStopped; run again to continue."); break
        if s:
            s = {f: s.get(f, "") for f in ("museum", "id", "number", "title", "who", "img", "url", "basis", "strength")}
            tied += 1
        out[iid] = s or {"none": 1}
        if k % 50 == 0 or k == len(items):
            json.dump(cache, open(CACHE_FILE, "w", encoding="utf-8"))
            print("  %d of %d looked up, %d tied (%.0fs)" % (k, len(items), tied, time.time() - t0), flush=True)
    images = []
    if not args.no_images:
        urls = sorted({s["img"] for s in out.values() if s.get("img", "").startswith("http")})
        print("Fetching %d pictures ..." % len(urls))
        small = {}
        for n, u in enumerate(urls, 1):
            small[u] = thumbnail(u)
            if n % 40 == 0: json.dump(cache, open(CACHE_FILE, "w", encoding="utf-8")); print("  %d of %d" % (n, len(urls)), flush=True)
        table = []                                   # each picture is stored once and referred to by number
        index = {}
        for s in out.values():
            u = s.get("img")
            if u in small:
                v = small[u]
                if v not in index: index[v] = len(table); table.append(v)
                s["img"] = "@%d" % index[v]
        images = table
    json.dump(cache, open(CACHE_FILE, "w", encoding="utf-8"))
    with open("identified.js", "w", encoding="utf-8") as f:
        f.write("window.HAVEMEYER_IDENTIFIED=" + json.dumps({"made": time.strftime("%Y-%m-%d"), "images": images, "sug": out}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";")
    print("\nSaved identified.js: %d items, %d tied to a record or article (%.1f MB).\nReload the page, or commit identified.js and redeploy." % (len(out), tied, os.path.getsize("identified.js") / 1e6))


if __name__ == "__main__":
    main()
