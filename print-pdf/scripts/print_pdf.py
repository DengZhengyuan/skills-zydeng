#!/usr/bin/env python3
"""Build, inspect and publish faithful, print-ready text documents."""
from __future__ import annotations

import argparse
import calendar
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from urllib.parse import quote, unquote, urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo

SKILL = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = Path('/Users/zydeng/Library/Mobile Documents/com~apple~CloudDocs/Projects/EIT Work/打印资料')
READER = 'markdown+wikilinks_title_after_pipe+mark+tex_math_dollars-raw_tex-latex_macros-implicit_figures-smart-blank_before_header'
IMAGE_TYPES = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.tif', '.tiff', '.bmp', '.pdf'}


class PrintError(RuntimeError):
    pass


def run(command, text=None, cwd=None):
    result = subprocess.run(command, input=text, text=True, capture_output=True, cwd=cwd)
    if result.returncode:
        raise PrintError(f'{Path(command[0]).name} failed\n{result.stderr[-2500:]}\n{result.stdout[-2500:]}')
    return result.stdout


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def raw(text):
    return {'t': 'RawBlock', 'c': ['latex', text]}


def words(text):
    return [{'t': 'Str', 'c': text}]


def paragraph(text):
    return {'t': 'Para', 'c': words(text)}


def plain(value):
    if isinstance(value, list):
        return ''.join(plain(item) for item in value)
    if not isinstance(value, dict):
        return ''
    kind, content = value.get('t'), value.get('c')
    if kind == 'Str':
        return content
    if kind in {'Space', 'SoftBreak', 'LineBreak'}:
        return ' '
    if kind in {'Code', 'Math'}:
        return content[-1]
    if kind in {'Link', 'Image', 'Span'}:
        return plain(content[1])
    if kind == 'Header':
        return plain(content[2])
    return plain(content)


def normalize(text):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', text)).replace('\u00ad', '')


def latex_inlines(inlines, api):
    document = {'pandoc-api-version': api, 'meta': {}, 'blocks': [{'t': 'Plain', 'c': inlines}]}
    return run(['pandoc', '-f', 'json', '-t', 'latex'], json.dumps(document)).strip()


def find_vault(path):
    for parent in [path.parent, *path.parents]:
        if (parent / '.obsidian').is_dir():
            return parent
    return None


def strip_comments(text):
    """Whichever opens first owns its contents, including nested code or %% signs."""
    code = (r'^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?^ {0,3}(?P=fence)[`~]*[ \t]*$'
            r'|(?:\A|^[ \t]*\n)(?: {4}| {0,3}\t)[^\n]*(?:\n(?: {4}| {0,3}\t)[^\n]*)*'
            r'|(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)')
    tokens = re.compile(code + r'|(?P<comment>%%|<!--)', re.M | re.S)

    pieces, start = [], 0
    while match := tokens.search(text, start):
        pieces.append(text[start:match.start()])
        start = match.end()
        if not match['comment']:
            pieces.append(match.group())
            continue
        close = '%%' if match['comment'] == '%%' else '-->'
        end = text.find(close, start)
        if end < 0:
            line = text.count('\n', 0, match.start()) + 1
            raise PrintError(f'第 {line} 行的 {match["comment"]} 注释没有闭合，请检查原文')
        start = end + len(close)
    pieces.append(text[start:])

    # First remove comments, then wrap whole tables. An intervening HTML
    # comment must not split a row into two incomplete table fragments.
    def protect_table(match):
        if match['table']:
            return '\n\n`````{=html}\n' + match.group() + '\n`````\n\n'
        return match.group()

    return re.sub(code + r'|(?P<table>(?i:<table\b[^>]*>.*?</table>))',
                  protect_table, ''.join(pieces), flags=re.M | re.S)


def table_widths(table):
    # Adapted from lib-print's established Pandoc table width calculation.
    content = table['c']
    weights = [8.0] * len(content[2])
    rows = list(content[3][1]) + list(content[5][1])
    for body in content[4]:
        rows.extend(body[2] + body[3])
    for row in rows:
        column = 0
        for cell in row[1]:
            span = cell[3]
            weight = min(60, max(6, len(plain(cell[4])) ** 0.70)) / max(span, 1)
            for index in range(column, min(column + span, len(weights))):
                weights[index] = max(weights[index], weight)
            column += span
    total = sum(weights)
    content[2] = [[column[0], {'t': 'ColWidth', 'c': weights[index] / total}]
                  for index, column in enumerate(content[2])]
    return table


def inline_html(inlines):
    styles = {'sub': 'Subscript', 'sup': 'Superscript', 'b': 'Strong', 'strong': 'Strong',
              'i': 'Emph', 'em': 'Emph', 'u': 'Underline', 's': 'Strikeout', 'del': 'Strikeout'}
    result, stack = [], []
    for node in inlines:
        tag = None
        if isinstance(node, dict) and node.get('t') == 'RawInline' and node['c'][0] == 'html':
            tag = re.fullmatch(r'<(/?)(\w+)\s*>', node['c'][1], re.I)
        if tag and tag.group(2).lower() in styles:
            name = tag.group(2).lower()
            if not tag.group(1):
                stack.append((name, result))
                result = []
            else:
                if not stack or stack[-1][0] != name:
                    raise PrintError(f'行内 HTML 标签未配对 {node["c"][1]}')
                _, parent = stack.pop()
                parent.append({'t': styles[name], 'c': result})
                result = parent
        else:
            result.append(node)
    if stack:
        raise PrintError(f'行内 HTML 标签未闭合 {stack[-1][0]}')
    return result


