"""Local Markdown sources for weekly-papers. Only initialization writes these files."""
import re
from urllib.parse import quote, unquote

JOURNALS = "Journal List.md"
PEOPLE = "Researcher List.md"
TOPICS = "Research Topics.md"
FILES = (JOURNALS, PEOPLE, TOPICS)
LIST_KEYS = {"authors", "journals", "journal_groups", "journal_levels", "searches", "author_searches"}
PERIOD = {"new": "追新", "back": "补读", "any": "不限"}
MODE = {v: k for k, v in PERIOD.items()}
J_LEVELS = ("重点", "常规", "低频", "暂停")
P_LEVELS = ("定向", "候选", "观察", "仅回溯", "暂停")
T_LEVELS = ("重点", "关注", "低频", "定向关注", "观察", "备选", "暂停", "暂不跟踪")
TERMS = ("对象词", "问题或方法词", "扩展词")

J_INTRO = """# 期刊与出版来源

[研究者清单](Researcher%20List.md) · [研究方向](Research%20Topics.md)

**增删**　复制同组一行，换成未用的 J 编号和期刊英文全名。删整行即可移除，其他编号不用重排。分组只方便浏览。

**关注等级**　「重点」优先核对，「常规」随主题筛选，「低频」在需要补查时参考，「暂停」保留条目并停用标记。名单用于标记和选文，不限制其他来源入选。

**指定期刊**　可以说“用 J01 查 A5.1”。保存后下次检索即生效。"""

P_INTRO = """# 研究者清单

[期刊清单](Journal%20List.md) · [研究方向](Research%20Topics.md)

**增删**　复制一位研究者的整段，换用未占用的 P 编号。姓名填英文署名，也可写成「中文名 · 英文署名」。新增时同步更换机构、方向、检索词和代表作，未知项可留空。移除时删掉从该标题到下一位标题之前的整段。

**关注等级**　「定向」每周单独检索，「候选」随主题筛选，「观察」只看相关进展，「仅回溯」用于追溯方法来源。「暂停」停止定向检索和作者标记，保留资料及代表作去重。

**检索设置**　定向作者可写一行「定向检索」，依次填大类、时段和英文检索词，用竖线分隔。时段可填追新、补读或不限。没有这一行时，改为「定向」会采用首个方向的大类和前两个英文检索词，年份不限。

**身份与代表作**　机构来自代表作的 OpenAlex 署名记录，仅供辨认同名作者，现职需另核。点击代表作题名可查看论文。新增时可填 DOI 或留空。保留的代表作会参与查重，删除整段也会移除该条去重依据。"""


def seed(defaults, prefs, ref):
    """Render one initial set, carrying forward older JSON overrides by code and identity."""
    base = {**defaults, **prefs}
    remaining = dict(base["journals"])
    jtext = [J_INTRO]
    groups = list(base["journal_groups"].items()) + [("其他来源", list(remaining))]
    for title, codes in groups:
        rows = []
        for code in codes:
            if code not in remaining:
                continue
            name = remaining.pop(code)
            level = base["journal_levels"].get(code, "常规") if defaults["journals"].get(code) == name else "常规"
            rows.append(f"| {code} | {name} | {level} |")
        if rows:
            jtext.append(f"## {title}\n\n| 编号 | 期刊名称 | 关注等级 |\n| --- | --- | --- |\n" + "\n".join(rows))

    people = [P_INTRO]
    originals = {(p["code"], p["name"], p.get("example")): p for p in defaults["authors"]}
    for old in base["authors"]:
        code, name = old["code"], old["name"]
        original = originals.get((code, name, old.get("example")), {})
        p = {**original, **old}
        label = p.get("label") or name
        if label.split(" · ")[-1] != name:
            label = name
        level = p.get("track", "候选")
        if level == "已指定":
            level = "定向"
        unit = p.get("institution", "待核")
        if p.get("source"):
            unit += f'　[署名记录]({p["source"]})'
        example = p.get("example", "")
        if example and p.get("subject"):
            example = f'[{p["subject"]}](https://doi.org/{quote(example, safe="/.-_")})　{p["citation"]}'
        block = [f"## {code}　{label}\n", f"- 关注等级　{level}", f"- 代表作署名机构　{unit}",
                 f'- 方向　{p.get("themes", "")}', f'- 研究问题　{p.get("question", "")}',
                 f'- 英文检索词　{p.get("keywords", "")}']
        for cat, mode, query, target in base["author_searches"]:
            if code == target:
                block.append(f"- 定向检索　{cat} | {PERIOD[mode]} | {query}")
        block.extend([f'- 辨认线索　{p.get("clue", "")}', f"- 代表作　{example}"])
        people.append("\n".join(block))

    table = "\n".join(f"| {target} | {PERIOD[mode]} | {words} |" for target, mode, words in base["searches"])
    topics = (ref/"topics.md").read_text(encoding="utf-8").replace("<!-- searches -->", table)
    return {JOURNALS: "\n\n".join(jtext)+"\n", PEOPLE: "\n\n".join(people)+"\n", TOPICS: topics}


