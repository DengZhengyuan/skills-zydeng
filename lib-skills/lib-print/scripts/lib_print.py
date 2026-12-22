#!/usr/bin/env python3
"""LibVault print workflow. No translation service and no physical printer calls.

Build creates a candidate outside the vault. Publish requires a recorded visual
review. The location of a published PDF, not a boolean, is the printing state.
"""
from __future__ import annotations
import argparse, contextlib, datetime as dt, hashlib, html, json, math, os, re, shutil, subprocess, sys, tempfile, unicodedata
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / 'assets'
MANIFEST = Path('98 Logs/Print/manifest.json')
PRINT_ROOT = Path('04 Print')
UNPRINTED = PRINT_ROOT / '未打印'
START, END = '<!-- lib-print:start -->', '<!-- lib-print:end -->'
SCHEMA_VERSION = 1
class PrintError(RuntimeError): pass

def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def json_bytes(x): return (json.dumps(x, ensure_ascii=False, indent=2, sort_keys=True)+'\n').encode()
def sha_bytes(b): return hashlib.sha256(b).hexdigest()
def sha_file(p):
    h=hashlib.sha256()
    with Path(p).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()
def atomic_bytes(p, b):
    p=Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.'+p.name+'.', dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(b); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def save_json(p,x): atomic_bytes(p,json_bytes(x))
def safe_inside(vault,p):
    p=Path(p); p=p if p.is_absolute() else vault/p
    p=p.resolve()
    if not p.is_relative_to(vault.resolve()): raise PrintError(f'路径不在指定库内: {p}')
    return p

def frontmatter(text):
    m=re.match(r'\A---\s*\n(.*?)\n---(?:\n|$)',text,re.S)
    if not m: raise PrintError('RC 缺少 YAML frontmatter')
    try:
        import yaml
    except ImportError as e:
        raise PrintError('缺少 PyYAML，请使用配套环境中的 Python。') from e
    try:
        data=yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        raise PrintError(f'RC 的 YAML 无法解析: {e}') from e
    if not isinstance(data,dict): raise PrintError('RC frontmatter 必须为映射')
    return data,text[m.end():]

def check_vault(vault):
    vault=Path(vault).resolve()
    p=vault/'LIBVAULT-PROFILE.json'
    if not p.exists(): raise PrintError('此库未启用 LIBVAULT-PROFILE.json 的 print-reading-v1 配置')
    profile=json.loads(p.read_text())
    if profile.get('profile') != 'print-reading-v1': raise PrintError('此库不是 print-reading-v1 配置')
    return vault

def load_manifest(vault):
    p=vault/MANIFEST
    if not p.exists(): return {'schema_version':SCHEMA_VERSION,'documents':{}}
    data=json.loads(p.read_text())
    if not isinstance(data,dict) or data.get('schema_version')!=SCHEMA_VERSION or not isinstance(data.get('documents'),dict):
        raise PrintError('无法识别的打印 manifest 版本')
    return data

@contextlib.contextmanager
def vault_lock(vault):
    p=vault/'98 Logs/Print/.lock'; p.parent.mkdir(parents=True,exist_ok=True)
    try: fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
    except FileExistsError: raise PrintError(f'已有打印操作锁；确认无运行任务后再检查: {p}')
    try:
        os.write(fd,json_bytes({'pid':os.getpid(),'created_at':now()})); os.close(fd)
        yield
    finally: p.unlink(missing_ok=True)

def chapter_sources(vault,rc,body):
    m=re.search(r'^#{1,6}\s+精读范围\s*\n',body,re.M)
    if not m: raise PrintError('需要在 RC 的“## 精读范围”节列出所选章节链接')
    section=body[m.end():]; n=re.search(r'^#{1,6}\s+',section,re.M)
    if n: section=section[:n.start()]
    links=re.findall(r'\[\[([^\]|]+)(?:\|[^\]]*)?\]\]',section)
    selected=[]
    for raw in links:
        raw=raw.split('#',1)[0].strip()
        if not raw: continue
        rel=Path(raw if raw.lower().endswith('.md') else raw+'.md')
        candidates=[rc.parent/rel,vault/rel]
        if len(rel.parts)==1: candidates+=list(rc.parent.glob(rel.name))
        matches=list(dict.fromkeys(p.resolve() for p in candidates if p.is_file()))
        if len(matches)!=1: raise PrintError(f'章节链接无法唯一解析: {raw}')
        p=safe_inside(vault,matches[0])
        if p.parent != rc.parent or not p.name.startswith('chap.'):
            raise PrintError(f'精读范围只接受同文档的 chap.*.md 章节: {raw}')
        selected.append(p)
    if not selected: raise PrintError('精读范围未选章节；不会默认制作整本')
    return sorted(set(selected),key=lambda p:p.name)

def doc_spec(vault,rc_path,allow_unselected=False):
    vault=Path(vault).resolve()
    rc=safe_inside(vault,rc_path)
    if not rc.is_file() or not rc.name.startswith('RC - '): raise PrintError('需要指定正式 RC 文件')
    data,body=frontmatter(rc.read_text())
    if data.get('type')!='reference_card': raise PrintError('目标不是 reference_card')
    if not allow_unselected and data.get('reading_plan','未筛选')!='精读': raise PrintError('此条目未标记为精读')
    typ=data.get('doc_type'); title=str(data.get('title') or rc.stem.removeprefix('RC - '))
    if typ in ('book','manual','thesis'):
        sources=chapter_sources(vault,rc,body)
        scope='、'.join(p.stem.removeprefix('chap.').split(' ',1)[0] for p in sources)
        scope_label='章节 '+scope
    elif typ in ('paper','proposal','other'):
        main=rc.with_name('MD - '+rc.name.removeprefix('RC - '))
        if not main.is_file(): raise PrintError(f'缺少主正文: {main.name}')
        sources=[main]; scope_label='全文'
    else: raise PrintError(f'不支持的文档类型: {typ}')
    rcp=rc.relative_to(vault).as_posix(); paths=[p.relative_to(vault).as_posix() for p in sources]
    docid=sha_bytes(json_bytes({'rc_path':rcp,'source_paths':paths}))[:16]
    return {'doc_id':docid,'rc_path':rcp,'title':title,'scope':scope_label,'source_paths':paths,'doc_type':typ}

def local_image(vault,src,raw):
    src=Path(src).resolve()
    # Remove a fragment before decoding. %23 and %3F can be filename characters.
    rel=Path(unquote(raw.split('#',1)[0].split('?',1)[0]))
    if rel.parts[:1]!=('images',) or '..' in rel.parts:
        raise PrintError(f'图片须在本条目的 images/ 内: {raw[:120]}')
    p=safe_inside(vault,src.parent/rel)
    if not p.is_relative_to(src.parent/'images'):
        raise PrintError(f'图片不在本条目的 images/ 内: {raw[:120]}')
    if not p.is_file(): raise PrintError(f'缺少图片: {p}')
    return p

def image_paths(vault,src,text):
    try:
        from markdown_it import MarkdownIt
    except ImportError as e:
        raise PrintError('缺少 markdown-it-py，请使用配套环境中的 Python。') from e
    paths=set()
    # Match the import validator, including angle brackets, escaped spaces,
    # titles, reference-style links and balanced parentheses. Ignore code.
    # Keep originals referenced in folded OCR too, even if the render copy
    # hides them. This also preserves the original source-set fingerprint.
    for block in MarkdownIt('commonmark').parse(text):
        for token in block.children or []:
            if token.type=='image':
                paths.add(local_image(vault,src,token.attrGet('src') or ''))
            elif token.type=='text' and re.search(r'!\[[^\]]*\][(\[]',token.content):
                raise PrintError(f'图片引用无法解析，请检查空格和括号: {token.content[:120]}')
    return sorted(paths)

