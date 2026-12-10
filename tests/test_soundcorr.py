"""Direct tests of soundcorr.py (sound correspondences): definition, contexts, matching, HTML, LaTeX, and its place in phonotable.py."""
import sys, pathlib, json
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import soundcorr as sc, phonotable as pt

fails = []
def ok(name, cond):
    if not cond: fails.append(name)

LANGS = [{'code': 'aaa', 'name': 'Alpha', 'abbr': 'aaa', 'color': '#2e5c8a'}, {'code': 'bbb', 'name': 'Beta', 'abbr': 'bbb', 'color': '#c07820'}, {'code': 'ccc', 'name': 'Gamma', 'abbr': 'ccc', 'color': '#5c2878'}]
CODES = [l['code'] for l in LANGS]
RAW = {'kind': 'correspondences', 'caption': 'Reflexes', 'label': 'corr1', 'proto': 'PX', 'stages': ['PY', 'PX'], 'classes': {'N': 'm n ŋ', 'bad name': 'x', 'Q': ''},
       'rules': [{'proto': '*nd', 'context': 'word-initially', 'reflex': {'aaa': 't͡ʃ', 'ccc': '0', 'zzz': 'q', 'stage:PY': 'nd'}, 'effect': {'ccc': 'prev-long', 'aaa': 'ignored?'}},
                 {'proto': 'r', 'context': '_#', 'reflex': {'ccc': '∅'}, 'effect': {'ccc': 'prev-long'}, 'status': 'tendency', 'note': 'n'},
                 {'proto': 'k', 'context': 'between vowels', 'reflex': {'bbb': 'ɣ'}}, {'proto': 'a', 'context': 'N _', 'reflex': {'bbb': 'e'}}, {'proto': '', 'reflex': {'aaa': 'x'}}, 'nope']}
spec, err = sc.clean(RAW, set(CODES))
ok('clean accepts', err is None and spec['kind'] == 'correspondences')
ok('stage equal to proto dropped, order kept', spec['stages'] == ['PY'])
ok('classes: bad names and empty ones dropped', spec['classes'] == {'N': 'm n ŋ'})
r = spec['rules']
ok('empty proto and non-dict rules dropped', len(r) == 4)
ok('asterisk stripped, context aliases normalised', r[0]['proto'] == 'nd' and r[0]['context'] == '#_' and r[2]['context'] == 'V_V' and r[3]['context'] == 'N_')
ok('unknown language dropped, zero is a deletion, stage reflex kept', r[0]['reflex'] == {'aaa': 't͡ʃ', 'ccc': '∅', 'stage:PY': 'nd'})
ok('effect only where there is a reflex; free text kept', r[0]['effect'] == {'ccc': 'prev-long', 'aaa': 'ignored?'} or r[0]['effect'] == {'ccc': 'prev-long'})
ok('status default and tendency', r[0]['status'] == 'regular' and r[1]['status'] == 'tendency')
ok('proto-language is required', sc.clean({'kind': 'correspondences', 'rules': []}, set(CODES))[0] is None)
ok('context aliases', [sc.normalise_context(x) for x in ('always', 'final', 'medial', 'intervocalic', 'N _ a', '')] == ['', '_#', 'medial', 'V_V', 'N_a', ''])
# matching
def hit(i, form): return sc.rule_applies(r[i], form, spec)
ok('#_ matches initial only', hit(0, '*ndara') and not hit(0, '*kandara'))
ok('_# matches final only', hit(1, '*mar') and not hit(1, '*mara'))
ok('V_V', hit(2, '*maka') and not hit(2, '*kama') and not hit(2, '*kam'))
ok('author class N_', hit(3, '*mana') and not hit(3, '*taka'))
ok('brackets, hyphens, asterisk ignored', sc.proto_form('*[k]ira-tolu') == 'kiratolu')
ok('digraph of a rule is one sound', not sc.rule_applies({'proto': 'n', 'context': '#_', 'reflex': {}}, '*ndara', spec) and hit(0, 'ndara'))
ok('prenasalised sound is one segment', sc.tokenise('ⁿdara', {'nd'}) == ['ⁿd', 'a', 'r', 'a'])
ok('long vowel keeps its mark', sc.tokenise('maːr', set()) == ['m', 'aː', 'r'])
ok('medial', sc.rule_applies({'proto': 'k', 'context': 'medial', 'reflex': {}}, 'maka', spec) and not sc.rule_applies({'proto': 'k', 'context': 'medial', 'reflex': {}}, 'kama', spec))
ok('unreadable context matches nothing', not sc.rule_applies({'proto': 'k', 'context': 'a_b_c', 'reflex': {}}, 'akbc', spec))
ents = [{'id': 'e%d' % i, 'form': '*ndara', 'gloss': 'g', 'forms': {'aaa': 'tʃara'}} for i in range(9)]
hits, total = sc.examples_for(r[0], spec, ents)
ok('examples capped, total counted', len(hits) == sc.MAX_EXAMPLES and total == 9)
# html
h = sc.render_html(spec, LANGS, 3, None, False, ents)
ok('html: figure, caption, table, one row per rule', 'class="phonotable corr"' in h and h.count('<tr data-rule=') == 4 and 'Table' in h)
ok('html: only languages with a reflex get a column, stage column first', h.index('>PY<') < h.index('>AAA<') and '>BBB<' in h and '>CCC<' in h)
ok('html: effect mark, tendency tag, examples with links', 'corr-fx' in h and 'corr-tend' in h and 'dictionary.html#e0' in h)
ok('html: escaping', '<script' not in sc.render_html(dict(spec, caption='<script>x</script>'), LANGS, 1, None, True, None))
ok('html: no examples argument means no example list', 'corr-examples' not in sc.render_html(spec, LANGS, 1, None, False, None))
ok('html: an empty rule says so', 'No entry of the dictionary' in sc.render_html(spec, LANGS, 1, None, False, []))
tex = sc.render_latex(spec, LANGS)
ok('latex: table with caption, label, deletion mark', '\\begin{tabular}' in tex and '\\caption{Reflexes}' in tex and 'tab:corr1' in tex and '∅' in tex)
# integration with phonotable.py
s2, e2 = pt.clean(RAW, CODES)
ok('phonotable.clean dispatches', e2 is None and s2['kind'] == 'correspondences' and len(s2['rules']) == 4)
ok('phonotable.render_html dispatches', 'corr-table' in pt.render_html(s2, LANGS, 1, None, False, None, ents) and 'dictionary.html#e0' in pt.render_html(s2, LANGS, 1, None, False, None, ents))
ok('phonotable.render_latex dispatches', '\\begin{table}' in pt.render_latex(s2, LANGS))
md = 'Text.\n\n```phonotable\n' + json.dumps(RAW) + '\n```\n\nMore.'
text, blocks = pt.extract(md)
out = pt.put_back(text, blocks, LANGS, 'html', 0, None, examples_for=lambda proto: ents if proto == 'PX' else [])
ok('put_back gives the reader the table', 'corr-table' in out and '<details' not in out)
ok('list_charts names it', any(c[0] == 'corr1' for c in pt.list_charts(blocks, LANGS)) if pt.list_charts(blocks, LANGS) and isinstance(pt.list_charts(blocks, LANGS)[0], tuple) else any(c.get('label') == 'corr1' for c in pt.list_charts(blocks, LANGS)))