def require(ok, path, line, message):
    if not ok:
        raise ValueError(f"{path} 第 {line} 行 · {message}")


def lines(text, path):
    fence = None
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if fence:
            if s.startswith(fence):
                fence = None
        elif s.startswith((chr(96)*3, "~~~")):
            fence = s[:3]
        elif s:
            yield no, s
    if fence:
        raise ValueError(f"{path} · Markdown 代码块未闭合，请检查文件末尾")


def row(s, path, no):
    cells = [v.strip() for v in s.strip("|").split("|")]
    require(len(cells) == 3 and all(cells), path, no, "请按表头填写三列，每列都要有值")
    return cells


def parse_journals(text, path):
    names, levels = {}, {}
    header = False
    for no, s in lines(text, path):
        if "|" not in s:
            require(not re.match(r"^J\d+\b", s), path, no, "期刊行需按表头用竖线分隔")
            continue
        if re.fullmatch(r"[\s:|-]+", s):
            continue
        code, name, level = row(s, path, no)
        if code == "编号":
            header = True
            continue
        require(re.fullmatch("J[0-9]+", code), path, no, f"期刊编号应为 J 加数字，收到 {code}")
        require(code not in names, path, no, f"期刊编号 {code} 重复")
        require(name.casefold() not in (x.casefold() for x in names.values()), path, no, f"期刊 {name} 重复")
        require(level in J_LEVELS, path, no, "关注等级可填 " + "、".join(J_LEVELS))
        names[code], levels[code] = name, level
    require(header, path, 1, "缺少期刊表头，请保留「编号」列")
    return names, levels


def parse_people(text, path):
    cards = {}
    current = None
    for no, s in lines(text, path):
        if s.startswith("##"):
            m = re.fullmatch(r"##\s+(P[0-9]+)\s+(.+)", s)
            require(m, path, no, "研究者标题应为「## P编号　姓名」")
            code, label = m.groups()
            require(code not in cards, path, no, f"研究者编号 {code} 重复")
            current = dict(code=code, label=label, name=label.rsplit(" · ", 1)[-1], line=no, queries=[])
            cards[code] = current
        elif s.startswith("- "):
            require(current, path, no, "请先写研究者标题")
            field_line = re.fullmatch(r"-\s+([^\s：:]+)[\s：:]*(.*)", s)
            require(field_line, path, no, "研究者条目缺少字段名")
            key, value = field_line.groups()
            if key == "定向检索":
                if value:
                    cat, time, query = row(value, path, no)
                    require(cat in ("A","B","C","D") and time in MODE, path, no, "应为 大类 | 追新、补读或不限 | 英文检索词")
                    current["queries"].append([cat, MODE[time], query, code])
                continue
            keys = {"关注等级":"track", "方向":"themes", "研究问题":"question", "英文检索词":"keywords",
                    "代表作署名机构":"institution", "辨认线索":"clue", "代表作":"example"}
            if key not in keys:
                require(not key.startswith(tuple(keys) + ("定向检索",)), path, no, "字段名和值之间请加空格")
                continue  # free-form notes never become search terms
            field = keys[key]
            require(field not in current, path, no, f"{key} 重复")
            if field == "track":
                value = "定向" if value == "已指定" else value
                require(value in P_LEVELS, path, no, "关注等级可填 " + "、".join(P_LEVELS))
            elif field == "example" and value:
                link = re.search(r"\]\(https?://(?:dx\.)?doi\.org/(\S+)\)", value, re.I)
                value = unquote(link[1] if link else re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)","",value,flags=re.I))
                require(re.fullmatch(r"10\.[0-9]{4,9}/\S+", value), path, no, "请填代表作 DOI、DOI 链接或留空")
            current[field] = value
    require(text.strip().startswith("# "), path, 1, "请保留清单的一级标题")
    searches = []
    for p in cards.values():
        code, no, queries = p["code"], p.pop("line"), p.pop("queries")
        require("track" in p, path, no, f"{code} 缺少关注等级")
        if p["track"] == "定向":
            if not queries:
                cat = p.get("themes", "")[:1]
                words = " ".join(w.strip() for w in re.split(r"[,，]", p.get("keywords",""))[:2] if w.strip())
                require(cat in ("A","B","C","D") and words, path, no, f"{code} 请填写方向和英文检索词，或添加定向检索")
                queries = [[cat, "any", words, code]]
            searches.extend(queries)
    return list(cards.values()), searches