def template_hash(assets,doc_id):
    hashes={}
    for p in sorted(assets.glob('*')):
        if not p.is_file() or p.name.startswith('.'): continue
        if p.name!='figure-layouts.json':
            hashes[p.name]=sha_file(p)
            continue
        config=json.loads(p.read_text())
        layouts=config.pop('documents',{})
        if not isinstance(layouts,dict): raise PrintError('图组配置 documents 必须为映射')
        # All global settings plus only the overrides for the selected item.
        hashes[p.name]=sha_bytes(json_bytes([config,layouts.get(doc_id,{})]))
    return sha_bytes(json_bytes(hashes))

def input_hash(spec,hashes,template,engine):
    return sha_bytes(json_bytes({'sources':hashes,'scope':spec['scope'],'title':spec['title'],'template':template,'engine':engine}))

def matches_published(spec,fp,latest):
    if fp['input_hash']==latest['input_hash']: return True
    # Preflight-only upgrade. Compare against the previous whole-template
    # fingerprint only for the two explicitly paired engines and unchanged
    # effective layout. A later engine or unknown template needs a fresh build.
    metadata=HERE/'render-compat.json'
    if not metadata.is_file(): return False
    pair=json.loads(metadata.read_text())
    if fp['engine_hash']!=pair['current'] or latest.get('engine_hash')!=pair['previous']: return False
    effective=pair['layouts'].get(spec['doc_id'],pair['default'])
    if fp['template_hash']!=effective or latest.get('template_hash')!=pair['old_template']: return False
    return latest['input_hash']==input_hash(spec,fp['source_hashes'],pair['old_template'],pair['previous'])

def fingerprint(vault,spec):
    vault=Path(vault).resolve()
    hashes={}
    for rel in spec['source_paths']:
        p=safe_inside(vault,rel)
        hashes[rel]=sha_file(p)
        for image in image_paths(vault,p,p.read_text()): hashes[image.relative_to(vault).as_posix()]=sha_file(image)
    th=template_hash(ASSETS,spec['doc_id'])
    engine=sha_file(Path(__file__))
    overall=input_hash(spec,hashes,th,engine)
    return {'input_hash':overall,'source_hashes':hashes,'template_hash':th,'engine_hash':engine}

def current_state(vault,spec,fp,manifest):
    vault=Path(vault).resolve()
    if not isinstance(manifest,dict) or manifest.get('schema_version')!=SCHEMA_VERSION or not isinstance(manifest.get('documents'),dict):
        raise PrintError('无法识别的打印 manifest 版本')
    if spec['doc_id'] not in manifest['documents']: return '待制作',None
    doc=manifest['documents'][spec['doc_id']]
    versions=doc.get('versions') if isinstance(doc,dict) else None
    if not isinstance(versions,list) or not versions or doc.get('rc_path')!=spec['rc_path']:
        raise PrintError('该条目打印记录不完整，请核对 RC 路径和版本列表')
    previous=0
    for v in versions:
        if (not isinstance(v,dict) or type(v.get('version')) is not int or v['version']<=previous
                or not isinstance(v.get('pdf_path'),str) or Path(v['pdf_path']).parent not in (UNPRINTED,PRINT_ROOT)
                or not all(isinstance(v.get(k),str) and re.fullmatch('[a-f0-9]{64}',v[k]) for k in ('input_hash','pdf_sha256'))):
            raise PrintError('该条目打印版本、路径或校验值异常，需核对清单')
        previous=v['version']
    latest=versions[-1]; pdf=safe_inside(vault,latest['pdf_path'])
    if not pdf.is_file(): return '需更新',latest
    if not matches_published(spec,fp,latest) or sha_file(pdf)!=latest['pdf_sha256']: return '需更新',latest
    return ('待打印' if pdf.parent == (vault/UNPRINTED) else '已打印'),latest

def queue(vault):
    vault=Path(vault).resolve()
    man=load_manifest(vault); out=[]
    for rc in sorted((vault/'01 Sources').glob('**/RC - *.md')):
        data={}
        try:
            safe_inside(vault,rc)
            data,_=frontmatter(rc.read_text())
            if data.get('reading_plan','未筛选')!='精读': continue
            spec=doc_spec(vault,rc); fp=fingerprint(vault,spec); state,latest=current_state(vault,spec,fp,man)
            out.append({**spec,'state':state,'pdf_path':latest.get('pdf_path') if latest else None})
        except (PrintError,OSError,ValueError) as e:
            out.append({'rc_path':rc.relative_to(vault).as_posix(),'title':str(data.get('title',rc.stem)),'state':'需处理','reason':str(e)})
    return out

def run(cmd,input=None,cwd=None):
    p=subprocess.run(cmd,input=input,text=True,cwd=cwd,capture_output=True)
    if p.returncode: raise PrintError(f'命令失败 ({Path(cmd[0]).name}):\n{p.stderr[-5000:]}\n{p.stdout[-1500:]}')
    return p.stdout

def strip_details(text):
    # HTML details may nest; preserve all surrounding source text.
    pattern=re.compile(r'</?details\b[^>]*>',re.I); depth=0; start=0; out=[]; spans=0
    for m in pattern.finditer(text):
        closing=m.group(0).lower().startswith('</')
        if not closing:
            if depth==0: out.append(text[start:m.start()])
            depth+=1
        elif depth:
            depth-=1
            if depth==0: start=m.end(); spans+=1
    if depth: raise PrintError('存在未闭合的 <details>，请先核对正文')
    out.append(text[start:]); return ''.join(out),spans

def plain_inlines(inlines):
    out=[]
    for x in inlines:
        t=x.get('t'); c=x.get('c')
        if t=='Str': out.append(c)
        elif t in ('Space','SoftBreak','LineBreak'): out.append(' ')
        elif t=='Math': out.append(c[1])
        elif t in ('Strong','Emph','Strikeout','SmallCaps','Superscript','Subscript'): out.append(plain_inlines(c))
        elif t=='Link': out.append(plain_inlines(c[1]))
        elif t=='Span': out.append(plain_inlines(c[1]))
        elif t=='Code': out.append(c[1])
    return ''.join(out)

def block_text(b):
    if b['t'] in ('Para','Plain'): return plain_inlines(b['c'])
    if b['t']=='Header': return plain_inlines(b['c'][2])
    return ''

def walk_nodes(x,fn):
    if isinstance(x,dict):
        x=fn(x)
        return {k:walk_nodes(v,fn) for k,v in x.items()}
    if isinstance(x,list): return [walk_nodes(v,fn) for v in x]
    return x

def normalize_html_table(fragment):
    from lxml import html as lh
    table=lh.fromstring(fragment)
    if table.tag.lower()!='table': raise PrintError('无法解析 HTML 表格')
    if table.xpath('.//table'): raise PrintError('嵌套表格需要人工核对，不能静默丢失结构')
    rows=table.xpath('./tr|./thead/tr|./tbody/tr|./tfoot/tr')
    if not rows: raise PrintError('表格中未发现行')
    # Keep every row in one body so a rowspan crossing a source thead boundary
    # is not truncated by Pandoc's separate TableHead/TableBody representations.
    new=lh.Element('table'); tbody=lh.Element('tbody'); new.append(tbody)
    for row in rows:
        for cell in list(row):
            if cell.tag.lower() not in ('td','th'): continue
            cell.tag='td'
            for attr in ('rowspan','colspan'):
                value=int(cell.get(attr,'1'))
                if value<1: raise PrintError('表格跨度必须为正整数')
        tbody.append(row)
    return lh.tostring(new,encoding='unicode',method='html')

