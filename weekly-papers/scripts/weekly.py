"""Local workflow for weekly-papers. Python 3.9+."""
import argparse
from collections import Counter
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unicodedata
from urllib.parse import urlsplit
from catalog import doi, norm, anniversary, plan, search, bibliographic_key
import reading_lists

BASE = Path(__file__).resolve().parent.parent
REF = BASE / "references"
TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
FIELDS = ("title short eng auth unit journal published date_basis url inst "
          "english body rec").split()
GROUPS = {"A":"流态化基础", "B":"气固模拟", "C":"多孔碳与硅碳", "D":"交叉方法"}


def read(p, default=None):
    if not p.exists() and default is not None:
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def save(p, data):
    p.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=p.parent, encoding="utf-8", delete=False) as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    os.replace(fp.name, p)


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def history(root):
    records = read(REF/"history.json")
    last = max(x["issue"] for x in records)
    question = ""
    for d in sorted((root/"已出刊").glob("第*期")):
        if not d.is_dir() or not re.fullmatch("第[0-9]+期",d.name):
            continue
        item = read(d/"issue.json")
        num = item["number"]
        check(int(d.name[1:-1]) == num, "归档目录与期号不一致，请先核对。")
        if num > last:
            last = num
            question = item.get("next_question", "")
        for i, row in enumerate(item["papers"], 1):
            records.append(dict(issue=num, index=i, title=row["eng"], doi=row.get("doi",""), question=row["title"]))
    return last, records, question


def keys(records, cfg):
    known = [r.get("doi","") for r in records] + cfg.get("omit_doi", []) + [p.get("example","") for p in cfg["authors"]]
    return {doi(x) for x in known if doi(x)}, {norm(r["title"]) for r in records if r.get("title")}


def pdf_filename(data, *, original=False):
    """Use the issue date and a safe single path component for the theme."""
    stamp = dt.date.fromisoformat(data["date"]).strftime("%Y%m%d")
    theme = " ".join(data["theme"].split())
    theme = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "-", theme).strip(" .-")
    check(theme, "请填写可用于文件名的本期主题")
    suffix = "_原版" if original else ""
    name = f"WP{data['number']:03d}_{stamp}_{theme}{suffix}.pdf"
    check(len(name.encode("utf-8")) <= 255, "文件名过长，请精简本期主题")
    return name


def template(number, date, cfg, question):
    slots = []
    for cat, n in cfg["quota"].items():
        for i in range(n):
            slot = dict.fromkeys(FIELDS, "")
            slot.update(cat=cat,kind="追新" if i < cfg["fresh_target"].get(cat,0) else "补读",
                        doi="",unit_label="单位",mode="待核",verified=False)
            slots.append(slot)
    return dict(number=number,date=date.isoformat(),theme="",question=question or cfg.get("focus",""),
                next_question="",exception="",papers=slots)


