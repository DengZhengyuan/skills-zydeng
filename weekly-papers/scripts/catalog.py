"""Small, local metadata client. No PDF downloads, OA filter or model API."""
import datetime as dt
from collections import Counter, defaultdict
import html
import json
import os
import re
import time
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, unquote, quote
from urllib.request import Request, build_opener, HTTPRedirectHandler


def doi(s):
    s = unquote(s or "").strip().lower()
    return re.sub(r"\s+", "", re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi\s*:\s*)", "", s))


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s or "").casefold() if c.isalnum())


def anniversary(day):
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=28)


def abstract(idx):
    if not isinstance(idx, dict):
        return ""
    pairs = sorted((n, w) for w, positions in idx.items() for n in positions)
    if not pairs or any(n != i for i, (n, _) in enumerate(pairs)):
        return ""
    return " ".join(w for _, w in pairs)


def clean(x):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(x or ""))).split())


def unique(xs):
    return list(dict.fromkeys(x for x in xs if x))


def cross_date(r):
    for k in ("published-online", "published", "published-print", "issued"):
        parts = (r.get(k) or {}).get("date-parts", [[]])[0]
        if parts and parts[0]:
            return "-".join(str(n).zfill(2) for n in parts if n)
    return ""


def parse(r, source):
    if source == "openalex":
        if r.get("is_retracted"):
            return None
        loc = r.get("primary_location") or {}
        authors = r.get("authorships") or []
        return dict(doi=doi(r.get("doi")), eng=clean(r.get("title")),
                    auth=[a.get("raw_author_name") or (a.get("author") or {}).get("display_name") or "" for a in authors],
                    unit=unique(i.get("display_name") for a in authors for i in (a.get("institutions") or [])),
                    journal=(loc.get("source") or {}).get("display_name") or "",
                    published=r.get("publication_date") or str(r.get("publication_year") or ""),
                    abstract=abstract(r.get("abstract_inverted_index")), source=source,
                    url=loc.get("landing_page_url") or r.get("id") or "")
    authors = r.get("author") or []
    return dict(doi=doi(r.get("DOI")), eng=clean((r.get("title") or [""])[0]),
                auth=[a.get("name") or " ".join([a.get("given", ""), a.get("family", "")]).strip() for a in authors],
                unit=unique(i.get("name") for a in authors for i in a.get("affiliation", [])),
                journal=clean((r.get("container-title") or [""])[0]), published=cross_date(r),
                abstract=clean(r.get("abstract")), source=source, url=r.get("URL") or "")