def normalize_table_html(fragment):
    from lxml import html
    table = html.fromstring(fragment)
    if table.xpath('.//table'):
        raise PrintError('嵌套表格需要先整理为可核验的平面表格')
    groups = table.xpath('./thead|./tbody|./tfoot')
    crossing = any(int(cell.get('rowspan', '1')) > len(group) - index
                   for group in groups for index, row in enumerate(group)
                   for cell in row if cell.tag in {'td', 'th'})
    if crossing:
        rows = table.xpath('./tr|./thead/tr|./tbody/tr|./tfoot/tr')
        replacement = html.Element('table')
        body = html.Element('tbody')
        replacement.append(body)
        for row in rows:
            for cell in row:
                if cell.tag == 'th':
                    cell.tag = 'td'
            body.append(row)
        table = replacement
    return html.tostring(table, encoding='unicode', method='html')


def keep_figures_with_captions(blocks):
    result, index = [], 0
    while index < len(blocks):
        block = blocks[index]
        is_picture = (block['t'] in {'Para', 'Plain'} and len(block['c']) == 1
                      and block['c'][0]['t'] == 'Image')
        if is_picture:
            picture = block['c'][0]
            caption = None
            if index + 1 < len(blocks) and blocks[index + 1]['t'] in {'Para', 'Plain'}:
                following = blocks[index + 1]
                if re.match(r'^(?:图|Figure|Fig\.)\s*[A-Za-z]?\d', plain(following), re.I):
                    caption = following
                    index += 1
            if caption is None and picture['c'][1] and 'wikilink' not in picture['c'][0][1]:
                caption = {'t': 'Para', 'c': copy.deepcopy(picture['c'][1])}
            if caption:
                result.extend([raw('\\begin{minipage}{\\linewidth}\\centering'), block,
                               raw('\\par\\raggedright\\fontsize{9.5}{13}\\selectfont'), caption,
                               raw('\\end{minipage}\\par')])
            else:
                result.append(block)
        else:
            result.append(block)
        index += 1
    return result


def block_marker(block):
    if block['t'] in {'Para', 'Plain'} and block['c']:
        last = block['c'][-1]
        if last['t'] == 'Str' and re.fullmatch(r'\^[A-Za-z0-9-]+', last['c']):
            return last['c']
    return None


def remove_marker(block):
    block['c'].pop()
    while block['c'] and block['c'][-1]['t'] in {'Space', 'SoftBreak', 'LineBreak'}:
        block['c'].pop()


def block_matches(blocks, fragment, path=()):
    """Yield each definition once, keeping its enclosing quote or list item."""
    for index, block in enumerate(blocks):
        here = path + (index + 1,)
        if block_marker(block) == fragment:
            selected = copy.deepcopy(block)
            remove_marker(selected)
            if selected['c']:
                yield here, selected
            elif index:
                yield here, blocks[index - 1]
            continue
        kind, content = block['t'], block.get('c')
        if kind in {'BlockQuote', 'Div'}:
            children = content if kind == 'BlockQuote' else content[1]
            for position, selected in block_matches(children, fragment, here):
                wrapper = [selected] if kind == 'BlockQuote' else [content[0], [selected]]
                yield position, {'t': kind, 'c': wrapper}
        elif kind in {'BulletList', 'OrderedList'}:
            items = content if kind == 'BulletList' else content[1]
            for item_index, item in enumerate(items):
                for position, selected in block_matches(item, fragment, here + (item_index + 1,)):
                    wrapper = [[selected]]
                    if kind == 'OrderedList':
                        style = copy.deepcopy(content[0])
                        style[0] += item_index
                        wrapper = [style, wrapper]
                    yield position, {'t': kind, 'c': wrapper}


def block_anchors(blocks):
    result = []
    for block in blocks:
        if marker := block_marker(block):
            identifier = 'block-' + marker[1:]
            remove_marker(block)
            if not block['c'] and result:
                block = result.pop()
            block = {'t': 'Div', 'c': [[identifier, [], []], [block]]}
        result.append(block)
    return result


