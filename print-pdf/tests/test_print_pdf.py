from __future__ import annotations

import argparse
import concurrent.futures
import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest

from PIL import Image
from pypdf import PdfReader

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/print_pdf.py'
spec = importlib.util.spec_from_file_location('print_pdf', SCRIPT)
printing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(printing)


def nodes(value, kind):
    if isinstance(value, list):
        return [found for item in value for found in nodes(item, kind)]
    if not isinstance(value, dict):
        return []
    result = [value] if value.get('t') == kind else []
    for item in value.values():
        result.extend(nodes(item, kind))
    return result


def outline_titles(entries):
    for entry in entries:
        if isinstance(entry, list):
            yield from outline_titles(entry)
        else:
            yield entry.title


class ConversionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='print-pdf-test-')
        self.root = Path(self.temporary.name)
        self.vault = self.root / '中文资料库'
        (self.vault / '.obsidian').mkdir(parents=True)
        self.work = self.root / 'work'
        (self.work / 'media').mkdir(parents=True)
        self.builder = printing.DocumentBuilder(self.work)

    def tearDown(self):
        self.temporary.cleanup()

    def note(self, relative, text):
        path = self.vault / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def test_code_protection_and_comments(self):
        self.note('目标.md', '# 目标')
        source = self.note('原文.md', '# 示例\n正文 %%隐藏内容%% 可见。\n\n'
                           '`[[目标]] %%代码示例%%`\n\n```text\n[[目标]]\n%%保留%%\n```\n\n[[目标|来源]]')
        doc = self.builder.parse(source)
        self.assertEqual(len(self.builder.references), 1)
        self.assertIn('%%代码示例%%', nodes(doc, 'Code')[0]['c'][1])
        self.assertIn('%%保留%%', nodes(doc, 'CodeBlock')[0]['c'][1])
        self.assertNotIn('隐藏内容', printing.plain(doc['blocks']))

    def test_references_deduplicate(self):
        self.note('记录/目标.md', '# 目标')
        source = self.note('周报.md', '[[记录/目标|第一次]] [[记录/目标|第二次]] [官网](https://example.com)')
        self.builder.parse(source)
        self.assertEqual(len(self.builder.references), 2)
        self.assertIn('obsidian://open?', self.builder.references[0]['uri'])
        self.assertEqual(self.builder.references[0]['title'], '目标')

    def test_hidden_comments_can_contain_code_and_links(self):
        source = self.note('注释.md', '前文 %%内部 `单次` 以及 [[内部链接]]\n'
                           '```python\n隐藏文本\n```\n%% 后文\n\n'
                           '<!-- 隐藏 `代码` -->\n\n'
                           '``保留 ` 内联 %%示例%%``\n\n~~~\n%%围栏示例%%\n~~~')
        doc = self.builder.parse(source)
        self.assertEqual(self.builder.references, [])
        text = printing.plain(doc['blocks'])
        self.assertEqual([node['c'][1] for node in nodes(doc, 'CodeBlock')], ['%%围栏示例%%'])
        for word in ['前文', '后文', '%%示例%%']:
            self.assertIn(word, text)
        for word in ['内部', '隐藏', '单次']:
            self.assertNotIn(word, text)
        with self.assertRaisesRegex(printing.PrintError, '注释没有闭合'):
            printing.strip_comments('正文\n%%隐藏信息 `代码`')

    def test_duplicate_block_ids_are_not_silently_resolved(self):
        target = self.note('目标.md', '一 ^dup\n\n二 ^dup')
        source = self.note('引用.md', '![[目标#^dup]]')
        with self.assertRaisesRegex(printing.PrintError, '标识重复 .*目标.md#\\^dup'):
            self.builder.parse(source)
        target.write_text('`^dup`\n\n前缀^dup\n\n唯一内容\n\n^dup\n', encoding='utf-8')
        doc = printing.DocumentBuilder(self.work).parse(source)
        self.assertEqual(printing.plain(doc['blocks']), '唯一内容')

    def test_indented_code_and_html_table_comments(self):
        for code in ['    <!-- keep -->', '    %% literal', '\t%% literal',
                     '    <table><tr><td>raw</td></tr></table>']:
            self.assertEqual(printing.strip_comments(code), code)
        source = self.note('测试.md', '正文\n\n    <!-- keep -->\n    %% literal\n\n'
                           '<table><tr><th>A</th><!--注--><th>B</th></tr>'
                           '<tr><td>甲</td>%%隐藏 <td>列</td>%%<td>乙</td></tr></table>')
        doc = self.builder.parse(source)
        self.assertEqual(nodes(doc, 'CodeBlock')[0]['c'][1], '<!-- keep -->\n%% literal')
        table, = nodes(doc, 'Table')
        self.assertEqual(len(table['c'][2]), 2)
        content = printing.plain(table)
        for word in ('A', 'B', '甲', '乙'):
            self.assertIn(word, content)
        for word in ('注', '隐藏', '列'):
            self.assertNotIn(word, content)

    def test_nested_embed_is_unique_and_excludes_siblings(self):
        source = self.note('引用.md', '![[目标#^id]]')
        for text, wrapper in [('- before\n- alpha ^id\n- after', 'BulletList'),
                              ('1. before\n2. alpha ^id\n3. after', 'OrderedList'),
                              ('> alpha ^id', 'BlockQuote'),
                              ('> - before\n> - alpha ^id\n> - after', 'BlockQuote')]:
            with self.subTest(text=text):
                self.note('目标.md', text)
                doc = printing.DocumentBuilder(self.work).parse(source)
                self.assertEqual(printing.plain(doc['blocks']), 'alpha')
                self.assertEqual(doc['blocks'][0]['t'], wrapper)
        for text in ['- alpha ^id\n- beta ^id', '- alpha ^id\n\n> beta ^id',
                     '> alpha ^id\n\nbeta ^id']:
            self.note('目标.md', text)
            with self.assertRaisesRegex(printing.PrintError, '标识重复'):
                printing.DocumentBuilder(self.work).parse(source)

    def test_review_cutoffs_and_legacy_dates(self):
        cases = [
            ('2026-W48 11.21-11.28 周总结', '实际覆盖至 11 月 28 日（周六）22:00。', '', '20261128-W48'),
            ('2026-W48 周总结', '截至 2026年11月27日', '2026-11-28', '20261127-W48'),
            ('2026-W48 周总结', '实际覆盖至：2026-11-27 17:00', '', '20261127-W48'),
            ('2026-W47 周总结', '', '', '20261121-W47'),
            ('2026-W46 周总结', '', '', '20261115-W46'),
            ('2026-W46 11.08-11.14 周总结', '', '', '20261114-W46'),
            ('2026-W53 12.26-01.02 周总结', '', '', '20270102-W53'),
            ('2026-W53 周总结', '截至12月31日', '2027-01-02', '20261231-W53'),
            ('2026-W48 周总结', '', '2026-11-26', '20261126-W48'),
            ('2026-W51 周总结', '截至12.12已完成初稿', '2026-12-19', '20261219-W51'),
            ('2026-W51 周总结', '截至5.6%浓度', '2026-12-19', '20261219-W51'),
            ('2026-W51 周总结', '截至12.18已完成初稿', '2026-12-19', '20261219-W51'),
            ('2026-W51 周总结', '截至12.18%浓度', '2026-12-19', '20261219-W51'),
            ('2026-W51 周总结', '截至12.12', '2026-12-19', '20261219-W51'),
            ('2026-W51 周总结', '截至12月18日 19:30', '2026-12-19', '20261218-W51'),
            ('2026-W51 周总结', '实际覆盖至：12.18（周五）', '2026-12-19', '20261218-W51'),
            ('2026-W51 周总结', '截至12.32', '2026-12-19', '20261219-W51'),
            ('2026-11 月总结', '截至10月28日', '2026-11-30', '20261130-M11'),
            ('2026-11 月总结', '', '', '20261130-M11'),
        ]
        for name, intro, end, expected in cases:
            with self.subTest(name=name, intro=intro):
                kind = 'weekly' if '周总结' in name else 'monthly'
                metadata = f'period_end: {end}\n' if end else ''
                source = self.note(name + '.md', f'---\nperiod_type: {kind}\n{metadata}---\n'
                                   f'# 回顾\n\n> {intro}\n\n## 正文\n截至 2020-01-01')
                doc = printing.DocumentBuilder(self.work).parse(source)
                self.assertEqual(printing.periodic_print_name(source, doc), expected + '.pdf')

    def test_frontmatter_details_and_callout(self):
        source = self.note('正文.md', '---\ntitle: 属性标题\ntags: [隐藏标签]\n---\n'
                           '<details><summary>补充标题</summary>\n\n完整补充内容。\n\n</details>\n\n'
                           '> [!note]- 提示标题\n> 折叠正文。')
        blocks, title = self.builder.prepare_document(source, 1)
        text = printing.plain(blocks)
        self.assertEqual(title, '属性标题')
        self.assertIn('完整补充内容', text)
        self.assertIn('折叠正文', text)
        self.assertNotIn('隐藏标签', text)
        self.assertTrue(any('begin{printcallout}' in node['c'][1] for node in nodes(blocks, 'RawBlock')))

    def test_heading_and_block_embeds(self):
        self.note('嵌入.md', '# 全文\n## 指定章节\n指定正文。\n### 子节\n子节内容。\n## 其他\n其他正文。\n\n单块内容。 ^target')
        source = self.note('主文.md', '# 主文\n![[嵌入#指定章节]]\n\n![[嵌入#^target]]')
        doc = self.builder.parse(source)
        text = printing.plain(doc['blocks'])
        self.assertIn('指定正文', text)
        self.assertIn('子节内容', text)
        self.assertIn('单块内容', text)
        self.assertNotIn('其他正文', text)
        self.assertNotIn('^target', text)
        self.assertEqual(self.builder.report['embeds'], 2)

    def test_cyclic_embed_fails(self):
        source = self.note('一.md', '![[二]]')
        self.note('二.md', '![[一]]')
        with self.assertRaisesRegex(printing.PrintError, '循环嵌入'):
            self.builder.parse(source)

    def test_missing_and_ambiguous_images(self):
        source = self.note('主文.md', '![[不存在.png]]')
        with self.assertRaisesRegex(printing.PrintError, '缺少资源'):
            self.builder.parse(source)
        for folder in ['甲', '乙']:
            location = self.vault / folder / '图.png'
            location.parent.mkdir()
            Image.new('RGB', (20, 20), 'red').save(location)
        source.write_text('![[图.png]]')
        builder = printing.DocumentBuilder(self.work)
        with self.assertRaisesRegex(printing.PrintError, '多个匹配'):
            builder.parse(source)

    def test_same_image_names_resolve_per_source(self):
        paths = []
        for folder, color in [('甲 空格', 'red'), ('乙', 'blue')]:
            source = self.note(folder + '/正文.md', '![示意图](图%20一.png)')
            image = source.parent / '图 一.png'
            Image.new('RGB', (20, 20), color).save(image)
            paths.extend(node['c'][2][0] for node in nodes(self.builder.parse(source), 'Image'))
        self.assertEqual(len(set(paths)), 2)
        self.assertIn('甲 空格', paths[0])
        self.assertIn('乙', paths[1])

    def test_plain_text_symbols_remain_literal(self):
        source = self.note('原文.txt', '# 标题符号\n[[文本]]\n\n$不是公式$')
        doc = self.builder.parse(source)
        self.assertEqual(len(nodes(doc, 'Math')), 0)
        self.assertEqual(len(nodes(doc, 'Link')), 0)
        self.assertIn('# 标题符号', printing.plain(doc['blocks']))

    def test_explicit_markdown_overrides_txt_extension(self):
        source = self.note('文字.txt', '# Markdown 标题\n\n$E=mc^2$')
        doc = self.builder.parse(source, plain_text=False)
        self.assertEqual(len(nodes(doc, 'Header')), 1)
        self.assertEqual(len(nodes(doc, 'Math')), 1)

    def test_block_identifiers_are_hidden_and_linkable(self):
        source = self.note('块.md', '# 块引用\n\n正文内容。 ^paragraph\n\n[[#^paragraph|回到正文]]')
        blocks, title = self.builder.prepare_document(source, 2)
        self.assertNotIn('^paragraph', printing.plain(blocks))
        anchor = nodes(blocks, 'Div')[0]['c'][0][0]
        link = nodes(blocks, 'Link')[0]['c'][2][0]
        self.assertEqual(link, '#' + anchor)

    def test_math_and_html_table(self):
        source = self.note('公式.md', '$E=mc^2$\n\n'
                           '<table><tr><th>名称</th><th>值</th></tr>'
                           '<tr><td rowspan="2">甲</td><td>一</td></tr>'
                           '<tr><td>二</td></tr></table>')
        doc = self.builder.parse(source)
        self.assertEqual(len(nodes(doc, 'Math')), 1)
        table = nodes(doc, 'Table')[0]
        self.assertEqual(len(table['c'][2]), 2)
        self.assertIn('二', printing.plain(table))

    def test_html_scientific_notation_and_crossing_rowspan(self):
        source = self.note('化学式.md', 'H<sub>2</sub>O 与 x<sup>2</sup>，<em>强调</em><br>下一行。\n\n'
                           '<table><thead><tr><th rowspan="2">合并值</th><th>上行</th></tr></thead>'
                           '<tbody><tr><td>下行</td></tr></tbody></table>')
        doc = self.builder.parse(source)
        self.assertEqual(len(nodes(doc, 'Subscript')), 1)
        self.assertEqual(len(nodes(doc, 'Superscript')), 1)
        self.assertEqual(len(nodes(doc, 'Emph')), 1)
        self.assertEqual(len(nodes(doc, 'LineBreak')), 1)
        table = nodes(doc, 'Table')[0]
        self.assertIn('合并值', printing.plain(table))
        self.assertIn('下行', printing.plain(table))

    def test_wide_table_uses_landscape(self):
        header = '| ' + ' | '.join(f'列{number}' for number in range(1, 8)) + ' |'
        separator = '| ' + ' | '.join(['---'] * 7) + ' |'
        source = self.note('宽表.md', header + '\n' + separator + '\n' + header)
        doc = self.builder.parse(source)
        latex = [node['c'][1] for node in nodes(doc, 'RawBlock')]
        self.assertIn('\\begin{landscape}', latex)
        self.assertIn('\\end{landscape}', latex)

    def test_caption_kept_with_image(self):
        blocks = [{'t': 'Para', 'c': [{'t': 'Image', 'c': [['', [], []], printing.words('图示'), ['a.png', '']]}]},
                  printing.paragraph('图1 原始题注。')]
        result = printing.keep_figures_with_captions(blocks)
        self.assertTrue(result[0]['c'][1].startswith('\\begin{minipage}'))
        self.assertEqual(printing.plain(result).count('原始题注'), 1)

    def test_manual_contents_pages_and_internal_links(self):
        source = self.note('目录.md', '# 回顾\n## 事情目录\n01｜第一件事  \n02｜第二件事\n\n'
                           '## 详情\n### 01｜第一件事\n正文。\n### 02｜第二件事\n[[#01｜第一件事|前文]]')
        blocks, title = self.builder.prepare_document(source, 1)
        self.assertEqual(len(self.builder.report['contents_entries']), 2)
        self.assertTrue(any(link['c'][2][0].startswith('#print-doc-1-heading-') for link in nodes(blocks, 'Link')))

    def test_dynamic_content_requires_static_result(self):
        source = self.note('查询.md', '```dataview\nTABLE status\n```')
        with self.assertRaisesRegex(printing.PrintError, '静态'):
            self.builder.parse(source)

    def test_publish_collision_concurrency_and_input_change(self):
        source = self.note('正文.md', '原内容')
        candidate = self.work / 'document.pdf'
        candidate.write_bytes(b'%PDF-test')
        descriptor = self.work / 'build.json'
        printing.save_json(descriptor, {'candidate': str(candidate), 'pdf_sha256': printing.sha(candidate),
                                       'inputs': {str(source): printing.sha(source)}, 'output_dir': str(self.root / 'out'),
                                       'suggested_filename': '阅读-打印版.pdf', 'pages': 1})
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: printing.publish(descriptor, '测试发布'), range(2)))
        self.assertEqual(len({result['pdf'] for result in results}), 2)
        self.assertTrue(all(Path(result['pdf']).read_bytes() == candidate.read_bytes() for result in results))
        source.write_text('更新内容')
        with self.assertRaisesRegex(printing.PrintError, '来源已变化'):
            printing.publish(descriptor, '此前已检查')