def parse_topics(text, path):
    schedule, directions, topics = [], {}, {}
    group = direction = subject = ""
    header = False
    for no, s in lines(text, path):
        if s.startswith("|") or re.match(r"^[A-D][0-9.]*\s*\|", s):
            if re.fullmatch(r"[\s:|-]+", s):
                continue
            target, time, words = row(s, path, no)
            if target == "编号":
                header = True
            else:
                require(time in MODE, path, no, "时段可填追新、补读或不限")
                schedule.append((no, target, MODE[time], words))
        elif s.startswith("## "):
            m = re.match(r"##\s+([A-D])\s", s)
            group, direction, subject = m[1] if m else "", "", ""
        elif group and s.startswith("### "):
            m = re.fullmatch(r"###\s+([A-D]\d+)\s+(.+)[（(](.+?)[）)]", s)
            require(m and m[1][0] == group, path, no, f"方向标题应为「### {group}编号　名称（等级）」")
            direction, title, level = m.groups()
            require(direction not in directions, path, no, f"方向 {direction} 重复")
            require(level.split("，")[0] in T_LEVELS, path, no, f"无法识别方向等级 {level}")
            directions[direction] = level
            subject = ""
        elif group and re.match(r"^\*\*[A-D]\d", s):
            m = re.fullmatch(r"\*\*([A-D]\d+\.\d+)\s+(.+?)\*\*\s*(.*)", s)
            require(m and m[1].split(".")[0] == direction, path, no, f"子题须在对应方向下，当前方向 {direction}")
            subject, title, level = m.groups()
            require(subject not in topics, path, no, f"子题 {subject} 重复")
            level = (level or directions[direction]).split("，")[0]
            require(level in T_LEVELS, path, no, f"无法识别子题等级 {level}")
            topics[subject] = dict(title=title, level=level, line=no)
        elif group and s.startswith("- **"):
            m = re.fullmatch(r"-\s+\*\*(.+?)\*\*[\s：:]+(.+)", s)
            require(subject and m and m[1] in TERMS, path, no, "请检查子题和对象词、问题或方法词、扩展词的写法")
            require(m[1] not in topics[subject], path, no, f"{subject} 的 {m[1]} 重复")
            topics[subject][m[1]] = m[2]
    require(header, path, 1, "缺少每周主题检索表头，请保留「编号」列")
    require(directions and topics, path, 1, "未识别到研究方向或子题")
    for code, data in topics.items():
        no = data.pop("line")
        for field in TERMS:
            require(data.get(field), path, no, f"子题 {code} 缺少{field}")
        data["query"] = " ".join(re.split(r"[,，]", data[k])[0].strip() for k in TERMS[:2])
    searches = []
    for no, target, mode, words in schedule:
        require(target in ("A","B","C","D") or target in directions or target in topics,
                path, no, f"未找到 {target}，请补回对应方向或子题，或修改本行")
        if words == "自动":
            require(target in topics, path, no, "自动组词需要具体子题编号")
            words = topics[target]["query"]
        levels = (directions.get(target.split(".")[0], ""), topics.get(target, {}).get("level", ""))
        if not any(x.split("，")[0] in ("暂停","暂不跟踪") for x in levels):
            searches.append([target[0], mode, words])
    return directions, topics, searches


def load(root, ref, defaults, prefs, create=False):
    """Read the user's three files together. Never mix a partial local set with templates."""
    present = [n for n in FILES if (root/n).exists()]
    if present:
        missing = [n for n in FILES if n not in present]
        if missing:
            raise ValueError(f"{root} 缺少 {'、'.join(missing)}，请先恢复缺失清单。现有文件已保留。")
        data = {n: (root/n).read_text(encoding="utf-8-sig") for n in FILES}
    else:
        data = seed(defaults, prefs, ref)
    journals, levels = parse_journals(data[JOURNALS], root/JOURNALS)
    authors, targets = parse_people(data[PEOPLE], root/PEOPLE)
    directions, topics, searches = parse_topics(data[TOPICS], root/TOPICS)
    if create and not present:
        root.mkdir(exist_ok=True, parents=True)
        for name, content in data.items():
            with (root/name).open("x", encoding="utf-8") as fp:
                fp.write(content)
    return dict(journals=journals, journal_levels=levels, authors=authors, author_searches=targets,
                directions=directions, topics=topics, searches=searches, local_lists=bool(present or create))