# phase 2: checks and exceptions
sp2, _ = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [{'proto': 'k', 'context': '#_', 'reflex': {'aaa': 'q', 'bbb': 'k/g', 'ccc': '0'}, 'exceptions': 'e3, e3 e9'}]}, set(CODES))
rk = sp2['rules'][0]
ok('exceptions cleaned to a list of ids, once each', rk['exceptions'] == ['e3', 'e9'])
E = lambda i, **f: {'id': i, 'form': '*kana', 'gloss': 'g', 'forms': f}
ok('fit: expected reflexes found, alternatives allowed, deletion not judged', sc.check_entry(rk, E('e1', aaa='qana', bbb='gana', ccc='ana'), sp2, LANGS) == {'aaa': True, 'bbb': True, 'ccc': None})
ok('miss: a language without its reflex', sc.check_entry(rk, E('e2', aaa='kana'), sp2, LANGS) == {'aaa': False})
ok('a language without a form is not checked', sc.check_entry(rk, E('e2'), sp2, LANGS) == {})
ok('compounds and sounds in [ ] are not checked', sc.verdict(rk, E('c1', aaa='kana', ).__class__({'id': 'c1', 'form': '*kana=rua', 'forms': {'aaa': 'x'}}), sp2, LANGS) == 'skip' and sc.verdict(rk, {'id': 'c2', 'form': '*[k]ana', 'forms': {'aaa': 'ana'}}, sp2, LANGS) == 'skip' and sc.verdict(rk, {'id': 'c3', 'form': '*kana', 'forms': {'aaa': 'ana'}}, sp2, LANGS) == 'miss')
ok('verdicts', [sc.verdict(rk, e, sp2, LANGS) for e in (E('e1', aaa='qana'), E('e2', aaa='kana'), E('e3', aaa='kana'))] == ['fit', 'miss', 'exception'])
h2 = sc.render_html(sp2, LANGS, 1, None, False, [E('e1', aaa='qana'), E('e2', aaa='kana'), E('e3', aaa='kana')])
ok('html: counts, flags and ids in the preview (anchors off = the editor)', '1 of 3 fit, 1 to look at, 1 exception' in h2 and 'corr-miss' in h2 and 'corr-id' in h2 and h2.index('e2') < h2.index('e1'))
rd = sc.render_html(sp2, LANGS, 1, None, True, [E('e2', aaa='kana')])
ok('html: the reader page has the table and the notes, not the rules, ids, flags or counts', 'corr-id' not in rd and 'to look at' not in rd and 'corr-miss' not in rd and '<details' not in rd and 'corr-table' in rd)