def set_table_widths(table):
    # Pandoc native widths make long prose/CJK cells wrap instead of spilling.
    c=table['c']; n=len(c[2]); weights=[8.0]*n
    rows=[]
    rows+=c[3][1]
    for body in c[4]: rows+=body[2]+body[3]
    rows+=c[5][1]
    for row in rows:
        col=0
        for cell in row[1]:
            span=cell[3]
            text=' '.join(block_text(x) for x in cell[4])
            weight=min(60,max(6,len(text)**0.70)) / max(span,1)
            for j in range(col,min(col+span,n)): weights[j]=max(weights[j],weight)
            col+=span
    total=sum(weights)
    c[2]=[[col[0],{'t':'ColWidth','c':weights[i]/total}] for i,col in enumerate(c[2])]
    return table

def normalize_inline_math_edges(text):
    """Trim only delimiter-adjacent whitespace in evidenced inline mathematics.

    This changes the render copy, not the source. Display math, fenced/inline
    code and escaped dollars are left intact; ordinary currency is untouched.
    """
    protected=re.compile(r'(```[\s\S]*?```|~~~[\s\S]*?~~~|``[^`\n]*``|`[^`\n]*`)')
    chunks=protected.split(text);changes=[]
    pattern=re.compile(r'(?<![\\$])\$(?!\$)([^$\n]+?)(?<!\\)\$(?!\$)')
    def replacement(m):
        inner=m.group(1)
        if inner==inner.strip(): return m.group(0)
        if not (re.search(r'\\[A-Za-z]+|[_^{}=<>]',inner) or re.fullmatch(r'\s*[A-Za-z]\s*',inner)):
            return m.group(0)
        fixed='$'+inner.strip()+'$';changes.append({'before':m.group(0),'after':fixed})
        return fixed
    for i in range(0,len(chunks),2): chunks[i]=pattern.sub(replacement,chunks[i])
    return ''.join(chunks),changes


def pdf_math_leaks(path):
    from pypdf import PdfReader
    leaks=[]
    # An actual currency value is not a leak; require paired literal dollars
    # and TeX syntax, characteristic of a failed scientific inline formula.
    pattern=re.compile(r'\$[^$\n]{0,240}\$')
    for number,page in enumerate(PdfReader(path).pages,1):
        for match in pattern.finditer(page.extract_text() or ''):
            if re.search(r'[_{}]|\\[A-Za-z]+',match.group(0)):
                leaks.append({'page':number,'text':match.group(0)})
    return leaks

def parse_source(vault,path,report):
    vault=Path(vault).resolve()
    text=path.read_text()
    if text.startswith('---\n'): raise PrintError(f'源正文不应有 frontmatter: {path.name}')
    text,hidden=strip_details(text); report['hidden_ocr_blocks']+=hidden
    # A detached panel marker is literal scientific labeling, not a list item.
    # Restrict this to marker-only lines directly before an image.
    text=re.sub(r'(?m)^((?:\([A-Za-z]\)[ \t]*\n)+)(?=!\[)',
        lambda m: m.group(1).replace('(',r'\(').replace(')',r'\)'),text)
    text,math_changes=normalize_inline_math_edges(text)
    report.setdefault('normalized_inline_math_edges',[]).extend(math_changes)
    footers=re.findall(r'^[ \t]*\d{2,5}[ \t]+[A-Z]\d+-\d+[ \t]*$',text,re.M)
    report.setdefault('hidden_source_page_footers',[]).extend(footers)
    text=re.sub(r'^[ \t]*\d{2,5}[ \t]+[A-Z]\d+-\d+[ \t]*$','',text,flags=re.M)
    tables={}
    def table_replace(m):
        token=f'LIBPRINTTABLE{len(tables):04d}TOKEN'
        normalized=normalize_html_table(m.group(0))
        ast=json.loads(run(['pandoc','-f','html+tex_math_dollars','-t','json'],normalized))
        native=[x for x in ast['blocks'] if x['t']=='Table']
        if len(native)!=1: raise PrintError('HTML 表格转换未生成恰好一个 Table')
        tables[token]=set_table_widths(native[0]); report['tables']+=1
        return '\n\n'+token+'\n\n'
    text=re.sub(r'<table\b[^>]*>.*?</table>',table_replace,text,flags=re.S|re.I)
    # Source-PDF path is not reader-facing prose; bibliographic DOI/URL remains.
    text=re.sub(r'^\s*-\s*Source PDF\s*:.*$', '',text,flags=re.M|re.I)
    text=re.sub(r'\[\[([^\]|]+)(?:\|([^\]]+))?\]\]',lambda m:m.group(2) or m.group(1),text)
    ast=json.loads(run(['pandoc','-f','markdown+tex_math_dollars-raw_tex-implicit_figures','-t','json'],text))
    blocks=[]
    for b in ast['blocks']:
        token=block_text(b).strip()
        if token in tables: blocks.append(tables[token])
        else: blocks.append(b)
    # MinerU sometimes places a short subsection label and a block image in
    # one paragraph. Separate image nodes without dropping any surrounding
    # words so every figure receives bounded sizing and caption grouping.
    separated=[]
    for block in blocks:
        if block['t'] in ('Para','Plain') and any(x.get('t')=='Image' for x in block['c']):
            segment=[]
            for inline in block['c']:
                if inline.get('t')=='Image':
                    while segment and segment[-1].get('t') in ('Space','SoftBreak','LineBreak'): segment.pop()
                    if segment:
                        label={'t':'Para','c':segment}
                        if len(plain_inlines(segment))<=90 and any(x.get('t')=='Str' for x in segment) and not any(x.get('t')=='Math' and x['c'][0]['t']=='DisplayMath' for x in segment): label['_lib_print_figure_label']=True
                        separated.append(label)
                    separated.append({'t':'Para','c':[inline]});segment=[]
                else: segment.append(inline)
            while segment and segment[0].get('t') in ('Space','SoftBreak','LineBreak'): segment.pop(0)
            if segment: separated.append({'t':'Para','c':segment})
        else: separated.append(block)
    blocks=separated
    def visit(x):
        if x.get('t')=='Image':
            raw=x['c'][2][0]; p=local_image(vault,path,raw)
            x['c'][2][0]=str(p); report['images']+=1
            x['c'][0][2]=[['width','100%'],['height','0.55\\textheight']]
        elif x.get('t')=='Table':
            x=set_table_widths(x)
        elif x.get('t')=='Math':
            if re.search(r'\\(?:input|include|write|openout|read|catcode|csname|usepackage|documentclass|newcommand|def|special)\b',x['c'][1]):
                raise PrintError('公式包含非数学文件/宏操作，需要人工核对')
            report['math_blocks' if x['c'][0]['t']=='DisplayMath' else 'inline_math']+=1
        elif x.get('t')=='RawBlock' and x['c'][0]=='html':
            raise PrintError(f'未处理的 HTML 块可能在 PDF 中丢失: {x["c"][1][:80]}')
        return x
    ast['blocks']=walk_nodes(blocks,visit)
    return ast

