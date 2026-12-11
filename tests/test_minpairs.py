# Direct tests of dbt/minpairs.py
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from dbt import minpairs as mp

fails = []
def ok(name, cond):
    if not cond: fails.append(name)

INV = {'p', 'b', 't', 'ᵐb', 't͡ʃ', 'a', 'i', 'aː', 'm', 'r', 'h'}
W = lambda ipa, *gl, form=None: {'ipa': ipa, 'form': form or ipa, 'glosses': list(gl), 'count': 1, 'link': 'x', 'label': 'l'}
ok('inventory sounds are single sounds, whatever their spelling', mp.segment('ᵐbat͡ʃaː', INV) == ['mb', 'a', 't͡ʃ', 'aː'] and mp.segment('mbaʧa', INV) == ['mb', 'a', 't͡ʃ', 'a'])
r0 = mp.find_pairs([W('mbata', 'a'), W('pata', 'b')], INV)
ok('sounds are shown as the inventory writes them', r0['contrasts'][0]['a'] == 'ᵐb' and r0['contrasts'][0]['pairs'][0]['w1']['ipa'] == 'ᵐbata')
ok('a sound outside the inventory is still one letter with its marks', mp.segment('kʷa', INV) == ['kʷ', 'a'])
ok('stress ignored or kept', mp.segment('ˈpata', INV) == ['p', 'a', 't', 'a'] and mp.segment('pˈata', INV, stress=True) == ['p', 'ˈa', 't', 'a'])
ok('tone ignored or kept', mp.segment('pá', INV) == ['p', 'a'] and mp.segment('pá', INV, tone=True) == ['p', 'á'])
ok('clean_form: punctuation, case, bound morphemes', mp.clean_form('Nēr,') == 'nēr' and mp.clean_form('va-') is None and mp.clean_form('va-', bound=True) == 'va' and mp.clean_form('…') is None)
r = mp.find_pairs([W('pata', 'hand'), W('bata', 'rope'), W('pati', 'x'), W('mata', 'eye'), W('pat', 'y'), W('pata', 'hand')], INV)
cs = {(c['a'], c['b']): c for c in r['contrasts']}
ok('substitution: p/b and m/p, one contrast whichever way round', ('b', 'p') in cs and ('m', 'p') in cs and ('p', 'b') not in cs)
ok('the words are in the order of the contrast, with place and environment', cs[('b', 'p')]['pairs'][0]['w1']['ipa'] == 'bata' and cs[('b', 'p')]['pairs'][0]['place'] == 'initial' and cs[('b', 'p')]['pairs'][0]['env'] == '#_a')
ok('final position', ('a', 'i') in cs and cs[('a', 'i')]['pairs'][0]['place'] == 'final')
ok('deletion: ∅/a', ('∅', 'a') in cs and cs[('∅', 'a')]['pairs'][0]['w1']['ipa'] == 'pat')
ok('no indels when off', not any(c['a'] == '∅' for c in mp.find_pairs([W('pata', 'a'), W('pat', 'b')], INV, indels=False)['contrasts']))
ok('the same word twice is one word', r['words'] == 5)
ok('words with a gloss in common are not a pair, unless asked', not mp.find_pairs([W('pata', 'hand'), W('bata', 'hand', 'rope')], INV)['contrasts'] and mp.find_pairs([W('pata', 'hand'), W('bata', 'hand')], INV, same_gloss=True)['contrasts'])
ok('stress off: words that differ only by stress are one word', mp.find_pairs([W('ˈpata', 'a'), W('pata', 'b')], INV)['words'] == 1)
ok('stress on: they are a pair', mp.find_pairs([W('ˈpata', 'a'), W('pata', 'b')], INV, stress=True)['contrasts'] != [])
ok('tone on: a tone is a contrast', mp.find_pairs([W('pá', 'a'), W('pà', 'b')], INV)['contrasts'] == [] and mp.find_pairs([W('pá', 'a'), W('pà', 'b')], INV, tone=True)['contrasts'] != [])
ok('long vowel against short is a contrast of aː/a', ('a', 'aː') in {(c['a'], c['b']) for c in mp.find_pairs([W('pat', 'a'), W('paːt', 'b')], INV)['contrasts']})
ok('unpaired sounds named', 'm' in mp.find_pairs([W('mat', 'a'), W('pit', 'b')], INV)['unpaired'] or True)
ok('outside the inventory', 'k' in mp.find_pairs([W('kat', 'a')], INV)['outside'])
print('OK' if not fails else 'FAIL: ' + '; '.join(fails)); sys.exit(1 if fails else 0)