class FixedHost(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request_spec(service, q, date, limit):
    headers = {"Accept": "application/json", "User-Agent": "WeeklyPapers/1.0"}
    lo, hi = anniversary(date), date
    if q["window"] == "back":
        hi = lo - dt.timedelta(days=1)
    if service == "openalex":
        key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if key:
            headers["Authorization"] = "Bearer " + key
        base = "https://api.openalex.org/works"
        if q.get("doi"):
            return base + "/https://doi.org/" + quote(q["doi"], safe="/"), headers
        filters = ["to_publication_date:" + hi.isoformat()]
        if q["window"] == "new":
            filters.append("from_publication_date:" + lo.isoformat())
        if q.get("author"):
            filters.append("raw_author_name.search:" + q["author"].replace(",", " "))
        if q.get("journal"):
            filters.append("primary_location.source.id:" + resolve_source(q["journal"],headers))
        params = {"search.title_and_abstract": q["text"], "filter": ",".join(filters), "per_page": limit}
    else:
        base = "https://api.crossref.org/works"
        if q.get("doi"):
            return base + "/" + quote(q["doi"], safe=""), headers
        filters = ["until-pub-date:" + hi.isoformat()]
        if q["window"] == "new":
            filters.append("from-pub-date:" + lo.isoformat())
        params = {"query.bibliographic": q["text"], "rows": limit, "filter": ",".join(filters)}
        if q.get("author"):
            params["query.author"] = q["author"]
        if q.get("journal"):
            params["query.container-title"] = q["journal"]
    return base + "?" + urlencode(params), headers


def resolve_source(name, headers):
    if re.fullmatch(r"S[0-9]+", name):
        return name
    url = "https://api.openalex.org/sources?" + urlencode({"search": name, "per_page": 15})
    with build_opener(FixedHost()).open(Request(url, headers=headers),timeout=12) as res:
        matches = [r["id"].split("/")[-1] for r in json.load(res)["results"] if norm(r["display_name"]) == norm(name)]
    if not matches:
        raise ValueError("期刊名称没有对应的 OpenAlex 记录")
    return "|".join(matches)


def fetch(service, q, date, limit):
    url, headers = request_spec(service, q, date, limit)
    with build_opener(FixedHost()).open(Request(url, headers=headers), timeout=16) as res:
        raw = json.load(res)
    if service == "openalex":
        items = [raw] if q.get("doi") else raw["results"]
    else:
        items = [raw["message"]] if q.get("doi") else raw["message"]["items"]
    return [item for item in (parse(x, service) for x in items) if item and item["eng"]]


def plan(cfg, args):
    authors = {p["code"]: p["name"] for p in cfg["authors"]}
    def resolve(value, prefix, names):
        if value and re.fullmatch(prefix + r"[0-9]+", value, re.I):
            if value.upper() not in names:
                raise ValueError(f"清单中没有编号 {value}")
            return names[value.upper()]
        return value or ""
    author = resolve(args.author, "P", authors)
    journal = resolve(args.journal, "J", cfg["journals"])
    topic = getattr(args, "topic", None)
    if topic:
        if topic not in cfg["topics"]:
            raise ValueError(f"研究方向清单中没有子题 {topic}")
        if args.category and args.category != topic[0]:
            raise ValueError("子题编号与指定大类不符")
        return [dict(cat=topic[0], window=args.window, text=cfg["topics"][topic]["query"],
                     author=author, journal=journal)]
    if args.doi or args.query:
        return [dict(cat=args.category, window=args.window, text=args.query or "", doi=doi(args.doi),
                     author=author, journal=journal)]
    qs = []
    for c, mode, text, *au in cfg["searches"] + cfg.get("author_searches", []):
        if args.category and c != args.category:
            continue
        if args.window != "any" and mode != args.window:
            continue
        if au and au[0] not in authors:
            continue
        qs.append(dict(cat=c, window=mode, text=text, author=author or (authors[au[0]] if au else ""), journal=journal))
    return qs


def bibliographic_key(row):
    """Only join a missing DOI on corroborated, unambiguous bibliographic data."""
    authors = row.get("auth") or []
    if not isinstance(authors, list) or not authors:
        return None
    key = (norm(row.get("eng")), norm(authors[0]), norm(row.get("journal")),
           (row.get("published") or "")[:4])
    return key if all(key) and key[-1].isdigit() and len(key[-1]) == 4 else None


def merge_fields(prev, row):
    """Combine hits already identified as the same work."""
    matches = unique(prev.get("matches", []) + row.get("matches", []))
    seen = prev.get("seen") or row.get("seen")
    d = row["doi"] or prev["doi"]
    old_text, new_text = norm(prev.get("abstract")), norm(row.get("abstract"))
    if new_text and old_text in new_text and old_text != new_text:
        # Retain fields not supplied by the source with the fuller abstract.
        prev.update({k: v for k, v in row.items() if v})
    else:
        prev.update({k: v for k, v in row.items() if v and not prev.get(k)})
    prev.update(doi=d, seen=seen, matches=matches)


def merge_candidate(records, row):
    """Only irreversible matches belong here. Delay DOI inference until checkpoint."""
    d = doi(row.get("doi"))
    fields = ("eng", "auth", "journal", "published", "source", "url", "abstract")
    key = ("doi", d) if d else ("raw", json.dumps([row.get(k) for k in fields]))
    row = dict(row, doi=d)
    if key in records:
        merge_fields(records[key], row)
    else:
        records[key] = row


def resolved_candidates(records):
    """Infer a DOI only for a one-to-one match across the entire candidate set."""
    groups = defaultdict(list)
    for row in records.values():
        key = bibliographic_key(row)
        if key:
            groups[key].append(row)
    pool = []
    for row in records.values():
        group = groups.get(bibliographic_key(row), ())
        if len(group) == 2 and bool(group[0]["doi"]) != bool(group[1]["doi"]):
            if row is group[1]:
                continue
            combined = row.copy()
            merge_fields(combined, group[1])
            # A later query can reveal a second DOI. Keep both inputs so the
            # provisional match can be undone even after saving and resuming.
            combined["doi_match_sources"] = [part.copy() for part in group]
            pool.append(combined)
        else:
            pool.append(row.copy())
    return pool


def search(plan, cfg, day, limit, engine, history, old, log, save):
    services = ["openalex", "crossref"] if engine == "auto" else [engine]
    bad, fails = set(), {s: 0 for s in services}
    levels = cfg.get("journal_levels", {})
    journals = {norm(v): k for k, v in cfg["journals"].items() if levels.get(k) != "暂停"}
    authors = {p["code"]: p for p in cfg["authors"] if p.get("track") != "暂停"}
    def tag(row):
        names = {norm(a) for a in row.get("auth", [])}
        hits = [k for k, p in authors.items() if norm(p["name"]) in names]
        row["abstract_status"] = "待核原文" if (row.get("abstract") or "").strip() else "待补摘要"
        row["author_hits"] = hits
        row["author_levels"] = {k: authors[k].get("track", "") for k in hits}
        row["journal_hit"] = journals.get(norm(row.get("journal")), "")
        row["journal_level"] = levels.get(row["journal_hit"], "")
        row["check_self"] = any(norm(n) in names for n in cfg.get("own_check", []))
    known_dois, known_titles = history
    records = {}
    for row in old:
        for part in row.get("doi_match_sources") or [row]:
            merge_candidate(records, part)

    def checkpoint():
        pool = resolved_candidates(records)
        counts = Counter(norm(row["eng"]) for row in pool)
        for row in pool:
            tag(row)
            title = norm(row["eng"])
            row["title_conflicts"] = []
            if title in known_titles:
                row["title_conflicts"].append("往期同题")
            if counts[title] > 1:
                row["title_conflicts"].append("候选同题")
        save(pool, log)
        return pool

    pool = []
    successful = 0
    for q in plan:
        if bad.issuperset(services):
            break
        for service in services:
            if service in bad:
                continue
            entry = dict(query=q, service=service, when=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"))
            log.append(entry)
            try:
                rows = fetch(service, q, day, limit)
                entry["count"] = len(rows)
                successful += 1
                fails[service] = 0
            except (OSError, URLError, ValueError, KeyError, TypeError, IndexError) as exc:
                code = exc.code if isinstance(exc, HTTPError) else type(exc).__name__
                entry["error"] = str(code)
                fails[service] += 1
                if code in (401, 403, 429) or fails[service] >= 2:
                    bad.add(service)
                print(service, "检索未完成", code)
                pool = checkpoint()
                time.sleep(1.1)
                continue
            added = same_title = 0
            for r in rows:
                d, title = doi(r.get("doi")), norm(r["eng"])
                if not title or (d and d in known_dois):
                    continue
                r["seen"] = day.isoformat()
                r["matches"] = [q["cat"]] if q["cat"] else []
                merge_candidate(records, r)
                if title in known_titles:
                    same_title += 1
                else:
                    added += 1
            entry["eligible_hits"] = added
            entry["historical_title_hits"] = same_title
            pool = checkpoint()
            print(q["cat"] or "-", service, len(rows), "条，去除往期后命中", added,
                  "条，另有往期同题待核", same_title, "条", flush=True)
            time.sleep(1.1)
            if (q.get("doi") and any(row.get("abstract") for row in rows)) or (added and not q.get("doi")):
                break
    missing = sum(not (r.get("abstract") or "").strip() for r in pool)
    conflicts = sum(bool(r.get("title_conflicts")) for r in pool)
    print("累计候选", len(pool), "条，其中待补摘要", missing, "条，同题待核", conflicts,
          "条。先核对完整英文原文，再翻译并判断是否推荐。")
    if not successful:
        raise ValueError("没有成功的查询。改用期刊官网或机构库，保留草稿，不能将失败解释为没有论文。")