def translation_issues(blocks,start_from_beginning=False):
    """Detect missing pairs without treating a title page as body prose."""
    issues=[]
    def inspect_group(group,started,section='',refs=False,path=''):
        more_headings=any(x.get('t')=='Header' for x in group[1:])
        for i,b in enumerate(group):
            t=b['t']; txt=block_text(b).strip()
            if t=='Header':
                section=txt
                head=re.sub(r'^\d+(?:\.\d+)*\.?\s*','',txt).casefold()
                # A paper title may begin with Analysis, Results, Model, etc.
                # Authors and affiliations before the first section are metadata.
                if (not started and not path and i==0 and b['c'][0]==1 and more_headings
                        and not re.fullmatch(r'(abstract|introduction|results?|methods?|discussion|conclusions?|摘要|引言|结果|方法|讨论|结论)(?:\s*/.*)?',head)):
                    continue
                if re.match(r'(references|bibliography|参考文献)(?:\b|\s|$)',head): refs=True
                if re.match(r'appendi(?:x|ces)|附录',head): refs=False; started=True
                if re.match(r'(authors?|affiliations?|metadata|article information|copyright|作者|单位|题录)(?:\b|\s|$)',head):
                    continue
                if (b['c'][0]>1 or i>0 or re.match(r'abstract|摘要|introduction|引言|绪论|background|results?\b|discussion|conclusions?|methods?|materials|experiments?|model(?:ling|ing)?\b|theory|analysis|summary|highlights|结果|讨论|结论|方法|实验|材料',head)):
                    started=True
                continue
            if refs: continue
            if t in ('BulletList','OrderedList','BlockQuote','Div'):
                groups=(b['c'] if t=='BulletList' else b['c'][1] if t=='OrderedList'
                        else [b['c'] if t=='BlockQuote' else b['c'][1]])
                for j,items in enumerate(groups):
                    inspect_group(items,started,section,False,f'{path}{i}/{j}/')
                continue
            if not started or t not in ('Para','Plain') or not txt: continue
            def issue(reason):
                issues.append({'block':i,'path':f'{path}{i}','section':section,'text':txt[:180],'reason':reason})
            if txt.startswith('译文：'):
                if not re.search(r'[\u3400-\u9fff]',txt[3:]): issue('译文标记后缺少中文内容')
                continue
            prose=plain_inlines([x for x in b['c'] if x.get('t') not in ('Math','Code','Image')]).strip()
            if not prose or re.match(r'^(doi|url|source pdf)\s*:',prose,re.I): continue
            if re.match(r'^(©|copyright\b|received\b|accepted\b|available online\b|published online\b)',prose,re.I): continue
            if '译文：' in prose:
                if not re.search(r'[\u3400-\u9fff]',prose.split('译文：',1)[1]): issue('行内译文为空')
                continue
            if re.search(r'[\u3400-\u9fff]',prose): continue
            if re.fullmatch(r'(?:fig(?:ure)?|table|eq(?:uation)?)\.?\s*\d+[a-z]?[.:]?',prose,re.I): continue
            words=re.findall(r'[A-Za-z]{2,}',prose)
            if len(words)<2 and not (words and prose.endswith(('.','!','?'))): continue
            if not re.search(r'[a-z]{2}',prose) and len(words)<5: continue
            nxt=block_text(group[i+1]).strip() if i+1<len(group) else ''
            if not nxt.startswith('译文：'): issue('英文段落缺少紧随的中文译文')
    inspect_group(blocks,start_from_beginning)
    return issues

def is_image_para(b):
    return b.get('t')=='Para' and len(b['c'])==1 and b['c'][0].get('t')=='Image'

def ast_to_latex(ast): return run(['pandoc','-f','json','-t','latex'],json.dumps(ast,ensure_ascii=False))
def latex_escape(s):
    maps={'\\':r'\textbackslash{}','&':r'\&','%':r'\%','$':r'\$','#':r'\#','_':r'\_','{':r'\{','}':r'\}','~':r'\textasciitilde{}','^':r'\textasciicircum{}'}
    return ''.join(maps.get(c,c) for c in s)

def compact_layout(blocks,api,report,spec,assets=None):
    """Render by content role; keep every source node and original figure order."""
    def raw(tex): return {'t':'RawBlock','c':['latex',tex]}
    def tex(bs): return ast_to_latex({'pandoc-api-version':api,'meta':{},'blocks':bs}).strip()
    def node_text(x):
        if isinstance(x,dict):
            if x.get('t')=='Str': return x['c']
            return ' '.join(node_text(v) for v in x.values())
        if isinstance(x,list): return ' '.join(node_text(v) for v in x)
        return ''
    def cn(b): return bool(re.search(r'[\u4e00-\u9fff]',node_text(b)))
    def styled(b,size,leading,gap=6):
        return raw(r'\begingroup\fontsize{'+str(size)+'}{'+str(leading)+r'}\selectfont\setlength{\parskip}{0pt}'+'\n'+tex([b])+r'\par\endgroup\addvspace{'+str(gap)+'pt}\n')
    def display(b):
        return b.get('t') in ('Para','Plain') and any(n.get('t')=='Math' and n['c'][0]['t']=='DisplayMath' for n in b['c'])
    def panel_label(b): return bool(re.fullmatch(r'\([A-Za-z]\)',block_text(b).strip()))
    def heading_key(b): return re.sub(r'^\d+(?:\.\d+)*\.?\s*','',block_text(b)).lower()
    config=json.loads(((assets or ASSETS)/'figure-layouts.json').read_text())
    settings=config.get('documents',{}).get(spec['doc_id'],{})
    out=[];i=0; mode=None
    report['layout_profile']=config['layout'];report['figure_layouts']=[];report['role_counts']={}
    def count(role): report['role_counts'][role]=report['role_counts'].get(role,0)+1
    def end_columns():
        nonlocal mode
        if mode: out.append(raw(r'\end{multicols}\endgroup'));mode=None
    while i<len(blocks):
        b=blocks[i];txt=block_text(b).strip()
        if b['t']=='Header':
            key=heading_key(b)
            if mode and (b['c'][0]==1 or re.match(r'(appendix|appendices|附录)\b',key)): end_columns()
            if not mode:out.append(raw(r'\FloatBarrier'))
            out.append(raw(r'\Needspace{60pt}'));out.append(b)
            if re.match(r'(references|bibliography|参考文献)\b',key):
                mode='references';out.append(raw(r'\begingroup\fontsize{8.5}{11}\selectfont\begin{multicols}{2}'))
            elif re.match(r'(nomenclature|notation|符号说明|变量表)\b',key):
                mode='nomenclature';out.append(raw(r'\begingroup\fontsize{9}{12}\selectfont\begin{multicols}{2}'))
            i+=1;continue
        if mode=='references':
            count('references')
            out.append(raw(r'\begingroup\fontsize{8.5}{11}\selectfont\hangindent=8pt\hangafter=1 '+tex([b])+r'\par\endgroup\addvspace{3pt}'))
            i+=1;continue
        if mode=='nomenclature':
            if b['t']=='Table':
                c=b['c'];rows=list(c[3][1])
                for body in c[4]:rows+=body[2]+body[3]
                rows+=c[5][1]
                simple=len(c[2])==2 and all(len(r[1])==2 and all(cell[2]==1 and cell[3]==1 for cell in r[1]) for r in rows)
                if simple:
                    for row in rows:
                        left,right=[tex(cell[4]).replace('\\\\\n',r'\newline ') for cell in row[1]]
                        out.append(raw(r'\noindent\begin{tabular}{@{}p{15mm}@{\hspace{2mm}}p{\dimexpr\linewidth-17mm\relax}@{}}'+left+' & '+right+r'\end{tabular}\par\addvspace{2pt}'))
                        count('nomenclature_entries')
                else:
                    out.append(raw(r'\end{multicols}'));out.append(b);out.append(raw(r'\begin{multicols}{2}'))
                    report.setdefault('wide_nomenclature_tables',0);report['wide_nomenclature_tables']+=1
            else:
                if txt and not txt.startswith('译文：'):out.append(raw(r'\Needspace{45pt}'))
                out.append(styled(b,9,12,3))
            i+=1;continue
        # A group is consecutive panels (and literal labels), terminated by
        # exactly one numbered caption. Unrelated figures are never combined.
        if is_image_para(b) or (b.get('_lib_print_figure_label') and i+1<len(blocks) and is_image_para(blocks[i+1])):
            panels=[];labels=[];intro=None;j=i
            if b.get('_lib_print_figure_label') and not panel_label(b):intro=b;j+=1
            label=None
            while j<len(blocks):
                x=blocks[j]
                if panel_label(x):label=block_text(x);j+=1;continue
                if is_image_para(x):panels.append(x);labels.append(label);label=None;j+=1;continue
                break
            caps=[];number=None
            if j<len(blocks):
                match=re.match(r'^(?:Fig\.?|Figure|图)\s*([A-Za-z]?\d+)',block_text(blocks[j]),re.I)
                if match:
                    number=match.group(1);caps.append(blocks[j]);j+=1
                    if j<len(blocks) and block_text(blocks[j]).startswith('译文：'):caps.append(blocks[j]);j+=1
            if not number and len(panels)>1:
                raise PrintError('连续图片缺少可识别图注，不能推测图组关系')
            n=len(panels);cfg=settings.get(number,{})
            # Omit detached OCR labels only when visual review confirms that
            # the same label is already present inside the corresponding image.
            embedded_labels=cfg.get('embedded_panel_labels',[])
            labels=[None if index+1 in embedded_labels else label for index,label in enumerate(labels)]
            width=min(164,float(cfg.get('width_mm',164 if n>1 else (90 if number else 60))))
            columns=int(cfg.get('columns',2 if n>1 else 1))
            if columns<1 or columns>n:raise PrintError('图组列数无效')
            cell=(width-4*(columns-1))/columns
            lines=[r'\begin{figure}[!htbp]',r'\centering']
            if intro:lines.append(r'{\raggedright\fontsize{12.3}{19}\selectfont\bfseries '+tex([intro])+r'\par}\vspace{4pt}')
            for k,panel in enumerate(panels):
                if k and k%columns==0:lines.append(r'\par\vspace{3mm}')
                elif k:lines.append(r'\hspace{4mm}%')
                path=panel['c'][0]['c'][2][0]
                lines.append(r'\begin{minipage}[t]{'+str(cell)+r'mm}\vspace{0pt}\centering')
                if labels[k]:lines.append(r'{\raggedright\fontsize{9}{11}\selectfont '+latex_escape(labels[k])+r'\par}')
                lines.append(r'\includegraphics[width=\linewidth,keepaspectratio]{'+path+'}')
                lines.append(r'\end{minipage}%')
            if caps:lines.append(r'\par\vspace{4pt}')
            for cap in caps:
                size,leading=(9.5,13) if cn(cap) else (8.5,11)
                lines.append(r'{\fontsize{'+str(size)+'}{'+str(leading)+r'}\selectfont\setlength{\parskip}{0pt} '+tex([cap])+r'\par}\vspace{2pt}')
            lines.append(r'\end{figure}')
            out.append(raw('\n'.join(lines)))
            report['figure_layouts'].append({'number':number,'panels':n,'columns':columns,'width_mm':width,'panel_width_mm':cell,'labels':labels,'images':[Path(x['c'][0]['c'][2][0]).name for x in panels],'reason':cfg.get('reason','Initial automatic size; visual review required')})
            i=j;continue
        if display(b):out.append(styled(b,11.5,19,6));count('display_math')
        elif b['t'] in ('Para','Plain','OrderedList','BulletList','BlockQuote'):
            if txt and not txt.startswith('译文：') and len(txt)<=160:
                j=i+1
                if j<len(blocks) and block_text(blocks[j]).startswith('译文：'):j+=1
                if j<len(blocks) and blocks[j]['t']=='Table':out.append(raw(r'\Needspace{85pt}'))
            chinese=cn(b);nextcn=i+1<len(blocks) and block_text(blocks[i+1]).startswith('译文：')
            out.append(styled(b,11.5 if chinese else 10,19 if chinese else 13,3 if not chinese and nextcn else 6))
            count('chinese' if chinese else 'english')
        else:out.append(b)
        i+=1
    end_columns();out.append(raw(r'\FloatBarrier'))
    return out

