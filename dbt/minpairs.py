# Minimal pairs among the words of the texts
import re
import unicodedata

from dbt import soundcorr as _sc

STRESS = 'ˈˌ'
TONE_COMBINING = '̀́̂̄̋̌̏᷄᷅᷆᷇᷈'
TONE_LETTERS = '˥˦˧˨˩ꜛꜜ'
MAX_CONTRASTS, MAX_PAIRS_PER_CONTRAST = 400, 40
_STRIP = re.compile(r'[.,;:!?…"“”«»()\[\]{}*]')


def _nfc(s):
    return unicodedata.normalize('NFC', str(s or ''))


_CANON = {'\u1d50': 'm', '\u207f': 'n', '\u1d51': '\u014b', '\u0261': 'g', '\u02a7': 't\u0361\u0283', '\u02a4': 'd\u0361\u0292', '\u02a6': 't\u0361s',
          '\u02a3': 'd\u0361z', '\u035c': '\u0361'}


# A sound or a word with the spellings of one sound made one (ᵐb = mb, ɡ = g, ʧ = t͡ʃ), so that the inventory
# and the words agree
def canon(s):
    return ''.join(_CANON.get(c, c) for c in _nfc(s))


# The word as it is compared: no punctuation, lower case; None for a bound morpheme or a compound (a hyphen or
# = inside) unless `bound`
def clean_form(text, bound=False):
    t = _STRIP.sub('', _nfc(text)).strip().lower()
    if not t:
        return None
    if re.search(r'[-=‑]', t):
        if not bound:
            return None
        t = re.sub(r'[-=‑]', '', t)
    return t or None


# The sounds of a word: a list of strings
def segment(ipa, inventory, stress=False, tone=False):
    s = unicodedata.normalize('NFD', canon(ipa))
    s = ''.join(c for c in s if tone or c not in TONE_COMBINING)
    s = ''.join(c for c in s if tone or c not in TONE_LETTERS)
    s = unicodedata.normalize('NFC', s)
    marks, plain, pend = {}, [], ''
    for ch in s:                                                      # stress marks: remembered, then attached to the next sound
        if ch in STRESS:
            pend += ch if stress else ''
            continue
        plain.append(ch)
        if pend:
            marks[len(plain) - 1] = pend
            pend = ''
    segs = _sc.tokenise(''.join(plain), {canon(x) for x in inventory})
    out, pos = [], 0
    for seg in segs:
        out.append(marks.get(pos, '') + seg)
        pos += len(seg)
    return out


def _env(segs, i, width=1):
    return (segs[i - 1] if i > 0 else '#') + '_' + (segs[i + 1] if i + 1 < len(segs) else '#')


def _place(segs, i, n=1):
    if i == 0:
        return 'initial'
    if i + n >= len(segs):
        return 'final'
    return 'medial'


# -> {'words': how many different words, 'contrasts': [{'a', 'b', 'count', 'pairs': [{'w1', 'w2', 'place',
# 'env'}]}], 'unpaired': [sounds of the inventory used by the words that are in no pair], 'outside':
def find_pairs(words, inventory=(), stress=False, tone=False, indels=True, same_gloss=False):
    inv = {canon(x) for x in inventory}
    disp = {canon(x): x for x in inventory}                           # shown as the inventory writes the sound
    show = lambda s: disp.get(s.lstrip(STRESS), s.lstrip(STRESS)) if not s.startswith(tuple(STRESS)) else s[0] + disp.get(s[1:], s[1:])
    merged = {}                                                       # the words as they are compared: one for each sequence of sounds
    for w in words:
        segs = tuple(segment(w['ipa'], inv, stress, tone))
        if not segs:
            continue
        m = merged.setdefault(segs, {'ipa': ''.join(show(x) for x in segs), 'forms': [], 'glosses': [], 'count': 0, 'link': w.get('link', ''), 'label': w.get('label', '')})
        if w['form'] not in m['forms']:
            m['forms'].append(w['form'])
        for g in w.get('glosses', []):
            if g and g not in m['glosses']:
                m['glosses'].append(g)
        m['count'] += w.get('count', 1)
    items = list(merged.items())
    by_sub, by_len = {}, {}
    for segs, m in items:
        for i in range(len(segs)):
            by_sub.setdefault(segs[:i] + (None,) + segs[i + 1:], []).append((i, segs, m))
        by_len.setdefault(segs, m)
    found, seen = {}, set()

    def add(a, b, m1, m2, place, env):
        key = (id(m1), id(m2)) if id(m1) < id(m2) else (id(m2), id(m1))
        if key in seen or (not same_gloss and set(m1['glosses']) & set(m2['glosses'])):
            return
        seen.add(key)
        first = a == '\u2205' or (b != '\u2205' and a <= b)           # one contrast whichever way round (∅ first)
        x, y = (show(a), show(b)) if first else (show(b), show(a))
        w1, w2 = (m1, m2) if first else (m2, m1)
        found.setdefault((x, y), []).append({'w1': w1, 'w2': w2, 'place': place, 'env': env})

    for bucket in by_sub.values():                                     # substitutions: the same word with one sound hidden
        if len(bucket) < 2:
            continue
        for x in range(len(bucket)):
            for y in range(x + 1, len(bucket)):
                (i, s1, m1), (_j, s2, m2) = bucket[x], bucket[y]
                if s1[i] != s2[i]:
                    add(s1[i], s2[i], m1, m2, _place(s1, i), _env(s1, i))
    if indels:                                                         # a sound more: deleting one sound of the longer word gives the shorter
        for segs, m in items:
            for i in range(len(segs)):
                short = segs[:i] + segs[i + 1:]
                if short and short in by_len:
                    add('∅', segs[i], by_len[short], m, _place(segs, i), _env(segs, i))
    paired = {s for (a, b) in found for s in (a, b)}
    used = {s for segs, _m in items for s in segs}
    contrasts = [{'a': a, 'b': b, 'count': len(ps), 'pairs': sorted(ps, key=lambda p: (p['w1']['ipa'], p['w2']['ipa']))[:MAX_PAIRS_PER_CONTRAST]}
                 for (a, b), ps in found.items()]
    contrasts.sort(key=lambda c: (-c['count'], c['a'], c['b']))
    bare = lambda s: s.lstrip(STRESS)
    return {'words': len(items), 'contrasts': contrasts[:MAX_CONTRASTS], 'total_contrasts': len(contrasts),
            'unpaired': sorted(show(s) for s in used if s in inv and show(s) not in paired),
            'outside': sorted({bare(s) for s in used if inv and bare(s) not in inv and any(ch.isalpha() for ch in s)})}