def iter_nodes(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from iter_nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from iter_nodes(item)


class DocumentBuilder:
    def __init__(self, work, vault=None, landscape_tables=False):
        self.work = Path(work)
        self.vault = Path(vault).resolve() if vault else None
        self.landscape_tables = landscape_tables
        self.inputs = {}
        self.references = []
        self.reference_numbers = {}
        self.api = None
        self.report = {'warnings': [], 'images': 0, 'tables': 0, 'math': 0,
                       'embeds': 0, 'contents_entries': [], 'documents': []}
        self.file_indexes = {}
        self.stack = []

    def remember(self, path):
        path = Path(path).resolve()
        digest = sha(path)
        previous = self.inputs.setdefault(str(path), digest)
        if previous != digest:
            raise PrintError(f'来源在构建期间变化，请重新构建 {path}')

    def resolve(self, target, source, required=False):
        target = unquote(target).split('#', 1)[0]
        if not target:
            return source
        vault = self.vault or find_vault(source)
        given = Path(target)
        candidates = [given] if given.is_absolute() else [source.parent / given]
        if vault and not given.is_absolute():
            candidates.append(vault / given)
        expanded = []
        for candidate in candidates:
            expanded.append(candidate)
            if candidate.suffix.lower() != '.md':
                expanded.append(Path(str(candidate) + '.md'))
        for candidate in expanded:
            if candidate.exists():
                return candidate.resolve()
        if vault:
            if vault not in self.file_indexes:
                index = {}
                for path in vault.rglob('*'):
                    if path.is_file() and not any(part.startswith('.') for part in path.relative_to(vault).parts):
                        index.setdefault(path.name, []).append(path)
                self.file_indexes[vault] = index
            matches = self.file_indexes[vault].get(given.name, [])
            if not matches:
                matches = self.file_indexes[vault].get(given.name + '.md', [])
            if len(matches) == 1:
                return matches[0].resolve()
            if len(matches) > 1:
                raise PrintError(f'{source.name} 中的目标有多个匹配，请使用明确路径 {target}')
        if required:
            raise PrintError(f'{source} 中缺少资源 {target}')
        return None

    def source_link(self, target, source, wikilink):
        parsed = urlsplit(target)
        if parsed.scheme and parsed.scheme != 'file':
            return target, target, target
        fragment = unquote(parsed.fragment)
        path_text = unquote(parsed.path)
        path = self.resolve(path_text, source)
        vault = self.vault or find_vault(source)
        title = path.stem if path else Path(path_text).stem
        if fragment:
            title += ' · ' + fragment.lstrip('^')
        if wikilink and vault:
            note_path = path.relative_to(vault).as_posix() if path and path.is_relative_to(vault) else path_text
            note_path += ('#' + fragment) if fragment else ''
            uri = 'obsidian://open?vault=' + quote(vault.name, safe='') + '&file=' + quote(note_path, safe='')
        elif path:
            uri = path.as_uri() + ('#' + quote(fragment)) if fragment else path.as_uri()
        else:
            uri = (source.parent / path_text).resolve().as_uri()
            self.report['warnings'].append(f'引用目标当前不可访问，保留名称与链接 {source.name} → {target}')
        key = str(path) + '#' + fragment if path else uri
        return key, title, uri

    def reference(self, link, source):
        target = link['c'][2][0]
        if target.startswith('#'):
            if target.startswith('#^'):
                link['c'][2][0] = '#block-' + target[2:]
            return link
        key, title, uri = self.source_link(target, source, 'wikilink' in link['c'][0][1])
        if key not in self.reference_numbers:
            self.reference_numbers[key] = len(self.references) + 1
            self.references.append({'number': len(self.references) + 1, 'title': title, 'uri': uri})
        number = self.reference_numbers[key]
        link['c'][2][0] = uri
        marker = {'t': 'Link', 'c': [['', [], []], words(f'[{number}]'), [f'#print-ref-{number}', '']]}
        return {'t': 'Span', 'c': [['', [], []], [link, {'t': 'Superscript', 'c': [marker]}]]}

    def image(self, node, source):
        target = node['c'][2][0]
        parsed = urlsplit(target)
        if parsed.scheme in {'https', 'http'}:
            name = hashlib.sha256(target.encode()).hexdigest()[:16] + (Path(parsed.path).suffix or '.png')
            path = self.work / 'media' / name
            if not path.exists():
                try:
                    with urlopen(target, timeout=30) as response:
                        path.write_bytes(response.read())
                except Exception as error:
                    raise PrintError(f'图片下载失败 {target}，请提供可访问的图片文件\n{error}') from error
        else:
            path = self.resolve(parsed.path, source, required=True)
        self.remember(path)
        suffix = path.suffix.lower()
        if suffix not in IMAGE_TYPES:
            raise PrintError(f'需要先将图片转换为 PNG、JPEG 或 PDF {path}')
        if suffix not in {'.png', '.jpg', '.jpeg', '.pdf'}:
            from PIL import Image
            converted = self.work / 'media' / (sha(path)[:16] + '.png')
            with Image.open(path) as picture:
                picture.convert('RGBA').save(converted)
            path = converted
        attributes = dict(node['c'][0][2])
        alias = plain(node['c'][1])
        if 'wikilink' in node['c'][0][1] and re.fullmatch(r'\d+(?:x\d+)?', alias):
            attributes['width'] = f'{min(float(alias.split("x")[0]) * 25.4 / 96, 164):.1f}mm'
            node['c'][1] = []
        attributes.setdefault('width', '100%')
        attributes.setdefault('height', '0.70\\textheight')
        if suffix == '.pdf' and parsed.fragment:
            page = re.fullmatch(r'page=(\d+)', parsed.fragment)
            if not page:
                raise PrintError(f'PDF 嵌入页码无法识别 {target}')
            attributes['page'] = page.group(1)
        node['c'][0][2] = list(map(list, attributes.items()))
        node['c'][2][0] = str(path)
        self.report['images'] += 1
        return node

    def select_fragment(self, blocks, fragment, source):
        if not fragment:
            return blocks
        fragment = unquote(fragment)
        if fragment.startswith('^'):
            # Match the same standalone trailing token as block_anchors. A code
            # example, a suffix of a word or a second definition is not a target.
            matches = list(block_matches(blocks, fragment))
            if len(matches) > 1:
                positions = '、'.join('.'.join(map(str, path)) for path, _ in matches)
                raise PrintError(f'嵌入块标识重复 {source}#{fragment}，位于第 {positions} 个内容块')
            if len(matches) == 1:
                return [matches[0][1]]
        else:
            matches = [index for index, block in enumerate(blocks)
                       if block['t'] == 'Header' and (normalize(plain(block)) == normalize(fragment)
                                                    or block['c'][1][0] == fragment)]
            if len(matches) == 1:
                start = matches[0]
                end = next((index for index in range(start + 1, len(blocks))
                            if blocks[index]['t'] == 'Header' and blocks[index]['c'][0] <= blocks[start]['c'][0]), len(blocks))
                return blocks[start:end]
        raise PrintError(f'嵌入片段无法唯一定位 {source}#{fragment}')

    def parse(self, source, fragment='', plain_text=None):
        source = Path(source).resolve()
        key = (source, fragment)
        if key in self.stack:
            raise PrintError(f'检测到循环嵌入 {source}#{fragment}')
        self.stack.append(key)
        self.remember(source)
        text = source.read_text(encoding='utf-8-sig')
        is_plain = source.suffix.lower() == '.txt' if plain_text is None else plain_text
        if is_plain:
            blocks = []
            for part in re.split(r'\n\s*\n', text):
                if part.strip():
                    inlines = []
                    for index, line in enumerate(part.splitlines()):
                        if index:
                            inlines.append({'t': 'LineBreak'})
                        inlines.extend(words(line))
                    blocks.append({'t': 'Para', 'c': inlines})
            empty = json.loads(run(['pandoc', '-f', READER, '-t', 'json'], ''))
            document = {**empty, 'blocks': blocks}
        else:
            document = json.loads(run(['pandoc', '-f', READER, '-t', 'json'], strip_comments(text)))
        self.api = document['pandoc-api-version']
        document['blocks'] = self.select_fragment(document['blocks'], fragment, source)
        if not is_plain:
            document['blocks'] = block_anchors(document['blocks'])
        document['blocks'] = self.transform(document['blocks'], source)
        self.stack.pop()
        return document

    def transform(self, value, source):
        if isinstance(value, list):
            if any(isinstance(item, dict) and item.get('t') == 'RawInline' for item in value):
                value = inline_html(value)
            result = []
            for item in value:
                transformed = self.transform(item, source)
                if isinstance(transformed, Expanded):
                    result.extend(transformed.blocks)
                else:
                    result.append(transformed)
            return result
        if not isinstance(value, dict):
            return value
        kind = value.get('t')
        if kind == 'Str':
            text = value['c'].replace('℃', '°C').replace('℉', '°F')
            parts = re.split(r'([₀₁₂₃₄₅₆₇₈₉]+|[⁰¹²³⁴⁵⁶⁷⁸⁹]+)', text)
            if len(parts) > 1:
                inlines = []
                for part in parts:
                    if part and part[0] in '₀₁₂₃₄₅₆₇₈₉':
                        inlines.append({'t': 'Subscript', 'c': words(unicodedata.normalize('NFKC', part))})
                    elif part and part[0] in '⁰¹²³⁴⁵⁶⁷⁸⁹':
                        inlines.append({'t': 'Superscript', 'c': words(unicodedata.normalize('NFKC', part))})
                    elif part:
                        inlines.extend(words(part))
                return {'t': 'Span', 'c': [['', [], []], inlines]}
            return {'t': 'Str', 'c': text}
        if kind in {'Code', 'CodeBlock'}:
            if kind == 'CodeBlock' and any(name in {'dataview', 'dataviewjs', 'mermaid'} for name in value['c'][0][1]):
                raise PrintError(f'{source} 含动态内容，请先取得其静态文字或图片结果 {value["c"][0][1]}')
            return value
        if kind in {'RawBlock', 'RawInline'} and value['c'][0] in {'latex', 'tex'}:
            literal_kind = 'CodeBlock' if kind == 'RawBlock' else 'Code'
            return {'t': literal_kind, 'c': [['', [], []], value['c'][1]]}
        if kind in {'Para', 'Plain'}:
            blocks, inlines = [], []
            for inline in value['c']:
                is_embed = inline.get('t') == 'Image' and 'wikilink' in inline['c'][0][1]
                target = inline['c'][2][0] if is_embed else ''
                path_part, _, fragment = target.partition('#')
                if is_embed and Path(unquote(path_part)).suffix.lower() not in IMAGE_TYPES:
                    if inlines:
                        blocks.append({'t': kind, 'c': self.transform(inlines, source)})
                        inlines = []
                    embedded = self.resolve(path_part, source, required=True)
                    if embedded.suffix.lower() != '.md':
                        raise PrintError(f'需要提供可打印的静态嵌入内容 {embedded}')
                    blocks.extend(self.parse(embedded, fragment)['blocks'])
                    self.report['embeds'] += 1
                else:
                    inlines.append(inline)
            if inlines:
                blocks.append({'t': kind, 'c': self.transform(inlines, source)})
            return Expanded(blocks)
        if kind == 'Link':
            link = copy.deepcopy(value)
            link['c'][1] = self.transform(link['c'][1], source)
            return self.reference(link, source)
        if kind == 'Image':
            return self.image(copy.deepcopy(value), source)
        if kind == 'Math':
            if re.search(r'\\(?:input|include|write|openout|read|catcode|csname|usepackage|documentclass|def|special)\b', value['c'][1]):
                raise PrintError(f'{source} 的公式含文件或非数学指令，需核对其数学内容')
            self.report['math'] += 1
            return value
        if kind in {'RawBlock', 'RawInline'} and value['c'][0] == 'html':
            html = value['c'][1].strip()
            if re.fullmatch(r'<br\s*/?>', html, re.I):
                return {'t': 'LineBreak'}
            if html.startswith('<!--') or re.fullmatch(r'</?(?:details|summary)\b[^>]*>', html, re.I):
                return Expanded([]) if kind == 'RawBlock' else {'t': 'Str', 'c': ''}
            if kind == 'RawInline' and re.fullmatch(r'</?[a-z][^>]*>', html, re.I):
                return {'t': 'Str', 'c': ''}
            if re.match(r'<table\b', html, re.I):
                html = normalize_table_html(html)
            converted = json.loads(run(['pandoc', '-f', 'html+tex_math_dollars', '-t', 'json'], html))
            if not converted['blocks'] and re.sub(r'<[^>]+>', '', html).strip():
                raise PrintError(f'HTML 内容转换为空 {source} {html[:100]}')
            converted_blocks = self.transform(converted['blocks'], source)
            if kind == 'RawBlock':
                return Expanded(converted_blocks)
            return {'t': 'Span', 'c': [['', [], []], [inline for block in converted_blocks for inline in block.get('c', [])]]}
        if kind == 'BlockQuote' and value['c'] and value['c'][0]['t'] in {'Para', 'Plain'}:
            first = value['c'][0]['c']
            if first and first[0]['t'] == 'Str' and re.fullmatch(r'\[![\w-]+\][+-]?', first[0]['c']):
                block = copy.deepcopy(value)
                block['c'][0]['c'].pop(0)
                if block['c'][0]['c'] and block['c'][0]['c'][0]['t'] == 'Space':
                    block['c'][0]['c'].pop(0)
                return Expanded([raw('\\begin{printcallout}'), *self.transform(block['c'], source), raw('\\end{printcallout}')])
        result = {key: self.transform(item, source) for key, item in value.items()}
        if kind == 'Table':
            self.report['tables'] += 1
            result = table_widths(result)
            if self.landscape_tables or len(result['c'][2]) >= 7:
                return Expanded([raw('\\begin{landscape}'), result, raw('\\end{landscape}')])
        return result

    def prepare_document(self, source, index, title=None, plain_text=None):
        document = self.parse(source, plain_text=plain_text)
        blocks = keep_figures_with_captions(document['blocks'])
        first_title = next((plain(block) for block in blocks if block['t'] == 'Header' and block['c'][0] == 1), None)
        metadata_title = plain(document['meta'].get('title', {}))
        display_title = title or first_title or metadata_title or source.stem
        if not first_title:
            blocks.insert(0, {'t': 'Header', 'c': [1, ['', [], []], words(display_title)]})
        elif title and normalize(title) != normalize(first_title):
            blocks.insert(0, {'t': 'Header', 'c': [1, ['', [], []], words(title)]})
        identifiers, by_title, headings = {}, {}, []
        for block in iter_nodes(blocks):
            if block.get('t') == 'Header':
                old = block['c'][1][0]
                identifier = f'print-doc-{index}-heading-{len(headings) + 1}'
                block['c'][1][0] = identifier
                identifiers[old] = identifier
                heading = plain(block)
                by_title.setdefault(normalize(heading), []).append(identifier)
                headings.append({'title': heading, 'id': identifier})
            elif block.get('t') in {'Div', 'Span'} and block['c'][0][0]:
                old = block['c'][0][0]
                identifier = f'print-doc-{index}-anchor-{len(identifiers) + 1}'
                identifiers[old] = identifier
                block['c'][0][0] = identifier

        def relink(node):
            if isinstance(node, list):
                return [relink(item) for item in node]
            if not isinstance(node, dict):
                return node
            if node.get('t') == 'Link' and node['c'][2][0].startswith('#'):
                old = unquote(node['c'][2][0][1:])
                target = identifiers.get(old)
                candidates = by_title.get(normalize(old), [])
                if not target and len(candidates) == 1:
                    target = candidates[0]
                if target:
                    node['c'][2][0] = '#' + target
            return {key: relink(item) for key, item in node.items()}

        blocks = relink(blocks)
        result, contents_level = [], None
        for block_index, block in enumerate(blocks):
            if block['t'] == 'Header':
                if block_index + 1 < len(blocks) and blocks[block_index + 1]['t'] == 'Header':
                    result.append(raw('\\Needspace{8\\baselineskip}'))
                level = block['c'][0]
                if contents_level is not None and level <= contents_level:
                    contents_level = None
                if re.search(r'目录$|^contents$', plain(block).strip(), re.I):
                    contents_level = level
            if contents_level is not None and block['t'] in {'Para', 'Plain', 'BulletList', 'OrderedList'}:
                if block['t'] in {'BulletList', 'OrderedList'}:
                    items = block['c'] if block['t'] == 'BulletList' else block['c'][1]
                    lines = [item[0]['c'] for item in items if len(item) == 1 and item[0]['t'] in {'Para', 'Plain'}]
                    if len(lines) != len(items):
                        result.append(block)
                        continue
                else:
                    lines = [[]]
                    for inline in block['c']:
                        if inline['t'] == 'LineBreak':
                            lines.append([])
                        else:
                            lines[-1].append(inline)
                for line in lines:
                    matches = by_title.get(normalize(plain(line)), [])
                    if len(matches) == 1:
                        result.append(raw('\\PrintContentsEntry{' + matches[0] + '}{' + latex_inlines(line, self.api) + '}'))
                        self.report['contents_entries'].append({'title': plain(line), 'id': matches[0]})
                    else:
                        result.append({'t': 'Para', 'c': line})
                continue
            result.append(block)
        header = latex_inlines(words(display_title[:52]), self.api)
        result.insert(0, raw('\\renewcommand{\\PrintTitle}{' + header + '}'))
        self.report['documents'].append({'source': str(source), 'title': display_title, 'headings': headings,
                                         'periodic_filename': periodic_print_name(source, document)})
        return result, display_title

    def reference_blocks(self):
        if not self.references:
            return []
        blocks = [{'t': 'Header', 'c': [1, ['print-references', [], []], words('来源')]}, raw('\\begin{printsources}')]
        for reference in self.references:
            number, title, uri = reference['number'], reference['title'], reference['uri']
            link = {'t': 'Link', 'c': [['', [], []], words(title), [uri, '']]}
            entry = {'t': 'Para', 'c': words(f'[{number}] ') + [link]}
            blocks.append({'t': 'Div', 'c': [[f'print-ref-{number}', [], []], [entry]]})
        blocks.append(raw('\\end{printsources}'))
        return blocks


class Expanded:
    def __init__(self, blocks):
        self.blocks = blocks


def visible_fragments(value):
    """Capture semantic text fragments, leaving math and generated TeX to separate checks."""
    if isinstance(value, list):
        result = []
        for item in value:
            result.extend(visible_fragments(item))
        return result
    if not isinstance(value, dict):
        return []
    kind = value.get('t')
    if kind in {'RawBlock', 'RawInline', 'Math', 'Image'}:
        return []
    if kind == 'Str':
        text = normalize(value['c'])
        return [text] if len(text) >= 2 else []
    if kind in {'Code', 'CodeBlock'}:
        return [normalize(value['c'][-1])]
    if kind == 'Header':
        return visible_fragments(value['c'][2])
    if kind in {'Link', 'Span'}:
        return visible_fragments(value['c'][1])
    return visible_fragments(value.get('c'))


def pdf_quality(path, expected, builder):
    from pypdf import PdfReader
    reader = PdfReader(path)
    if not reader.pages:
        raise PrintError('PDF 未生成页面')
    body_parts = []
    for page in reader.pages:
        height = float(page.mediabox.height)

        def body_text(text, cm, tm, font, size):
            y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
            if 50 < y < height - 50:
                body_parts.append(text)

        page.extract_text(visitor_text=body_text)
        body_parts.append('\n')
    extracted = ''.join(body_parts)
    (builder.work / 'extracted.txt').write_text(extracted, encoding='utf-8')
    normalized = normalize(extracted)
    missing = sorted({part for part in expected if part not in normalized})
    fonts = {}
    for page in reader.pages:
        width, height = float(page.mediabox.width), float(page.mediabox.height)
        if abs(width - 595.276) > 2 or abs(height - 841.89) > 2:
            raise PrintError('PDF 页面尺寸偏离 A4')
        resources = page.get('/Resources', {}).get_object()
        for font in resources.get('/Font', {}).get_object().values():
            font = font.get_object()
            descendants = font.get('/DescendantFonts', [font])
            for descendant in descendants:
                descendant = descendant.get_object()
                descriptor = descendant.get('/FontDescriptor')
                descriptor = descriptor.get_object() if descriptor else {}
                name = str(descendant.get('/BaseFont', font.get('/BaseFont', 'unknown')))
                fonts[name] = any(key in descriptor for key in ['/FontFile', '/FontFile2', '/FontFile3'])
    if not any('FZNewShuSong' in name or 'FZXSS--GB4-0' in name for name in fonts):
        # English-only inputs can correctly contain no Chinese font resource.
        if any(re.search(r'[\u3400-\u9fff]', text) for text in expected):
            raise PrintError('中文 PDF 未检测到方正新书宋字体资源')
    unembedded = [name for name, embedded in fonts.items() if not embedded]
    if unembedded:
        raise PrintError(f'字体未嵌入 {unembedded}')
    builder.report.update({'pages': len(reader.pages), 'fonts': fonts,
                           'missing_text_fragments': missing, 'text_fragments_checked': len(expected),
                           'references': builder.references})
    if missing:
        raise PrintError(f'PDF 内容读回缺少 {len(missing)} 个片段，见 quality-report.json')
    return len(reader.pages)


def safe_name(text):
    return re.sub(r'[/\\\x00-\x1f:*?"<>|]', '-', text).strip(' .')[:110] or '文字资料'


def near_period(month, day, anchor):
    """Resolve a yearless date against the review period, including ISO week 1."""
    if not anchor:
        raise ValueError('无参考年份')
    dates = []
    for year in (anchor.year - 1, anchor.year, anchor.year + 1):
        try:
            dates.append(dt.date(year, int(month), int(day)))
        except ValueError:
            continue
    if not dates:
        raise ValueError('截止日期无效')
    result = min(dates, key=lambda value: abs(value - anchor))
    if abs(result - anchor).days > 183:
        raise ValueError('截止日与回顾年份不符')
    return result


def periodic_print_name(source, document):
    meta = document['meta']
    kind = plain(meta.get('period_type'))
    if kind not in {'weekly', 'monthly'}:
        return None
    # Current notes carry an endpoint. Older backfills use date for the writing day.
    intro = []
    for block in document['blocks']:
        if block['t'] == 'Header' and block['c'][0] > 1:
            break
        intro.append(plain(block))
    # A staged review can end before the scheduled end of the period.
    # A generic "截至" inside an update can refer to a measurement or a
    # different milestone. Only accept cutoff declarations, never a number
    # embedded in prose, and test a yearless date against the review period.
    date_pattern = (r'[：: \t]*(?:(\d{4})[ \t]*[-./年][ \t]*)?'
                    r'(\d{1,2})[ \t]*[-./月][ \t]*(\d{1,2})(?:[ \t]*[日号])?'
                    r'(?=[ \t]*(?:$|[（(。，,；;]|T?\d{1,2}[:：时]))')
    intro = '\n'.join(intro)
    cutoff = (re.search(r'(?:实际覆盖至|实际截止(?:至)?)' + date_pattern, intro, re.M)
              or re.search(r'(?:^|[。；;，,])[ \t]*(?:本期|本周|本月)?[ \t]*(?:覆盖至|截至)'
                           + date_pattern, intro, re.M))
    endpoint = plain(meta.get('period_end'))
    week = re.match(r'^(\d{4})-W(\d{2})\b', source.stem)
    month = re.match(r'^(\d{4})-(\d{2})(?:\s|$)', source.stem)
    try:
        if endpoint:
            day = dt.date.fromisoformat(endpoint[:10])
        elif kind == 'weekly' and week:
            year, number = map(int, week.groups())
            weekday = 6 if (year, number) >= (2026, 47) else 7
            day = dt.date.fromisocalendar(year, number, weekday)
            # The title of a historical backfill can include its own end date.
            span = re.match(r'\s+\d{1,2}\.\d{1,2}\s*[-—–至]\s*(\d{1,2})\.(\d{1,2})(?!\d)',
                            source.stem[week.end():])
            if span:
                day = near_period(span[1], span[2], day)
        elif kind == 'monthly' and month:
            year, number = map(int, month.groups())
            day = dt.date(year, number, calendar.monthrange(year, number)[1])
        elif cutoff and cutoff[1]:
            day = dt.date(*map(int, cutoff.groups()))
        else:
            day = dt.date.fromisoformat(plain(meta.get('date')))
    except ValueError:
        return None
    if cutoff:
        try:
            actual = (dt.date(*map(int, cutoff.groups())) if cutoff[1]
                      else near_period(cutoff[2], cutoff[3], day))
            start = day - dt.timedelta(days=6) if kind == 'weekly' else day.replace(day=1)
            if start <= actual <= day:
                day = actual
        except ValueError:
            # An invalid date-like phrase should not suppress a valid endpoint.
            pass
    code = f'W{day.isocalendar().week:02}' if kind == 'weekly' else f'M{day.month:02}'
    return f'{day:%Y%m%d}-{code}.pdf'


def chinese_font():
    """Resolve the verified family to a file when CoreText cannot find its name."""
    fontconfig = shutil.which('fc-match')
    if fontconfig:
        match = run([fontconfig, '-f', '%{family}\t%{file}', 'FZNewShuSong'])
        family, _, filename = match.partition('\t')
        if 'FZNewShuSong' in family.split(',') and Path(filename).is_file():
            return filename
    installed = Path.home() / 'Library/Fonts/FZXSS-Lusitana-Hybrid.ttf'
    if installed.is_file():
        return str(installed)
    return 'FZNewShuSong'


def build_one(sources, args, work):
    work.mkdir(parents=True, exist_ok=False)
    (work / 'media').mkdir()
    builder = DocumentBuilder(work, args.vault, args.landscape_tables)
    blocks, titles = [], []
    for index, source in enumerate(sources, 1):
        plain_text = {'auto': None, 'plain': True, 'markdown': False}[args.text_format]
        source_blocks, title = builder.prepare_document(source, index, args.title if len(sources) == 1 else None,
                                                        plain_text)
        if index > 1:
            blocks.append(raw('\\clearpage'))
        blocks.extend(source_blocks)
        titles.append(title)
    title = args.title or (titles[0] if len(sources) == 1 else titles[0] + f' 等{len(sources)}份资料')
    if len(sources) > 1:
        blocks.insert(0, {'t': 'Header', 'c': [1, ['print-collection-title', [], []], words(title)]})
    expected = visible_fragments(blocks)
    expected.extend(normalize(entry['title']) for entry in builder.report['contents_entries'])
    blocks.extend(builder.reference_blocks())
    # Preserve curly quotes in PDF bookmarks, including Chinese section titles.
    for node in iter_nodes(blocks):
        if node.get('t') == 'Header' and re.search('[“”]', plain(node)):
            heading_document = {'pandoc-api-version': builder.api, 'meta': {}, 'blocks': [copy.deepcopy(node)]}
            heading_tex = run(['pandoc', '-f', 'json', '-t', 'latex-smart'], json.dumps(heading_document))
            node.clear()
            node.update(raw(heading_tex))
    document = {'pandoc-api-version': builder.api, 'meta': {}, 'blocks': blocks}
    save_json(work / 'document.json', document)
    shutil.copy2(SKILL / 'assets/header.tex', work / 'header.tex')
    font = chinese_font()
    font_options = 'AutoFakeBold=2'
    if Path(font).is_file():
        builder.remember(font)
        font_options += ',Path=' + str(Path(font).parent) + '/'
        font = Path(font).name
    command = ['pandoc', str(work / 'document.json'), '-f', 'json', '-t', 'latex', '-s',
               '--include-in-header', str(work / 'header.tex'), '--top-level-division=section',
               '-V', 'documentclass=article', '-V', 'fontsize=11pt', '-V', 'mainfont=Times New Roman',
               '-V', 'CJKmainfont=' + font, '-V', 'CJKoptions=' + font_options,
               '-V', 'CJKsansfont=' + font, '-V', 'CJKmonofont=' + font,
               '-V', 'monofont=Menlo', '-V', 'mathfont=latinmodern-math.otf',
               '-V', 'lang=zh-CN',
               '-V', 'geometry=a4paper,inner=28mm,outer=18mm,top=20mm,bottom=20mm']
    if args.sides == 'duplex':
        command.extend(['-V', 'classoption=twoside'])
    tex = run(command)
    (work / 'document.tex').write_text(tex, encoding='utf-8')
    previous_aux, logs = None, []
    for iteration in range(4):
        result = subprocess.run(['xelatex', '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error',
                                 '-file-line-error', '-output-directory', str(work), str(work / 'document.tex')],
                                cwd=work, capture_output=True, text=True)
        logs.append(result.stdout + '\n' + result.stderr)
        (work / 'build-console.log').write_text('\n'.join(logs), encoding='utf-8')
        if result.returncode:
            raise PrintError(f'排版失败，见 {work / "build-console.log"}\n{result.stdout[-2200:]}')
        auxiliary = (work / 'document.aux').read_bytes()
        if iteration >= 1 and auxiliary == previous_aux:
            break
        previous_aux = auxiliary
    log = (work / 'document.log').read_text(errors='replace')
    builder.report['missing_glyphs'] = re.findall(r'Missing character:.*', log)
    builder.report['overfull_boxes'] = re.findall(r'Overfull \\[hv]box.*', log)
    builder.report['layout_warnings'] = re.findall(r'LaTeX Warning: (?:Float too large|Reference .* undefined).*', log)
    try:
        if builder.report['missing_glyphs'] or builder.report['layout_warnings']:
            raise PrintError('排版存在缺字、超大图或未解析页码，见 quality-report.json')
        pages = pdf_quality(work / 'document.pdf', expected, builder)
        for path, digest in builder.inputs.items():
            if sha(path) != digest:
                raise PrintError(f'构建期间来源变化，请重新构建 {path}')
    finally:
        save_json(work / 'quality-report.json', builder.report)
    base_name = safe_name(args.title or (sources[0].stem if len(sources) == 1 else title))
    periodic_name = builder.report['documents'][0]['periodic_filename'] if len(sources) == 1 and not args.title else None
    descriptor = {'schema_version': 1, 'candidate': str(work / 'document.pdf'),
                  'pdf_sha256': sha(work / 'document.pdf'), 'inputs': builder.inputs,
                  'template_sha256': sha(work / 'header.tex'), 'title': title,
                  'periodic_filename': bool(periodic_name),
                  'suggested_filename': periodic_name or (base_name + '-打印版.pdf'), 'output_dir': str(Path(args.output_dir).expanduser().resolve()),
                  'pages': pages, 'sides': args.sides, 'quality_report': str(work / 'quality-report.json'),
                  'visual_review_required': True}
    save_json(work / 'build.json', descriptor)
    return {'build': str(work / 'build.json'), 'pdf': descriptor['candidate'], 'pages': pages,
            'references': len(builder.references), 'overfull_boxes': builder.report['overfull_boxes'],
            'warnings': builder.report['warnings']}


def publish(build_path, verified, output_dir=None):
    build_path = Path(build_path).resolve()
    build = json.loads(build_path.read_text())
    if not verified.strip():
        raise PrintError('请提供本次实际逐页核验结果')
    candidate = Path(build['candidate'])
    if sha(candidate) != build['pdf_sha256']:
        raise PrintError('候选 PDF 已变化，请重新核验')
    for path, digest in build['inputs'].items():
        if not Path(path).is_file() or sha(path) != digest:
            raise PrintError(f'来源已变化，请重新构建 {path}')
    destination = Path(output_dir or build['output_dir']).expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    name = build['suggested_filename']
    stamp = dt.datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d-%H%M%S')
    staged = destination / ('.print-pdf-' + secrets.token_hex(8) + '.tmp')
    try:
        with staged.open('xb') as stream:
            stream.write(candidate.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(1000):
            if attempt == 0:
                target = destination / name
            elif build.get('periodic_filename'):
                target = destination / f'{Path(name).stem}-{attempt + 1:02}.pdf'
            else:
                suffix = stamp if attempt == 1 else f'{stamp}-{attempt}'
                target = destination / f'{Path(name).stem}-{suffix}.pdf'
            try:
                os.link(staged, target)
                break
            except FileExistsError:
                continue
        else:
            raise PrintError('无法分配唯一文件名，请指定其他输出位置')
    finally:
        staged.unlink(missing_ok=True)
    if sha(target) != build['pdf_sha256']:
        raise PrintError(f'成品读回校验失败 {target}')
    record_name = 'published-' + hashlib.sha256(str(target).encode()).hexdigest()[:16] + '.json'
    save_json(build_path.parent / record_name, {'pdf': str(target), 'sha256': sha(target),
                                                    'verified': verified, 'pages': build['pages']})
    return {'pdf': str(target), 'pages': build['pages'], 'sha256': sha(target)}


def render(build_path, dpi):
    from PIL import Image, ImageDraw
    build_path = Path(build_path).resolve()
    build = json.loads(build_path.read_text())
    folder = build_path.parent / 'review'
    folder.mkdir(exist_ok=True)
    run(['pdftoppm', '-r', str(dpi), '-png', build['candidate'], str(folder / 'page')])
    pages = sorted(folder.glob('page-*.png'))
    sheets = []
    for start in range(0, len(pages), 6):
        sheet = Image.new('RGB', (900, 1920), '#dddddd')
        draw = ImageDraw.Draw(sheet)
        for offset, path in enumerate(pages[start:start + 6]):
            with Image.open(path) as page:
                page.thumbnail((430, 605))
                x, y = (offset % 2) * 450 + 10, (offset // 2) * 640 + 25
                sheet.paste(page, (x, y))
                draw.text((x, y - 18), path.stem, fill='black')
        target = folder / f'contact-{start // 6 + 1}.png'
        sheet.save(target)
        sheets.append(str(target))
    return {'pages': [str(path) for path in pages], 'contact_sheets': sheets}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    build_parser = commands.add_parser('build')
    build_parser.add_argument('--source', action='append', required=True, help='MD/TXT path, repeat for multiple inputs; - reads stdin')
    build_parser.add_argument('--combine', action='store_true', help='Combine sources in supplied order')
    build_parser.add_argument('--title')
    build_parser.add_argument('--vault', help='Optional explicit Obsidian vault root')
    build_parser.add_argument('--work-dir', help='Unique temporary parent directory')
    build_parser.add_argument('--output-dir', default=str(DEFAULT_OUTPUT))
    build_parser.add_argument('--sides', choices=['duplex', 'simplex'], default='duplex')
    build_parser.add_argument('--text-format', choices=['auto', 'markdown', 'plain'], default='auto')
    build_parser.add_argument('--landscape-tables', action='store_true')
    publish_parser = commands.add_parser('publish')
    publish_parser.add_argument('--build', required=True)
    publish_parser.add_argument('--verified', required=True)
    publish_parser.add_argument('--output-dir')
    render_parser = commands.add_parser('render')
    render_parser.add_argument('--build', required=True)
    render_parser.add_argument('--dpi', type=int, default=110)
    args = parser.parse_args(argv)
    try:
        if args.command == 'build':
            work_root = Path(args.work_dir).resolve() if args.work_dir else Path(tempfile.mkdtemp(prefix='print-pdf-'))
            work_root.mkdir(parents=True, exist_ok=True)
            sources = []
            for item in args.source:
                if item == '-':
                    source = work_root / (safe_name(args.title or '文字资料') + ('.txt' if args.text_format == 'plain' else '.md'))
                    if source.exists():
                        raise PrintError('临时输入已存在，请使用新的工作目录')
                    source.write_text(sys.stdin.read(), encoding='utf-8')
                else:
                    source = Path(item).expanduser().resolve()
                if not source.is_file():
                    raise PrintError(f'找不到来源文件 {source}')
                if source.suffix.lower() not in {'.md', '.markdown', '.txt'}:
                    raise PrintError(f'请先将资料整理为 MD 或 TXT {source}')
                sources.append(source)
            if args.title and len(sources) > 1 and not args.combine:
                raise PrintError('多份独立文件各自沿用原标题，统一标题适用于 --combine')
            groups = [sources] if args.combine else [[source] for source in sources]
            result = [build_one(group, args, work_root / f'document-{index:02}') for index, group in enumerate(groups, 1)]
        elif args.command == 'publish':
            result = publish(args.build, args.verified, args.output_dir)
        else:
            result = render(args.build, args.dpi)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (PrintError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