def prepare_document(vault,spec,work,assets=None):
    assets=assets or ASSETS
    vault=Path(vault).resolve()
    report={'hidden_ocr_blocks':0,'tables':0,'images':0,'math_blocks':0,'inline_math':0,'translation_issues':[],'heading_changes':[]}
    allblocks=[]; api=None; print_title=spec['title']
    for si,rel in enumerate(spec['source_paths']):
        ast=parse_source(vault,vault/rel,report); api=ast['pandoc-api-version']; blocks=ast['blocks']
        report['translation_issues']+=translation_issues(blocks,spec['doc_type']!='paper')
        if si==0 and blocks and blocks[0]['t']=='Header' and (spec['scope']=='全文' or blocks[0]['c'][0]==1):
            print_title=block_text(blocks[0]); blocks=blocks[1:]
            # Only exact repeated title headings are dropped, never prose.
            blocks=[b for b in blocks if not (b['t']=='Header' and block_text(b)==print_title)]
        upper_style=sum(1 for b in blocks if b['t']=='Header' and re.sub(r'[^A-Za-z]','',block_text(b).split(' / ')[0]).isupper())>=3
        for b in blocks:
            if b['t']=='Header':
                original=b['c'][0]; title=block_text(b)
                numeric=re.match(r'^(\d+(?:\.\d+)*)\.?\s+',title)
                level=min(3,len(numeric.group(1).split('.'))) if numeric else min(3,original)
                english=re.sub(r'[^A-Za-z]','',title.split(' / ')[0])
                if not numeric and upper_style and spec['doc_type']=='paper' and original==1 and english and not english.isupper(): level=2
                b['c'][0]=level
                if original!=level: report['heading_changes'].append({'title':title,'from':original,'to':level})
        if si: allblocks.append({'t':'RawBlock','c':['latex',r'\FloatBarrier']})
        allblocks.extend(blocks)
    if report['translation_issues']:
        save_json(work/'quality-report.json',report)
        raise PrintError(f'发现 {len(report["translation_issues"])} 个可能未翻译段落；见 {work/"quality-report.json"}')
    if (assets/'figure-layouts.json').exists():
        grouped=compact_layout(allblocks,api,report,spec,assets)
        doc={'pandoc-api-version':api,'meta':{},'blocks':grouped}
        save_json(work/'document.json',doc);save_json(work/'quality-report.json',report)
        return doc,print_title,report
    # Group each image with its source caption + paired translation.
    grouped=[]; i=0; keep_until=-1
    while i<len(allblocks):
        b=allblocks[i]
        if i>keep_until and (b['t']=='Header' or (b['t'] in ('Para','Plain') and 0<len(block_text(b))<=90 and not block_text(b).startswith('译文：'))):
            following=[];j=i+1
            while j<len(allblocks) and len(following)<3 and allblocks[j]['t'] in ('Para','Plain') and 0<len(block_text(allblocks[j]))<=160:
                following.append(allblocks[j]);j+=1
            if j<len(allblocks) and allblocks[j]['t']=='Table':
                # Reserve room for the heading, short category/translation,
                # and the first table row; the long table remains breakable.
                grouped.append({'t':'RawBlock','c':['latex',r'\Needspace{10\baselineskip}']})
                report.setdefault('kept_table_intros',[]).append(block_text(b));keep_until=j
        figure_label=None
        if b.get('_lib_print_figure_label') and i+1<len(allblocks) and is_image_para(allblocks[i+1]):
            figure_label={'t':'Para','c':b['c']};i+=1;b=allblocks[i]
        if is_image_para(b):
            group=[b]; j=i+1
            if j<len(allblocks) and re.match(r'^(Fig\.?|Figure|图)\s*\d',block_text(allblocks[j]),re.I):
                group.append(allblocks[j]); j+=1
                if j<len(allblocks) and block_text(allblocks[j]).startswith('译文：'): group.append(allblocks[j]);j+=1
            img=b['c'][0]; path=img['c'][2][0]
            from PIL import Image
            with Image.open(path) as im: image_width=im.width
            width=f'{min(1.0,image_width/600):.4f}'
            fig=r'\begin{figure}[H]'+'\n'
            if figure_label:
                fig+=r'{\raggedright\fontsize{12.3}{19}\selectfont\bfseries '+ast_to_latex({'pandoc-api-version':api,'meta':{},'blocks':[figure_label]})+r'\par}\vspace{6pt}'+'\n'
                report.setdefault('kept_figure_labels',[]).append(block_text(figure_label))
            fig+=r'\centering'+'\n'+r'\includegraphics[width='+width+r'\linewidth,height=0.55\textheight,keepaspectratio]{'+path+'}\n'
            if len(group)>1:
                fig+='\\par\\vspace{5pt}{\\fontsize{10}{15}\\selectfont\n'+ast_to_latex({'pandoc-api-version':api,'meta':{},'blocks':group[1:]})+'\n}\n'
            fig+=r'\end{figure}'
            grouped.append({'t':'RawBlock','c':['latex',fig]}); i=j; continue
        grouped.append(b); i+=1
    doc={'pandoc-api-version':api,'meta':{},'blocks':grouped}
    save_json(work/'document.json',doc); save_json(work/'quality-report.json',report)
    return doc,print_title,report