class EndToEndTests(unittest.TestCase):
    def test_real_pdf_fonts_tables_images_math_and_combination(self):
        with tempfile.TemporaryDirectory(prefix='print-pdf-e2e-') as temporary:
            root = Path(temporary)
            first = root / '中文 资料.md'
            rows = '\n'.join(f'| 第{index:03}条 | 表格记录{index:03}与中文内容。 |' for index in range(1, 81))
            first.write_text('# 阅读“测试”\n\n正文包含方正新书宋与 $E=mc^2$。\n\n'
                             '- [x] 已完成\n- [ ] 待核对\n\n'
                             '```python\n# 中文代码\nname = "[[保留示例]]"\n```\n\n'
                             '![示意图](图.png)\n\n图1 示意图说明。\n\n'
                             '| 编号 | 内容 |\n|---|---|\n' + rows, encoding='utf-8')
            Image.new('RGB', (400, 160), '#888888').save(root / '图.png')
            second = root / '第二份.txt'
            second.write_text('第二份资料的独立正文。\n[[纯文本符号]]', encoding='utf-8')
            args = argparse.Namespace(vault=None, landscape_tables=False, title='合订测试',
                                      text_format='auto', sides='duplex', output_dir=str(root / 'out'))
            result = printing.build_one([first, second], args, root / 'build')
            build = json.loads(Path(result['build']).read_text())
            report = json.loads(Path(build['quality_report']).read_text())
            self.assertGreater(result['pages'], 2)
            self.assertEqual(report['missing_text_fragments'], [])
            self.assertEqual(report['missing_glyphs'], [])
            self.assertEqual(report['overfull_boxes'], [])
            self.assertTrue(all(report['fonts'].values()))
            self.assertTrue(any('FZNewShuSong' in name or 'FZXSS--GB4-0' in name for name in report['fonts']))
            pages = PdfReader(result['pdf']).pages
            self.assertIn('阅读“测试”', list(outline_titles(PdfReader(result['pdf']).outline)))
            self.assertIn('第二份资料的独立正文', pages[-1].extract_text())
            self.assertGreater(sum('编号' in page.extract_text() for page in pages), 1)

    def test_cli_stdin_simplex_and_actual_landscape(self):
        with tempfile.TemporaryDirectory(prefix='print-pdf-cli-') as temporary:
            root = Path(temporary)
            wide = root / '宽表.md'
            header = '| ' + ' | '.join(f'项目{number}' for number in range(1, 8)) + ' |'
            separator = '| ' + ' | '.join(['---'] * 7) + ' |'
            wide.write_text('# 宽表资料\n\n> [!note]- 提示\n> 完整提示内容。\n\n'
                            '正文脚注[^one]。\n\n[^one]: 脚注完整内容。\n\n' + header + '\n' + separator + '\n' + header,
                            encoding='utf-8')
            result = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', str(wide),
                                     '--sides', 'simplex', '--work-dir', str(root / 'wide-work'),
                                     '--output-dir', str(root / 'out')], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads(result.stdout)[0]
            reader = PdfReader(output['pdf'])
            self.assertTrue(any(int(page.get('/Rotate', 0)) % 180 == 90 for page in reader.pages))
            self.assertIn('脚注完整内容', ''.join(page.extract_text() for page in reader.pages))
            result = subprocess.run([sys.executable, str(SCRIPT), 'build', '--source', '-', '--title', '粘贴测试',
                                     '--text-format', 'plain', '--sides', 'simplex',
                                     '--work-dir', str(root / 'stdin-work'), '--output-dir', str(root / 'out')],
                                    input='完整的粘贴文字。\n[[保留原始符号]]', capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = json.loads(result.stdout)[0]
            self.assertIn('[[保留原始符号]]', PdfReader(output['pdf']).pages[0].extract_text())


if __name__ == '__main__':
    unittest.main()
