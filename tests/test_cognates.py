"""Direct tests of cognates.py: carrying a proto-form into a language by the table, and suggesting the entries whose consonants fit a word."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import soundcorr as sc, cognates as cg

fails = []
def ok(name, cond):
    if not cond: fails.append(name)

CODES = {'aaa', 'bbb'}
R = lambda proto, aaa=None, bbb=None, ctx='', eff=None, note='': {'proto': proto, 'context': ctx, 'reflex': {k: v for k, v in (('aaa', aaa), ('bbb', bbb)) if v is not None}, 'effect': eff or {}, 'status': 'regular', 'note': note}
spec, err = sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [
    R('k', 'ɣ', 'ɣ', '!_#'), R('k', 'ɣ', '∅', '_#', {'bbb': 'prev-long'}), R('t', 't', 't/s'), R('ⁿd', 'ⁿd', 't͡ʃ', '!_#'), R('ⁿd', 'n', 't͡ʃ', '_#'),
    R('ⁿdr', 'merged with *ⁿd', 'merged with *ⁿd'), R('r', 'r', 'j', '_#'), R('m', 'm', 'm')]}, CODES)
assert err is None, err
INV = {'ɣ', 'ⁿd', 't͡ʃ', 't', 's', 'n', 'm', 'r', 'j', 'k', 'a', 'i', 'ɪ', 'ɪː', 'u'}
d = {s['proto']: s for s in sc.derive('*kita', spec, 'bbb')}
ok('a sound with a rule becomes its reflex, an unlisted consonant stays', d['k']['alts'] == ['ɣ'] and d['t']['alts'] == ['t', 's'] and d['i']['vowel'])
st = sc.derive('*mak', spec, 'bbb')
ok('final context: lost, with its effect', [s for s in st if s['proto'] == 'k'][0]['alts'] == [] and [s for s in st if s['proto'] == 'k'][0]['effect'] == 'prev-long')
ok('merged with: the other sound’s reflex here', sc.derive('*ⁿdra', spec, 'bbb')[0]['alts'] == ['t͡ʃ'] and sc.derive('*ⁿdra', spec, 'aaa')[0]['alts'] == ['ⁿd'])
ok('a language the rule does not mention keeps the sound', sc.derive('*ka', sc.clean({'kind': 'correspondences', 'proto': 'PX', 'rules': [R('k', 'ɣ')]}, CODES)[0], 'bbb')[0]['alts'] == ['k'])
ok('predicted consonants, with the alternative t/s', sorted(c for c, _ in cg.predicted(sc.derive('*kita', spec, 'bbb'), INV)) == [('ɣ', 's'), ('ɣ', 't')])
ok('vowels and length do not count', cg.consonants('ɣɪː', INV) == ('ɣ',) and cg.consonants('ɣɪt͡ʃ', INV) == ('ɣ', 't͡ʃ'))
ok('explanations: only what changes, with the context', cg.explain(sc.derive('*kita', spec, 'bbb'), spec) == ['*k > ɣ (not _#)', '*t > t/s'])
E1 = {'id': 'e1', 'form': '*kita', 'gloss': 'that', 'forms': {'bbb': 'gin'}}
E2 = {'id': 'e2', 'form': '*mak', 'gloss': 'fish', 'forms': {}}
E3 = {'id': 'e3', 'form': '*kita=rua', 'gloss': 'we', 'forms': {}}
E4 = {'id': 'e4', 'form': '*kita', 'gloss': 'that', 'forms': {}}
s = cg.suggest('ɣɪs', 'bbb', [E1, E2, E3, E4], spec, INV)
ok('suggests the entry without a form of its own, whose consonants fit (t/s)', [x['entry']['id'] for x in s] == ['e4'])
ok('an entry with a form of its own, or a compound, is not suggested', all(x['entry']['id'] not in ('e1', 'e3') for x in s))
ok('a final consonant lost by the table', [x['entry']['id'] for x in cg.suggest('maː', 'bbb', [E2], spec, INV, min_consonants=1)] == ['e2'])
ok('too few consonants: nothing is suggested', cg.suggest('ɣa', 'bbb', [E4], spec, INV) == [])
ok('different consonants: no suggestion', cg.suggest('ɣɪm', 'bbb', [E4], spec, INV) == [])

# from a form of another language
EN = lambda i, g, **f: {'id': i, 'gloss': g, 'forms': f, 'ipa': dict(f)}
vs = cg.via('ɣɪt͡ʃ', 'bbb', [EN('v1', 'that', aaa='ɣin'), EN('v2', 'x', aaa='ɣim'), EN('v3', 'y', aaa='ɣinr', bbb='z')], spec, {'aaa': INV, 'bbb': INV})
ok('the entry without a form in the language is suggested from the form in another', [x['entry']['id'] for x in vs] == ['v1'] and vs[0]['from'] == 'aaa')
ok('with the sound changes', any('ⁿd' in s or 'n' in s for s in vs[0]['steps']) and vs[0]['complete'] is False)
ok('an entry that already has a form in the language, or other consonants, is not suggested', all(x['entry']['id'] not in ('v2', 'v3') for x in vs))

# the glossed words of the texts, in other languages, are suggested through the table (no etymon needed)
POOL = [{'id': 'text:aaa:mete', 'gloss': 'eel', 'forms': {'aaa': 'mete'}, 'ipa': {'aaa': 'mete'}}, {'id': 'text:aaa:kata', 'gloss': 'fish', 'forms': {'aaa': 'kata'}, 'ipa': {'aaa': 'kata'}}]
INV2 = INV | {'e'}
vt = cg.via('mete', 'bbb', POOL, spec, {'aaa': INV2, 'bbb': INV2}, limit=None)
ok('the gloss of the same word in another language is suggested', [x['entry']['gloss'] for x in vt] == ['eel'] and vt[0]['from'] == 'aaa')
print('OK' if not fails else 'FAIL: ' + '; '.join(fails)); sys.exit(1 if fails else 0)