def pdf_check(path):
    from pypdf import PdfReader
    r=PdfReader(path)
    if not r.pages: raise PrintError('候选 PDF 没有页面')
    for page in r.pages:
        if abs(float(page.mediabox.width)-595.276)>2 or abs(float(page.mediabox.height)-841.89)>2:
            raise PrintError('候选 PDF 页面不是 A4 竖版')
    return len(r.pages)

def build(vault,rc_path,work_dir=None,allow_unselected=False):
    vault=Path(vault).resolve()
    spec=doc_spec(vault,rc_path,allow_unselected); fp=fingerprint(vault,spec); man=load_manifest(vault)
    state,latest=current_state(vault,spec,fp,man)
    if state in ('待打印','已打印'):
        return {'result':'unchanged','state':state,'pdf_path':latest['pdf_path'],'doc_id':spec['doc_id']}
    work=Path(work_dir).resolve() if work_dir else Path(tempfile.mkdtemp(prefix='lib-print-'))
    if work.is_relative_to(vault): raise PrintError('候选构建目录应位于正式库之外')
    work.mkdir(parents=True,exist_ok=True)
    if (work/'build.json').exists(): raise PrintError('构建目录已有 build.json；请为新候选指定空目录')
    snapshot_root=work/'input_snapshot';snapshot_root.mkdir()
    for rel,digest in fp['source_hashes'].items():
        src=safe_inside(vault,rel);target=snapshot_root/rel;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,target)
        if sha_file(target)!=digest: raise PrintError('来源在快照复制期间变化，需重新构建')
    assets_snapshot=work/'assets_snapshot';shutil.copytree(ASSETS,assets_snapshot)
    assets_hash=template_hash(assets_snapshot,spec['doc_id'])
    if assets_hash!=fp['template_hash']: raise PrintError('模板在快照复制期间变化')
    doc,title,report=prepare_document(snapshot_root,spec,work,assets_snapshot)
    # Prevent Markdown syntax in titles from becoming raw TeX.
    title_ast=json.loads(run(['pandoc','-f','markdown','-t','json'],title))
    title_inlines=title_ast['blocks'][0].get('c',[]) if title_ast['blocks'] else [{'t':'Str','c':title}]
    doc['meta']={'title':{'t':'MetaInlines','c':title_inlines},'author':{'t':'MetaString','c':''},'date':{'t':'MetaString','c':''},'lang':{'t':'MetaString','c':'zh-CN'}}
    save_json(work/'document.json',doc)
    tex=run(['pandoc',str(work/'document.json'),'-f','json','-t','latex','-s','--pdf-engine=xelatex','--include-in-header',str(assets_snapshot/'header.tex'),'-V','documentclass=article','-V','classoption=twoside','-V','fontsize=11pt','-V','mainfont=Times New Roman','-V','CJKmainfont=Songti SC','-V','mathfont=latinmodern-math.otf','-V','geometry=a4paper,inner=80pt,outer=49pt,top=58pt,bottom=57pt','-V','colorlinks=false','--top-level-division=section'])
    atomic_bytes(work/'document.tex',tex.encode())
    logs=[]
    for _ in range(2):
        p=subprocess.run(['xelatex','-no-shell-escape','-interaction=nonstopmode','-halt-on-error','-file-line-error','-output-directory',str(work),str(work/'document.tex')],cwd=work,capture_output=True,text=True)
        logs.append(p.stdout+'\n'+p.stderr)
        if p.returncode:
            atomic_bytes(work/'build-console.log','\n'.join(logs).encode())
            raise PrintError(f'XeLaTeX 编译失败，见 {work/"build-console.log"}:\n{p.stdout[-2500:]}')
    atomic_bytes(work/'build-console.log','\n'.join(logs).encode())
    full_log=(work/'document.log').read_text(errors='replace')
    missing=re.findall(r'Missing character:.*',full_log)
    oversized_floats=re.findall(r'LaTeX Warning: Float too large for page.*',full_log)
    report['oversized_floats']=oversized_floats
    if oversized_floats:
        save_json(work/'quality-report.json',report)
        raise PrintError(f'图组超出整页高度，需调整，见 {work/"quality-report.json"}')
    overfull=re.findall(r'Overfull \\[hv]box \(([^)]+)\).*',full_log)
    report['missing_glyphs']=missing; report['overfull_boxes']=overfull
    if missing: raise PrintError(f'发现缺字，见 {work/"document.log"}')
    pages=pdf_check(work/'document.pdf')
    report['raw_math_leaks']=pdf_math_leaks(work/'document.pdf')
    if report['raw_math_leaks'] and spec['doc_type']=='paper':
        save_json(work/'quality-report.json',report)
        raise PrintError(f'候选PDF发现裸LaTeX数学文本，需核查 {work/"quality-report.json"}')
    end_spec=doc_spec(vault,rc_path,allow_unselected)
    if end_spec!=spec or fingerprint(vault,end_spec)['input_hash']!=fp['input_hash']:
        raise PrintError('来源、选章或模板在构建期间变化；候选不会被发布')
    descriptor={'schema_version':1,'vault':str(vault),'selection':'named' if allow_unselected else 'queue',**spec,**fp,'build_dir':str(work),'candidate_pdf':str(work/'document.pdf'),'pdf_sha256':sha_file(work/'document.pdf'),'pages':pages,'created_at':now(),'quality_report':str(work/'quality-report.json'),'visual_review_required':True}
    report['pages']=pages;save_json(work/'quality-report.json',report); save_json(work/'build.json',descriptor)
    return {'result':'candidate','build':str(work/'build.json'),'pdf':str(work/'document.pdf'),'quality_report':str(work/'quality-report.json'),'pages':pages,'overfull_boxes':overfull}

def safe_filename(s,maxlen=140):
    s=unicodedata.normalize('NFC',s)
    s=re.sub(r'[\\/:*?"<>|\x00-\x1f]',' ',s);s=re.sub(r'\s+',' ',s).strip(' .')
    s=s[:maxlen].rstrip()
    while len(s.encode('utf-8'))>maxlen: s=s[:-1]
    return s or 'Untitled'