def date_range(s):
    check(bool(re.fullmatch(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?",s)), "发表日期请写 YYYY-MM-DD、YYYY-MM 或 YYYY")
    if len(s)==4:
        return dt.date.fromisoformat(s+"-01-01"),dt.date.fromisoformat(s+"-12-31")
    if len(s)==7:
        import calendar
        a=dt.date.fromisoformat(s+"-01")
        return a, a.replace(day=calendar.monthrange(a.year,a.month)[1])
    return (dt.date.fromisoformat(s),)*2


def url_is_ok(url):
    u = urlsplit(url)
    return u.scheme in ("http","https") and u.hostname and not u.username and not u.password and not re.search(r"[\s<>]",url)


def validate_abstract(p, tag, source=""):
    """Both check/publish and direct PDF rebuilds must include the reviewed pair."""
    check(p.get("mode") == "完整", tag+" 须刊出完整英文摘要，不接受节选或待核记录")
    for key, label, script in (("english", "完整英文原始摘要", r"[A-Za-z]"),
                               ("body", "完整中文译文", r"[\u3400-\u9fff]")):
        value = p.get(key)
        check(isinstance(value, str) and value.strip(), tag+" 缺少"+label)
        value = value.strip()
        check(re.search(script, value) and not re.fullmatch(r"https?://\S+", value, re.I),
              tag+" 请填入"+label+"正文，链接只能用于查证")
        # Publishers sometimes use an ellipsis within an intact sentence.
        check(not re.search(r"^(?:…|\.{3}|节选|摘录|excerpt\b)|(?:…|\.{3})$|\[(?:…|\.{3}|略|省略)\]", value, re.I)
              and value.casefold() not in {"待核", "待补", "待翻译", "略", "见原文", "见链接", "暂无", "n/a", "tbd", "abstract"},
              tag+" "+label+"有省略或占位标志，请对照原始摘要核实")
    if source:
        # Detect a verbatim fragment even when its mode has been changed to 完整.
        source = re.sub(r"^\s*abstract\b", "", source, flags=re.I)
        source = re.split(r"©|\bcopyright\s+(?:\(c\)\s*)?\d{4}\b", source, maxsplit=1, flags=re.I)[0]
        # Title matching deliberately discards punctuation. Abstract checks
        # must retain decimal points, signs, case and comparison operators.
        def compact(value):
            return "".join(unicodedata.normalize("NFC", value).split())
        full = compact(source.strip().removeprefix(":"))
        printed = compact(p["english"])
        check(printed == full or printed not in full,
              tag+" 英文仅含同一候选摘要的片段，请核对来源并补全")
        if full and printed != full:
            # A database may truncate or distort the publisher's original.
            # Require a separate, auditable reconciliation instead of assuming
            # that non-contiguous text is necessarily a complete abstract.
            reason = p.get("abstract_difference")
            pos = next((i for i, (a, b) in enumerate(zip(full, printed)) if a != b),
                       min(len(full), len(printed)))
            check(isinstance(reason, str) and reason.strip(),
                  f"{tag} 英文与候选摘要不一致（规范化后第 {pos+1} 字符起），"
                  "请逐段补全。若数据库与已核实的出版版本不同，请在 abstract_difference 记录依据")
    check(p.get("verified") is True, tag+" 请核实题录、完整英文摘要及逐段中文全译后再确认")


def source_abstract(p, candidates, tag):
    """A title collision alone must not bind another work's abstract."""
    d, title = doi(p.get("doi")), norm(p["eng"])
    exact = [c for c in candidates if d and doi(c.get("doi")) == d]
    related = [c for c in candidates if norm(c.get("eng")) == title
               and not (d and doi(c.get("doi")))]
    matches = exact or related
    if len(matches) > 1:
        # For an older article without a DOI, use the journal and publication
        # year only to narrow candidates. Never silently take the last title.
        narrowed = [c for c in matches if norm(c.get("journal")) == norm(p["journal"])
                    and (c.get("published") or "")[:4] == p["published"][:4]]
        if len(narrowed) == 1:
            matches = narrowed
        else:
            reason = p.get("abstract_difference")
            check(isinstance(reason, str) and reason.strip(),
                  tag+" 多份候选摘要无法唯一匹配，请核对原始来源并在 abstract_difference 记录依据")
            return ""
    if not matches:
        return ""
    if not exact:
        # A single same-title record can still be an entirely different work.
        # Candidate authors are an array, while an issue uses a display string.
        key = bibliographic_key(matches[0])
        if not key or key[2:] != (norm(p["journal"]), p["published"][:4]):
            return ""
        # Check a complete first name, including names written "Surname, Given".
        boundaries = re.finditer(r"[,，、;；&]|\s+(?:and\b|et\s+al\b)|等|$", p["auth"], re.I)
        if not any(norm(p["auth"][:m.start()]) == key[1] for m in boundaries):
            return ""
    return matches[0].get("abstract") or ""


def validate_issue(data, cfg, seen, expected, candidates=()):
    check(data["number"]==expected,"期号与待编目录不一致")
    day=dt.date.fromisoformat(data["date"])
    check(day<=TODAY, "出刊日期不能晚于今天")
    papers = data["papers"]
    check(data.get("theme","").strip() and data.get("question","").strip(),"需要本期主题和导读问题")
    check(Counter(p.get("cat") for p in papers)==Counter(cfg["quota"]), "领域配额不符，检查配置和记录")
    check(len(papers)==10, "本版面预设十篇。候选不足时保留草稿，报告缺口，勿凑数。")
    ds, ts = (set(x) for x in seen)
    fresh = Counter()
    for i,p in enumerate(papers,1):
        tag = f"第 {i:02} 篇"
        missing=[f for f in FIELDS if not isinstance(p.get(f),str) or not p[f].strip()]
        check(not missing, tag+" 还需填写 "+", ".join(missing))
        check(p.get("kind") in ("追新","补读"), tag+" 阅读类型有误")
        d,t=doi(p.get("doi","")),norm(p["eng"])
        check(not d or re.fullmatch(r"10\.\d{4,9}/\S+",d),tag+" DOI 格式有误")
        check(d or p.get("no_doi_reason","").strip(),tag+" 缺少 DOI，需核实并说明")
        check(not d or d not in ds,tag+" DOI 与往期、代表作或本期重复")
        check(t, tag+" 英文题名缺少有效字符")
        if t in ts:
            reason = p.get("distinct_work_reason")
            check(isinstance(reason, str) and reason.strip(),
                  tag+" 题名与往期或本期相同，请核清版本，只有确属不同作品才填写 distinct_work_reason")
        ds.add(d)
        ts.add(t)
        validate_abstract(p, tag, source_abstract(p, candidates, tag))
        check(p.get("unit_label") in ("单位","团队线索","单位待核"),tag+" 单位来源标注有误")
        for field in ("url","inst","extra_url"):
            if field in p and (p[field] or field!="extra_url"):
                check(url_is_ok(p[field]),tag+" 链接无效 "+field)
        check(p.get("date_basis") in ("首发","卷期","发表"),tag+" 首发、发表或卷期依据不明")
        start,end = date_range(p["published"])
        check(start<=day,tag+" 日期在本期之后，先核对网络首发")
        if p["kind"]=="追新":
            check(start>=anniversary(day) and start<=day and (p["date_basis"]=="首发" or p.get("first_confirmed") is True),tag+" 追新须核对首次发表日期，并在滚动一年内")
            fresh[p["cat"]]+=1
        if any(norm(x) in norm(p["auth"]) for x in cfg.get("own_check", [])):
            check(p.get("namesake_checked") is True,tag+" 疑似本人论文，先核对机构和合作作者")
    if any(fresh[c]!=v for c,v in cfg["fresh_target"].items()):
        check(data.get("exception","").strip(), "追新分配偏离默认配置，请在 exception 说明实际原因")
    return day


def keep(root, records, num, ids):
    catalog={row["index"]:row for row in records if row["issue"]==num}
    check(catalog and all(i in catalog for i in ids),"期号或文章编号不存在")
    path=root/"留存.json"
    chosen=read(path,[])
    pairs={(row["issue"],row["index"]) for row in chosen}
    for i in sorted(set(ids)):
        if (num,i) not in pairs:
            chosen.append(catalog[i])
    save(path,chosen)
    print("本机留存",len(chosen),"篇",path)


def argspec():
    ap=argparse.ArgumentParser(description="每周文献速览的本机工作目录、选文与排版")
    ap.add_argument("--home",type=Path,default=Path(os.environ.get("WEEKLY_PAPERS_HOME","~/Library/Mobile Documents/3L68KQB4HG~com~readdle~CommonDocuments/Documents/阅读材料/Weekly Papers")))
    sub=ap.add_subparsers(dest="cmd", required=True)
    for name in ("status","init-lists","check","preview","publish","probe"):
        sub.add_parser(name)
    start=sub.add_parser("start")
    start.add_argument("--date",type=dt.date.fromisoformat,default=TODAY)
    s=sub.add_parser("search")
    s.add_argument("--category",choices=list(GROUPS),default="")
    s.add_argument("--window",choices=("new","back","any"), default="any")
    target=s.add_mutually_exclusive_group()
    target.add_argument("--query")
    target.add_argument("--doi")
    target.add_argument("--topic", type=str.upper, help="按研究子题组词，如 A5.1")
    s.add_argument("--journal")
    s.add_argument("--author")
    s.add_argument("--engine",choices=("openalex","crossref","auto"),default="auto")
    s.add_argument("--limit",type=int,choices=range(1,51),default=15,metavar="1..50")
    s.add_argument("--plan",action="store_true")
    k=sub.add_parser("keep")
    k.add_argument("issue",type=int)
    k.add_argument("indices",nargs="*",type=int)
    k.add_argument("--pdf",type=Path)
    return ap.parse_args()


def main():
    args=argspec()
    if args.cmd=="probe":
        from catalog import fetch
        successes=0
        for source in ("openalex","crossref"):
            try:
                r=fetch(source,dict(text="fluidization",window="any"),TODAY,1)
                check(bool(r),"无匹配")
                print(source,"可用",r[0]["doi"])
                successes+=1
            except Exception as exc:
                print(source,"尚未联通",getattr(exc,"code",type(exc).__name__))
        check(successes,"本次自检未联通两个数据库，可用期刊网站补查。")
        return
    root=args.home.expanduser().resolve()
    cfgfile=root/"偏好.json"
    defaults, prefs = read(REF/"defaults.json"), read(cfgfile, {})
    general = {k:v for k,v in {**defaults, **prefs}.items() if k not in reading_lists.LIST_KEYS}
    cfg = dict(general)
    if args.cmd != "keep":
        cfg.update(reading_lists.load(root, REF, defaults, prefs, create=args.cmd in ("init-lists", "start")))
    if args.cmd == "init-lists":
        print("三份清单已就绪，保留已有内容。")
        for name in reading_lists.FILES:
            print(root/name)
        return
    check(set(cfg["quota"])==set(GROUPS) and sum(cfg["quota"].values())==10 and all(isinstance(n,int) and n>=0 for n in cfg["quota"].values()),"本地 quota 应为 A、B、C、D 四组，共十篇")
    last, records, question=history(root)
    number=last+1
    label="第%02d期"%number
    work=root/"待编"/label
    final=root/"已出刊"/label
    issue=work/"issue.json"
    if args.cmd != "keep":
        seen=keys(records,cfg)
    if args.cmd=="status":
        print("本机目录",root,"\n最近已出刊",last,"期，已收录",len(records),"篇。下一期",number,"  配额",cfg["quota"])
        print("清单来源", "工作目录中的三份 Markdown" if cfg["local_lists"] else "初始化预览，运行 init-lists 可建立三份 Markdown")
        print("期刊及出版来源",len(cfg["journals"]),"研究者",len(cfg["authors"]),"方向",len(cfg["directions"]),"子题",len(cfg["topics"]))
        print("主题检索",len(cfg["searches"]),"作者定向检索",len(cfg["author_searches"]),"排除 DOI 共",len(seen[0]))
        print("待编稿",issue if issue.exists() else "尚未建立")
        print("上期遗留问题",question or cfg.get("focus",""))
        return
    if args.cmd=="keep":
        if args.pdf:
            import pymupdf as pdf
            with pdf.open(args.pdf) as doc:
                check(re.search(r"第\s*0*"+str(args.issue)+r"\s*期",doc[0].get_text()),"PDF 的期号与要求不符")
                fs=[w for w in (doc[0].widgets() or []) if re.fullmatch(r"keep_\d\d",w.field_name)]
                check(len(fs)==10,"没有识别到十个可编辑方框，请提供文章编号")
                args.indices.extend(int(w.field_name[-2:]) for w in fs if w.field_value not in ("Off","/Off","",None,False))
        check(args.indices,"没有勾选记录。如已将 PDF 扁平化，请按编号留存。")
        keep(root,records,args.issue,args.indices)
        return
    if args.cmd=="start":
        if not cfgfile.exists():
            save(cfgfile,general)
        if not issue.exists():
            check(args.date<=TODAY,"出刊日期不能晚于今天")
            save(issue,template(number,args.date,cfg,question))
        print("使用草稿",issue,"\n实际出刊日期",read(issue)["date"],"\n本地设置",cfgfile)
        return
    if args.cmd=="search" and args.plan:
        print(json.dumps(plan(cfg,args),ensure_ascii=False,indent=2))
        return
    check(issue.exists(),"请先执行 start 建立或恢复草稿")
    data=read(issue)
    if args.cmd=="search":
        pool=work/"candidates.json"
        log=work/"search-log.json"
        def checkpoint(rows,entries):
            save(pool,rows)
            save(log,entries)
        search(plan(cfg,args),cfg,dt.date.fromisoformat(data["date"]),args.limit,args.engine,seen,
               read(pool,[]),read(log,[]),checkpoint)
        print(pool)
        return
    validate_issue(data,cfg,seen,number,read(work/"candidates.json",[]))
    if args.cmd=="check":
        print(label,"双语摘要和题录通过格式校验。仍需逐篇对照来源核验内容。")
        return
    from layout import render
    if args.cmd=="preview":
        render(data,work/"预览.pdf")
        print(work/"预览.pdf")
        return
    check(args.cmd=="publish" and not final.exists(),"该期已存在，禁止覆盖")
    pdfname=pdf_filename(data)
    final.parent.mkdir(parents=True,exist_ok=True)
    staging=Path(tempfile.mkdtemp(prefix=".preparing-",dir=final.parent))
    try:
        render(data,staging/pdfname)
        for article in data["papers"]:
            article.setdefault("seen",data["date"])
        save(staging/"issue.json",data)
        if (work/"search-log.json").exists():
            shutil.copyfile(work/"search-log.json",staging/"search-log.json")
        staging.rename(final)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print("本地已归档",final/pdfname)


if __name__=="__main__":
    try:
        main()
    except (KeyError, ValueError, TypeError, OSError, ImportError) as exc:
        sys.exit("未完成 · "+str(exc))