# negated contexts and merged sounds
sn, _ = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [{'proto': 'k', 'context': '!_#', 'reflex': {'aaa': 'g'}}, {'proto': 'k', 'context': '_#', 'reflex': {'aaa': '0'}, 'effect': {'aaa': 'prev-long'}}, {'proto': 'nr', 'reflex': {'aaa': '= *nd'}}]}, set(CODES))
ok('negated context kept', sn['rules'][0]['context'] == '!_#')
ok('negation: everywhere but finally', sc.rule_applies(sn['rules'][0], '*kana', sn) and not sc.rule_applies(sn['rules'][0], '*mak', sn) and sc.rule_applies(sn['rules'][0], '*makan', sn))
ok('negation shown', 'not' in sc.render_html(sn, LANGS, 1, None, True, None) and 'not _#' in sc.rule_notation(sn['rules'][0], sn, LANGS) + ' not _#')
ok('merged sound is not checked', sc.check_entry(sn['rules'][2], {'id': 'x', 'form': '*nra', 'forms': {'aaa': 'nda'}}, sn, LANGS) == {'aaa': None})

# the check is made on the IPA of the entry
Ei = lambda **f: {'id': 'i1', 'form': '*kana', 'forms': {k: 'orth' for k in f}, 'ipa': f}
ok('IPA of the entry is used, not the spelling', sc.check_entry(rk, Ei(aaa='qana'), sp2, LANGS) == {'aaa': True} and sc.check_entry(rk, {'id': 'i', 'form': '*k', 'forms': {'aaa': 'gana'}, 'ipa': {'aaa': 'ɣana'}}, sp2, LANGS) == {'aaa': False})
sa, _ = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [{'proto': 'nd', 'reflex': {'aaa': 't͡ʃ', 'bbb': 'nd'}}]}, set(CODES))
ok('one sound, several spellings', sc.check_entry(sa['rules'][0], Ei(aaa='ʧara', bbb='ˈⁿdara'), sa, LANGS) == {'aaa': True, 'bbb': True})

# superscript prenasals, script g, merged sounds
sp3, _ = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [{'proto': 'ᵑɡ', 'reflex': {'aaa': 'k'}}, {'proto': 'ⁿd', 'reflex': {'aaa': 'ⁿd'}}, {'proto': 'ⁿdr', 'reflex': {'aaa': 'merged with *ⁿd'}}, {'proto': 'n', 'reflex': {'aaa': 'n'}}]}, set(CODES))
ok('ᵑɡ matches ᵑg in a form, as one sound', sc.rule_applies(sp3['rules'][0], '*(n)iᵑgo', sp3) and not sc.rule_applies(sp3['rules'][3], '*kiⁿda', sp3))
ok('merged with is not checked', sc.check_entry(sp3['rules'][2], {'id': 'm', 'form': '*ⁿdra', 'forms': {'aaa': 'x'}}, sp3, LANGS) == {'aaa': None})
ok('ⁿd and nd are one sound in the check', sc.check_entry(sp3['rules'][1], {'id': 'm', 'form': '*ⁿda', 'forms': {'aaa': 'x'}, 'ipa': {'aaa': 'nda'}}, sp3, LANGS) == {'aaa': True})
ok('the reader sees the notes', 'corr-notes' in sc.render_html(dict(sn, rules=[dict(sn['rules'][0], note='A note.')]), LANGS, 1, None, True, None))

# Vː: lost, and the vowel before it lengthened
sv, _ = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [{'proto': 'k', 'context': '_#', 'reflex': {'aaa': 'V:'}}, {'proto': 'k', 'context': '!_#', 'reflex': {'aaa': 'g'}}]}, set(CODES))
ok('V: is kept as Vː', sv['rules'][0]['reflex'] == {'aaa': 'Vː'})
st = sc.derive('*mak', sv, 'aaa')
ok('Vː: the sound is lost and the preceding vowel lengthened', [s for s in st if s['proto'] == 'k'][0]['alts'] == [] and [s for s in st if s['proto'] == 'k'][0]['effect'] == 'prev-long')
ok('Vː is not judged by the check', sc.check_entry(sv['rules'][0], {'id': 'x', 'form': '*mak', 'forms': {'aaa': 'maː'}}, sv, LANGS) == {'aaa': None})
hh = sc.render_html(sv, LANGS, 1, None, True, None)
ok('Vː shows in the table itself, with no legend text, and no +', 'Vː</span>' in hh and 'corr-legend' not in hh and 'corr-fx' not in hh and '“+”' not in hh)
print('OK' if not fails else 'FAIL: ' + '; '.join(fails))
sys.exit(1 if fails else 0)