def rc_section(vault,manifest,rc_rel,expected_paths=()):
    vault=Path(vault).resolve()
    docs=[d for d in manifest['documents'].values() if d['rc_path']==rc_rel]
    lines=[START,'## 打印精读','']
    for d in sorted(docs,key=lambda x:x['scope']):
        for v in reversed(d['versions']):
            p=Path(v['pdf_path']); state='未打印' if p.parent==UNPRINTED else '已打印'
            label=f'{d["scope"]} · v{v["version"]:02d} · {state}'
            if p.as_posix() not in expected_paths and not (vault/p).is_file(): label+=' · 文件缺失'
            lines.append(f'- [[{p.as_posix()}|{label}]]')
    lines+=['',END]
    return '\n'.join(lines)

def update_rc_text(text,section):
    if START in text or END in text:
        if text.count(START)!=1 or text.count(END)!=1 or text.index(START)>text.index(END): raise PrintError('RC 的打印自动区段标记异常')
        return text[:text.index(START)]+section+text[text.index(END)+len(END):]
    return text.rstrip()+'\n\n'+section+'\n'

def move_noreplace(src,dst):
    """No target overwrite, including a competing writer after preflight.

    PDF sources and destinations must share a filesystem. The journal can
    recover a crash between link() and unlink(), when both names exist.
    """
    src,dst=Path(src),Path(dst)
    dst.parent.mkdir(parents=True,exist_ok=True)
    os.link(src,dst)
    try: src.unlink()
    except BaseException:
        # Leave the linked pair for transaction recovery; never remove src.
        raise


def journal_transaction(vault,files,moves,kind,expected_hashes=None):
    """Journal before mutation; preimage hashes protect concurrent RC edits."""
    vault=Path(vault).resolve();expected_hashes=expected_hashes or {}
    txid=dt.datetime.now().strftime('%Y%m%dT%H%M%S')+'-'+os.urandom(4).hex()
    root=vault/'98 Logs/Print/transactions'/txid; root.mkdir(parents=True)
    journal={'id':txid,'kind':kind,'state':'prepared','created_at':now(),'files':[],'moves':[]}
    for idx,(path,content) in enumerate(files.items()):
        target=safe_inside(vault,path);rel=target.relative_to(vault).as_posix()
        before=target.read_bytes() if target.exists() else None
        before_hash=sha_bytes(before) if before is not None else None
        if rel in expected_hashes and before_hash!=expected_hashes[rel]:
            raise PrintError(f'文件在准备提交时已被改动，停止覆盖: {rel}')
        backup=root/f'{idx:03d}.bak'
        if before is not None: atomic_bytes(backup,before)
        journal['files'].append({'path':rel,'existed':before is not None,'backup':backup.relative_to(vault).as_posix() if before is not None else None,'before_hash':before_hash,'after_hash':sha_bytes(content)})
    for src,dst in moves:
        src=safe_inside(vault,src);dst=safe_inside(vault,dst)
        if not src.is_file(): raise PrintError(f'移动来源不存在: {src}')
        if dst.exists(): raise PrintError(f'目标已存在，不会覆盖: {dst}')
        journal['moves'].append({'src':src.relative_to(vault).as_posix(),'dst':dst.relative_to(vault).as_posix(),'sha256':sha_file(src)})
    jp=root/'journal.json';save_json(jp,journal)
    try:
        for item in journal['files']:
            target=vault/item['path'];actual=sha_file(target) if target.exists() else None
            if actual!=item['before_hash']: raise PrintError(f'事务开始前文件已变化: {item["path"]}')
        for item in journal['moves']:
            move_noreplace(vault/item['src'],vault/item['dst'])
        for item in journal['files']:
            target=vault/item['path'];actual=sha_file(target) if target.exists() else None
            if actual!=item['before_hash']: raise PrintError(f'提交时文件已变化: {item["path"]}')
            content=next(v for k,v in files.items() if safe_inside(vault,k)==target)
            atomic_bytes(target,content)
        journal['state']='committed';journal['committed_at']=now();save_json(jp,journal)
    except BaseException as original:
        try: recover(vault,jp,internal=True)
        except BaseException as recovery_error:
            raise PrintError(f'事务中止，自动恢复未执行或未完成，请检查 journal {jp}: {recovery_error}') from original
        raise
    return str(jp)


def recover(vault,journal_path,internal=False):
    vault=Path(vault).resolve();jp=safe_inside(vault,journal_path)
    if not jp.is_relative_to(vault/'98 Logs/Print/transactions'): raise PrintError('恢复日志不在打印事务目录')
    j=json.loads(jp.read_text())
    if j['state']=='committed' and not internal: raise PrintError('已提交操作不自动回滚；请先人工核查备份')
    if j['state']=='rolled_back': return {'result':'already_rolled_back'}
    restores=[];undo_moves=[]
    # Complete preflight before touching any PDF or RC/manifest. An old journal
    # cannot overwrite later manual edits or tampered backups.
    for item in j['files']:
        target=safe_inside(vault,item['path'])
        if 'before_hash' not in item or 'after_hash' not in item: raise PrintError('旧恢复日志缺少前后校验值，需人工核查')
        actual=sha_file(target) if target.exists() else None
        allowed={item['before_hash'],item['after_hash']}
        if actual not in allowed: raise PrintError(f'文件在事务后已被改动，恢复不覆盖: {item["path"]}')
        before=None
        if item['existed']:
            backup=safe_inside(vault,item['backup'])
            if not backup.is_relative_to(jp.parent): raise PrintError('备份不在该事务目录')
            before=backup.read_bytes()
            if sha_bytes(before)!=item['before_hash']: raise PrintError('事务备份校验失败')
        restores.append((target,before,actual))
    for item in j['moves']:
        src=safe_inside(vault,item['src']);dst=safe_inside(vault,item['dst'])
        se,de=src.exists(),dst.exists()
        if not se and not de: raise PrintError('事务移动的源与目标均缺失')
        if se and sha_file(src)!=item['sha256']: raise PrintError('恢复来源已改变，停止回滚')
        if de and sha_file(dst)!=item['sha256']: raise PrintError('恢复目标已改变，停止回滚')
        if se and de and not os.path.samefile(src,dst): raise PrintError('源与目标是独立文件，不能视为未完成的硬链接移动')
        undo_moves.append((src,dst,se,de))
    for src,dst,se,de in reversed(undo_moves):
        if de:
            if se: dst.unlink()  # link() completed, unlink(src) did not
            else: move_noreplace(dst,src)
    for target,before,observed in reversed(restores):
        actual=sha_file(target) if target.exists() else None
        if actual!=observed: raise PrintError('恢复过程中出现外部修改，停止覆盖')
        if before is None: target.unlink(missing_ok=True)
        else: atomic_bytes(target,before)
    j['state']='rolled_back';j['rolled_back_at']=now();save_json(jp,j)
    return {'result':'rolled_back','journal':str(jp)}


