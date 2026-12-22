import importlib.util,json,os,shutil,tempfile,unittest,re,unicodedata
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lib_print',Path(__file__).resolve().parents[1]/'scripts/lib_print.py')
lp=importlib.util.module_from_spec(spec);spec.loader.exec_module(lp)

class Workflow(unittest.TestCase):
 def setUp(self):
  self.tmp=Path(tempfile.mkdtemp(prefix='lib-print-test-'));self.vault=self.tmp/'vault';self.vault.mkdir()
  (self.vault/'LIBVAULT-PROFILE.json').write_text('{"profile":"print-reading-v1"}')
  self.folder=self.vault/'01 Sources/2026/2026-11/2026-11-06/Fixture';self.folder.mkdir(parents=True)
  self.rc=self.folder/'RC - Fixture.md';self.md=self.folder/'MD - Fixture.md'
  self.rc.write_text('---\ntype: reference_card\ndoc_type: paper\ntitle: "Fixture 阅读验证"\nreading_plan: 精读\nlabels: [保留]\nindex: [项目]\n---\n\n中文简介。\n\n- 点评：我的笔记不能改变。\n')
  self.md.write_text('# Fixture 阅读验证\n\n# Abstract / 摘要\n\nThe pressure increases with the particle volume fraction.\n\n译文：压力随颗粒体积分数增加。\n\n$$\nP = \\rho g h \\tag{1}\n$$\n\n<table><thead><tr><th rowspan="2">Group<br>组别</th><th colspan="2">Values<br>数值</th></tr></thead><tbody><tr><td>A<br>甲</td><td>B<br>乙</td></tr><tr><td>x</td><td>$\\alpha$</td><td>2</td></tr></tbody></table>\n\n<details>duplicate OCR</details>\n\n# References\n\nOriginal Citation 2024.\n')
 def tearDown(self): shutil.rmtree(self.tmp)
 def mkbuild(self,name='build'):
  return lp.build(self.vault,self.rc,self.tmp/name)
 def publish(self,b): return lp.publish(self.vault,b['build'],'Test visual review: A4, Chinese, equation and merged cells inspected.')
 def test_01_table_spans_math_and_details(self):
  report={'hidden_ocr_blocks':0,'tables':0,'images':0,'math_blocks':0,'inline_math':0}
  ast=lp.parse_source(self.vault,self.md,report)
  table=next(b for b in ast['blocks'] if b['t']=='Table')
  first=table['c'][4][0][3][0][1]
  self.assertEqual(first[0][2],2);self.assertEqual(first[1][3],2)
  self.assertEqual(report['hidden_ocr_blocks'],1);self.assertGreaterEqual(report['inline_math'],1)
  self.assertEqual(report['math_blocks'],1)
  self.assertNotIn('duplicate OCR',json.dumps(ast))
 def test_02_missing_translation_rejected(self):
  self.md.write_text(self.md.read_text().replace('译文：压力随颗粒体积分数增加。',''))
  with self.assertRaisesRegex(lp.PrintError,'未翻译'): self.mkbuild()
  self.assertFalse((self.vault/lp.MANIFEST).exists())
 def test_03_chapter_scope_required_and_sorted(self):
  self.rc.write_text(self.rc.read_text().replace('doc_type: paper','doc_type: book'))
  with self.assertRaisesRegex(lp.PrintError,'精读范围'):lp.doc_spec(self.vault,self.rc)
  (self.folder/'chap.01 - First.md').write_text('# 第一章\n\n中文第一章。')
  (self.folder/'chap.02 - Second.md').write_text('# 第二章\n\n中文第二章。')
  self.rc.write_text(self.rc.read_text()+'\n## 精读范围\n- [[chap.02 - Second]]\n- [[chap.01 - First]]\n')
  s=lp.doc_spec(self.vault,self.rc)
  self.assertEqual([Path(x).name for x in s['source_paths']],['chap.01 - First.md','chap.02 - Second.md'])
 def test_04_build_publish_version_and_snapshot(self):
  b=self.mkbuild();self.assertGreater(b['pages'],0)
  with self.assertRaises(lp.PrintError):lp.publish(self.vault,b['build'],'')
  first=self.publish(b);old=self.vault/first['pdf_path'];self.assertTrue(old.exists())
  self.assertIn('点评：我的笔记不能改变',self.rc.read_text())
  self.assertEqual(self.mkbuild('same')['result'],'unchanged')
  snap=self.tmp/'snapshot.json';lp.snapshot(self.vault,snap)
  self.md.write_text(self.md.read_text().replace('压力随颗粒体积分数增加。','压力随颗粒体积分数增加。此版本增加说明。'))
  self.assertEqual(lp.queue(self.vault)[0]['state'],'需更新')
  b2=self.mkbuild('build2');second=self.publish(b2);self.assertEqual(second['version'],2)
  new=self.vault/second['pdf_path']
  with self.assertRaises(lp.PrintError):lp.confirm_printed(self.vault,snap,False)
  confirm=lp.confirm_printed(self.vault,snap,True)
  self.assertEqual(len(confirm['moved']),1);self.assertFalse(old.exists());self.assertTrue(new.exists())
  printed=self.vault/confirm['moved'][0];self.assertTrue(printed.exists())
  self.assertIn(confirm['moved'][0],self.rc.read_text());self.assertIn(second['pdf_path'],self.rc.read_text())
  self.assertEqual(lp.confirm_printed(self.vault,snap,True)['result'],'already_confirmed')
  man=lp.load_manifest(self.vault);versions=next(iter(man['documents'].values()))['versions']
  self.assertIsNotNone(versions[0]['printed_at']);self.assertIsNone(versions[1]['printed_at'])
 def test_05_source_changes_before_publish_rejected(self):
  b=self.mkbuild();self.md.write_text(self.md.read_text()+'\n新增中文。\n')
  with self.assertRaisesRegex(lp.PrintError,'变化'):self.publish(b)
  self.assertFalse((self.vault/lp.MANIFEST).exists())
 def test_06_transaction_failure_restores_sources_and_notes(self):
  src=self.vault/'move.pdf';src.write_bytes(b'test pdf placeholder')
  dest=lp.UNPRINTED/'move.pdf';note=self.vault/'note.md';note.write_text('before')
  original=lp.atomic_bytes;failed=False
  def flaky(p,b):
   nonlocal failed
   if Path(p).resolve()==note.resolve() and not failed:
    failed=True;raise OSError('injected write failure')
   return original(p,b)
  with patch.object(lp,'atomic_bytes',side_effect=flaky):
   with self.assertRaises(OSError):lp.journal_transaction(self.vault,{'note.md':b'after'},[(src,dest)],'test')
  self.assertEqual(note.read_text(),'before');self.assertTrue(src.exists());self.assertFalse((self.vault/dest).exists())
  js=list((self.vault/'98 Logs/Print/transactions').glob('*/journal.json'))
  self.assertEqual(json.loads(js[0].read_text())['state'],'rolled_back')
 def test_07_snapshot_tampering_and_missing_image_rejected(self):
  b=self.mkbuild();p=self.publish(b);snap=self.tmp/'snapshot.json';lp.snapshot(self.vault,snap)
  output=self.vault/p['pdf_path'];output.write_bytes(output.read_bytes()+b'changed')
  with self.assertRaisesRegex(lp.PrintError,'更新'):lp.confirm_printed(self.vault,snap,True)
  self.assertTrue(output.exists())
  self.md.write_text(self.md.read_text()+'\n![](images/missing.png)\n')
  with self.assertRaisesRegex(lp.PrintError,'缺少图片'):lp.fingerprint(self.vault,lp.doc_spec(self.vault,self.rc))
 def test_08_pure_chinese_and_protected_markers(self):
  self.md.write_text('# 中文测试\n\n# 摘要\n\n这是已整理的中文正文，温度为 300 K。\n\n$$E=mc^2 \\tag{2}$$\n')
  b=self.mkbuild();self.assertGreater(b['pages'],0)
  self.assertEqual(json.loads(Path(b['quality_report']).read_text())['translation_issues'],[])

 def test_09_recovery_preflight_does_not_rewrite_rc_on_bad_pdf(self):
  src=self.vault/'staging.pdf';src.write_bytes(b'pdf-before');dst=lp.UNPRINTED/'saved.pdf'
  note=self.vault/'note.md';note.write_text('before')
  jp=Path(lp.journal_transaction(self.vault,{'note.md':b'after'},[(src,dst)],'test'))
  journal=json.loads(jp.read_text());journal['state']='prepared';jp.write_text(json.dumps(journal))
  (self.vault/dst).write_bytes(b'manually changed PDF')
  with self.assertRaisesRegex(lp.PrintError,'目标已改变'):lp.recover(self.vault,jp)
  self.assertEqual(note.read_text(),'after')
  self.assertEqual((self.vault/dst).read_bytes(),b'manually changed PDF')
 def test_10_recovery_does_not_overwrite_later_manual_note(self):
  src=self.vault/'staging.pdf';src.write_bytes(b'pdf-before');dst=lp.UNPRINTED/'saved.pdf'
  note=self.vault/'note.md';note.write_text('before')
  jp=Path(lp.journal_transaction(self.vault,{'note.md':b'after'},[(src,dst)],'test'))
  journal=json.loads(jp.read_text());journal['state']='prepared';jp.write_text(json.dumps(journal))
  note.write_text('later user edit')
  with self.assertRaisesRegex(lp.PrintError,'事务后已被改动'):lp.recover(self.vault,jp)
  self.assertEqual(note.read_text(),'later user edit');self.assertTrue((self.vault/dst).exists())
 def test_11_target_creation_race_does_not_overwrite(self):
  src=self.vault/'staging.pdf';src.write_bytes(b'candidate');dst=lp.UNPRINTED/'saved.pdf'
  note=self.vault/'note.md';note.write_text('before');original=lp.os.link
  def competing_link(source,target):
   Path(target).write_bytes(b'external competing file')
   return original(source,target)
  with patch.object(lp.os,'link',side_effect=competing_link):
   with self.assertRaises(lp.PrintError):lp.journal_transaction(self.vault,{'note.md':b'after'},[(src,dst)],'test')
  self.assertEqual(note.read_text(),'before')
  self.assertEqual((self.vault/dst).read_bytes(),b'external competing file')
  self.assertEqual(src.read_bytes(),b'candidate')
 def test_12_preimage_guard_and_snapshot_rendering(self):
  note=self.vault/'note.md';note.write_text('new user edit')
  with self.assertRaisesRegex(lp.PrintError,'准备提交时已被改动'):
   lp.journal_transaction(self.vault,{'note.md':b'generated from old note'},[],'test',{'note.md':lp.sha_bytes(b'old note')})
  self.assertEqual(note.read_text(),'new user edit')
  original_text=self.md.read_text();original_run=lp.run
  def concurrent_change(cmd,input=None,cwd=None):
   # Snapshot copying precedes all Pandoc calls. Source A -> B -> A while
   # rendering must still render the immutable snapshot A.
   self.md.write_text(original_text.replace('pressure increases','different source text'))
   value=original_run(cmd,input,cwd)
   if '-s' in cmd: self.md.write_text(original_text)
   return value
  with patch.object(lp,'run',side_effect=concurrent_change):b=self.mkbuild()
  builddir=Path(b['build']).parent
  snap=builddir/'input_snapshot'/self.md.relative_to(self.vault)
  self.assertEqual(snap.read_text(),original_text)
  self.assertIn('pressure', (builddir/'document.json').read_text())
  self.assertNotIn('different source text',(builddir/'document.json').read_text())

 def test_13_mixed_label_image_is_bounded_and_keeps_caption(self):
  from PIL import Image
  folder=self.folder/'images';folder.mkdir();Image.new('RGB',(200,120),'white').save(folder/'plot.png')
  self.md.write_text('# 测试 / Test\n\n# Abstract / 摘要\n\nThis experiment validates the particle force balance.\n\n译文：此实验检验颗粒力平衡。\n\nStresses / 应力\n![](images/plot.png)\n\nFigure 1: A simple plot with pressure measurements.\n\n译文：图1：压力测量示意图。\n')
  b=self.mkbuild();report=json.loads(Path(b['quality_report']).read_text())
  self.assertEqual(report['overfull_boxes'],[]);self.assertEqual(report['images'],1)
  latex=(Path(b['build']).parent/'document.tex').read_text()
  self.assertIn('\\begin{figure}[!htbp]',latex)
  import pdfplumber
  with pdfplumber.open(b['pdf']) as pdf:
   page=next(p for p in pdf.pages if p.images)
   self.assertEqual(len(page.images),1)
   self.assertLessEqual(page.images[0]['width'],164*72/25.4+1)
   self.assertIn('Stresses',page.extract_text())
   self.assertIn('Figure1:',re.sub(r'\s+','',page.extract_text()))
  self.assertLess(latex.index('Figure 1:'),latex.index('\\end{figure}'))
  self.assertLess(latex.index('\\begin{figure}[!htbp]'),latex.index('Stresses'))
  self.assertLess(latex.index('Stresses'),latex.index('\\includegraphics[width='))

 def test_14_short_table_intro_stays_with_first_table_rows(self):
  self.md.write_text('# Test / 测试\n\n# NOMENCLATURE / 符号说明\n\nLatin Symbols\n\n译文：拉丁字母符号。\n\n<table><tr><td>x</td><td>Position<br>位置</td></tr></table>\n\nSub/superscripts\n\n译文：上、下标。\n\n<table><tr><td>p</td><td>Particle<br>颗粒</td></tr></table>\n')
  b=self.mkbuild();report=json.loads(Path(b['quality_report']).read_text())
  self.assertEqual(report['role_counts']['nomenclature_entries'],2)
  import pdfplumber
  with pdfplumber.open(b['pdf']) as pdf:
   text=' '.join(p.extract_text() for p in pdf.pages)
   self.assertIn('Position',text);self.assertIn('Particle',text)
   self.assertIn('LatinSymbols',re.sub(r'\s+','',text));self.assertIn('Sub/superscripts',text)
   chars=[c for p in pdf.pages for c in p.chars if c['text'] in ['x','p'] and c['top']>60]
   self.assertTrue(any(abs(c['size']-9)<0.1 for c in chars))

 def test_17_four_panels_form_two_by_two_not_a_vertical_stack(self):
  from PIL import Image
  import pdfplumber
  folder=self.folder/'images';folder.mkdir()
  for i,size in enumerate([(500,300),(1000,600),(500,300),(1000,600)]):Image.new('RGB',size,(220+i*8,230,240)).save(folder/f'p{i}.png')
  self.md.write_text('# 图组测试\n\n'+ '\n\n'.join(f'![](images/p{i}.png)' for i in range(4))+'\n\nFigure 1: Four related panels.\n\n译文：图1：四个相关分图。\n')
  b=self.mkbuild()
  with pdfplumber.open(b['pdf']) as pdf:
   page=next(p for p in pdf.pages if len(p.images)==4)
   boxes=sorted(page.images,key=lambda x:(round(x['top']),x['x0']))
   self.assertAlmostEqual(boxes[0]['top'],boxes[1]['top'],delta=1)
   self.assertAlmostEqual(boxes[2]['top'],boxes[3]['top'],delta=1)
   self.assertGreater(boxes[1]['x0']-boxes[0]['x0'],200)
   self.assertGreater(boxes[2]['top']-boxes[0]['top'],100)
   self.assertAlmostEqual(boxes[0]['width'],boxes[1]['width'],delta=1)
   self.assertEqual(re.sub(r'\s+','',page.extract_text()).count('Figure1:'),1)

 def test_18_roles_have_measured_font_sizes_and_math_is_not_shrunk(self):
  import pdfplumber
  self.md.write_text('# 标题\n\n# Abstract / 摘要\n\nUniqueEnglish paragraph retains every scientific claim.\n\n译文：中文正文保留每个科学结论。\n\n$$E=mc^2 \\tag{1}$$\n\n# REFERENCES / 参考文献\n\nUniqueReference Author 2024, Complete bibliographic record.\n')
  b=self.mkbuild()
  with pdfplumber.open(b['pdf']) as pdf:
   words=[w for p in pdf.pages for w in p.extract_words(extra_attrs=['size'])]
   for word,size in [('UniqueEnglish',10),('UniqueReference',8.5),('中文正文保留每个科学结论。',11.5)]:
    matches=[w for w in words if word in w['text']]
    if word.startswith('中文'):matches=[w for w in words if '中文正文' in w['text']]
    self.assertTrue(matches,word)
    self.assertAlmostEqual(matches[0]['size'],size,delta=0.1)
   math=[c for p in pdf.pages for c in p.chars if unicodedata.normalize('NFKC',c['text'])=='E' and 'Math' in c['fontname']]
   self.assertTrue(math);self.assertGreater(math[0]['size'],11.25)

 def test_19_detached_panel_letters_are_not_renumbered(self):
  from PIL import Image
  from pypdf import PdfReader
  folder=self.folder/'images';folder.mkdir();Image.new('RGB',(500,300),'white').save(folder/'one.png')
  self.md.write_text('# 分图测试\n\n(a)  \n![](images/one.png)\n\n(c)  \n![](images/one.png)\n\nFigure 1: Two panels labelled a and c.\n\n译文：两个保留原标记的分图。\n')
  b=self.mkbuild();text=' '.join(p.extract_text() for p in PdfReader(b['pdf']).pages)
  self.assertIn('(a)',text);self.assertIn('(c)',text);self.assertNotIn('(b)',text)

 def test_15_inline_math_edge_spaces_and_protected_code(self):
  source=r'正文 $B o _ { m } = 4 4 $ 与 $ x $，费用 $20 and $30。'+'\n'+r'`$B o _ { m } = 4 4 $`'+'\n'+r'$$ B o _ { m } = 4 4 $$'+'\n'+r'```latex'+'\n'+r'$B o _ { m } = 4 4 $'+'\n```\n'
  fixed,changes=lp.normalize_inline_math_edges(source)
  self.assertIn('$B o _ { m } = 4 4$',fixed);self.assertIn('$x$',fixed)
  self.assertIn('`$B o _ { m } = 4 4 $`',fixed)
  self.assertIn('$$ B o _ { m } = 4 4 $$',fixed)
  self.assertIn('费用 $20 and $30',fixed)
  self.assertEqual(len(changes),2)
  self.md.write_text('# 中文测试\n\n# 摘要\n\n这是已整理的中文正文，$B o _ { m } = 4 4 $ 为给定条件。\n')
  b=self.mkbuild();report=json.loads(Path(b['quality_report']).read_text())
  self.assertEqual(len(report['normalized_inline_math_edges']),1)
  self.assertEqual(report['raw_math_leaks'],[])

 def test_16_isolated_page_footer_keeps_paragraph_boundaries(self):
  from PIL import Image
  folder=self.folder/'images';folder.mkdir();Image.new('RGB',(200,120),'white').save(folder/'plot.png')
  self.md.write_text('# 测试\n\n$$E=mc^2 \\tag{A5}$$\n\n1006 A24-19\n\n![](images/plot.png)\n')
  report={'hidden_ocr_blocks':0,'tables':0,'images':0,'math_blocks':0,'inline_math':0}
  ast=lp.parse_source(self.vault,self.md,report)
  mathblocks=[b for b in ast['blocks'] if b['t']=='Para' and len(b['c'])==1 and b['c'][0]['t']=='Math']
  self.assertEqual(len(mathblocks),1)
  self.assertNotIn('_lib_print_figure_label',mathblocks[0])
  self.assertEqual(report['hidden_source_page_footers'],['1006 A24-19'])



 def test_20_mixed_embedded_and_detached_labels_keep_panels_near_top(self):
  from PIL import Image
  import pdfplumber
  folder=self.folder/'images';folder.mkdir()
  Image.new('RGB',(500,300),'white').save(folder/'one.png')
  self.md.write_text('# 图组测试\n\n![](images/one.png)\n\n(b)  \n![](images/one.png)\n\nFigure 1: Two related panels.\n\n译文：两个相关分图。\n')
  result=self.mkbuild()
  with pdfplumber.open(result['pdf']) as pdf:
   page=next(page for page in pdf.pages if len(page.images)==2)
   left,right=sorted(page.images,key=lambda image:image['x0'])
   self.assertLess(abs(left['top']-right['top']),20)
   self.assertGreater(right['x0']-left['x0'],200)

if __name__=='__main__': unittest.main(verbosity=2)