def publish(vault,descriptor,verified):
    vault=Path(vault).resolve()
    if not verified.strip(): raise PrintError('必须记录具体视觉及内容核验说明')
    buildpath=Path(descriptor).resolve();b=json.loads(buildpath.read_text())
    if Path(b['vault']).resolve()!=vault: raise PrintError('候选构建所属库不匹配')
    candidate=Path(b['candidate_pdf']).resolve()
    if candidate.is_relative_to(vault): raise PrintError('候选文件应在正式库外')
    if not candidate.is_file() or sha_file(candidate)!=b['pdf_sha256']: raise PrintError('候选 PDF 已缺失或发生变化')
    pdf_check(candidate)
    with vault_lock(vault):
        rc=safe_inside(vault,b['rc_path']);rc_before=rc.read_bytes()
        spec=doc_spec(vault,b['rc_path'],b.get('selection')=='named')
        if spec['doc_id']!=b['doc_id'] or spec['doc_type']!=b['doc_type']: raise PrintError('RC 选章范围已变化，需重新构建')
        fp=fingerprint(vault,spec)
        if fp['input_hash']!=b['input_hash']: raise PrintError('来源或模板在构建后变化，需重新构建')
        if sha_file(rc)!=sha_bytes(rc_before): raise PrintError('RC 在发布准备期间变化')
        manifest_before=(vault/MANIFEST).read_bytes() if (vault/MANIFEST).exists() else None
        man=json.loads(manifest_before) if manifest_before else {'schema_version':SCHEMA_VERSION,'documents':{}}
        state,latest=current_state(vault,spec,fp,man)
        if state in ('待打印','已打印'): return {'result':'unchanged','pdf_path':latest['pdf_path']}
        doc=man['documents'].setdefault(spec['doc_id'],{**spec,'versions':[]})
        ver=max([v['version'] for v in doc['versions']]+[0])+1
        suffix='' if spec['scope']=='全文' else ' - '+safe_filename(spec['scope'],35)
        title=safe_filename(spec['title'],130)
        # Every filename includes the stable document/scope short ID to avoid
        # collisions even when different RCs have exactly the same title.
        filename=f'PRINT - {title}{suffix} - {spec["doc_id"][:6]} - v{ver:02d}.pdf'
        target=UNPRINTED/filename
        if (vault/target).exists(): raise PrintError('目标版本文件已存在，需核查 manifest')
        version={'version':ver,'pdf_path':target.as_posix(),**fp,'pdf_sha256':b['pdf_sha256'],'created_at':b['created_at'],'published_at':now(),'printed_at':None,'pages':b['pages'],'review':verified}
        doc['versions'].append(version)
        newrc=update_rc_text(rc_before.decode(),rc_section(vault,man,spec['rc_path'],{target.as_posix()}))
        # Copy candidate to transaction staging: candidate remains available to review.
        staged=vault/'98 Logs/Print/staging'/('publish-'+os.urandom(4).hex()+'.pdf')
        staged.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(candidate,staged)
        if sha_file(staged)!=b['pdf_sha256']: raise PrintError('发布暂存副本校验失败')
        tx=journal_transaction(vault,{MANIFEST:json_bytes(man),spec['rc_path']:newrc.encode()},[(staged,target)],'publish',
            {MANIFEST.as_posix():sha_bytes(manifest_before) if manifest_before else None,spec['rc_path']:sha_bytes(rc_before)})
    return {'result':'published','pdf_path':target.as_posix(),'version':ver,'journal':tx}

def snapshot(vault,out):
    vault=Path(vault).resolve()
    man=load_manifest(vault);known={v['pdf_path']:d for d in man['documents'].values() for v in d['versions']}
    entries=[]
    for p in sorted((vault/UNPRINTED).glob('*.pdf')):
        rel=p.relative_to(vault).as_posix()
        if rel not in known: raise PrintError(f'未打印目录含未登记文件，需先核查: {p.name}')
        entries.append({'pdf_path':rel,'sha256':sha_file(p),'rc_path':known[rel]['rc_path']})
    snap={'schema_version':1,'vault':str(vault),'created_at':now(),'files':entries}
    save_json(out,snap);return snap

def confirm_printed(vault,snapshot_path,confirmed,selected=None):
    vault=Path(vault).resolve()
    if not confirmed: raise PrintError('只有用户明确确认实际打印后才可执行 --confirmed')
    snap=json.loads(Path(snapshot_path).read_text())
    if Path(snap.get('vault','')).resolve()!=vault: raise PrintError('打印清单所属库不匹配')
    entries=snap['files']
    if selected:
        select=set(selected); entries=[e for e in entries if e['pdf_path'] in select or Path(e['pdf_path']).name in select]
        matched={e['pdf_path'] for e in entries}|{Path(e['pdf_path']).name for e in entries}
        if not select<=matched: raise PrintError('指定文件不在这份已确认清单中')
    if not entries: return {'result':'nothing_to_move','moved':[]}
    with vault_lock(vault):
        manifest_before=(vault/MANIFEST).read_bytes() if (vault/MANIFEST).exists() else None
        man=json.loads(manifest_before) if manifest_before else {'schema_version':SCHEMA_VERSION,'documents':{}}
        expected={MANIFEST.as_posix():sha_bytes(manifest_before) if manifest_before else None}
        known={v['pdf_path']:(d,v) for d in man['documents'].values() for v in d['versions']}
        moves=[];map_paths={};affected=set()
        for e in entries:
            old=Path(e['pdf_path'])
            if old.parent!=UNPRINTED: raise PrintError('清单包含未打印目录之外的文件')
            src=safe_inside(vault,old);target=PRINT_ROOT/old.name
            if not src.exists():
                # Repeating the same confirmation is an idempotent no-op if
                # the same file is already at the confirmed destination.
                if (vault/target).exists() and sha_file(vault/target)==e['sha256'] and target.as_posix() in known: continue
                raise PrintError(f'清单文件已缺失: {old.name}')
            if sha_file(src)!=e['sha256']: raise PrintError(f'清单文件已更新，不移动: {old.name}')
            if old.as_posix() not in known: raise PrintError(f'文件没有制作记录: {old.name}')
            d,v=known[old.as_posix()]
            if v['pdf_sha256']!=e['sha256']: raise PrintError('清单与制作记录校验值不一致')
            if (vault/target).exists(): raise PrintError(f'已打印目录已有同名文件，不覆盖: {old.name}')
            moves.append((src,target));map_paths[old.as_posix()]=target.as_posix();affected.add(d['rc_path'])
            v['pdf_path']=target.as_posix();v['printed_at']=now()
        if not moves: return {'result':'already_confirmed','moved':[]}
        files={MANIFEST:json_bytes(man)}
        # Update all RC wikilinks referencing moved artifacts, including manual
        # links outside the owned section, while leaving unrelated text intact.
        for rc in (vault/'01 Sources').glob('**/RC - *.md'):
            rel=rc.relative_to(vault).as_posix();text=rc.read_text();new=text
            for old,target in map_paths.items():
                new=re.sub(r'\[\['+re.escape(old)+r'(?=[|\]#])','[['+target,new)
            if rel in affected: new=update_rc_text(new,rc_section(vault,man,rel,set(map_paths.values())))
            if new!=text:
                files[rel]=new.encode();expected[rel]=sha_bytes(text.encode())
        tx=journal_transaction(vault,files,moves,'confirm-printed',expected)
    return {'result':'confirmed','moved':list(map_paths.values()),'journal':tx}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--vault',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('queue')
    b=sub.add_parser('build');b.add_argument('--rc',required=True);b.add_argument('--work-dir');b.add_argument('--allow-unselected',action='store_true')
    pub=sub.add_parser('publish');pub.add_argument('--build',required=True);pub.add_argument('--verified',required=True)
    s=sub.add_parser('snapshot');s.add_argument('--out',required=True)
    c=sub.add_parser('confirm-printed');c.add_argument('--snapshot',required=True);c.add_argument('--confirmed',action='store_true');c.add_argument('--file',action='append')
    r=sub.add_parser('recover');r.add_argument('--journal',required=True)
    args=p.parse_args(argv)
    try:
        vault=check_vault(args.vault)
        if args.command=='queue': result=queue(vault)
        elif args.command=='build': result=build(vault,args.rc,args.work_dir,args.allow_unselected)
        elif args.command=='publish': result=publish(vault,args.build,args.verified)
        elif args.command=='snapshot': result=snapshot(vault,args.out)
        elif args.command=='confirm-printed': result=confirm_printed(vault,args.snapshot,args.confirmed,args.file)
        else:
            with vault_lock(vault): result=recover(vault,args.journal)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (PrintError,OSError,ValueError,KeyError) as e:
        print(json.dumps({'error':str(e)},ensure_ascii=False),file=sys.stderr);return 2
if __name__=='__main__': raise SystemExit(main())
