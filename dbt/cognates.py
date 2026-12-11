# Cognate suggestions for a word of a text, from the sound correspondences
import itertools
import re

from dbt import minpairs as _mp
from dbt import soundcorr as _sc

MAX_CANDIDATES = 12
MAX_SUGGESTIONS = 6


# The consonants of a word, as comparable sounds (length and tone marks do not count)
def consonants(ipa, inventory):
    out = []
    for s in _mp.segment(ipa, inventory):
        s = s.replace('ː', '')
        if s and not _sc.is_vowel(s):
            out.append(s)
    return tuple(out)


# [(consonants, complete)]: what the consonants of the word should be, for each way the table allows (t/s:
# two); `complete` is False when a consonant of the proto-form has no rule in the table (it is assumed to
def predicted(steps, inventory):
    options = []
    for st in steps:
        if st['vowel'] and not st['listed']:
            continue
        opts = []
        for alt in (st['alts'] or [None]):                         # a lost sound has no alternative: it adds nothing
            if alt is None:
                opts.append(())
                continue
            cons = consonants(alt, inventory)
            opts.append(cons)
        options.append(opts)
    complete = all(st['listed'] or st['vowel'] for st in steps)
    out = []
    for combo in itertools.islice(itertools.product(*options), MAX_CANDIDATES):
        out.append((tuple(c for part in combo for c in part), complete))
    return out


# The sound changes that apply, as short texts: ['*k > ɣ (not _#)', '*t > t͡ʃ']; only the sounds that change
def explain(steps, spec):
    out = []
    for st in steps:
        if not st['listed'] or st['alts'] == [st['proto']]:
            continue
        txt = f'*{st["proto"]} > ' + ('/'.join(st['alts']) or '∅')
        where = _sc.where_text(st['context']) if st['context'] else ''
        if where:
            txt += f' ({where})'
        if st['effect']:
            txt += f', {_sc.effect_text(st["effect"])}'
        if txt not in out:
            out.append(txt)
    return out


# The entries whose proto-form gives the word's consonants in language `code`: [{'entry': the entry, 'steps':
# [...], 'complete': bool}]
def suggest(word_ipa, code, entries, spec, inventory, min_consonants=2):
    target = consonants(word_ipa, inventory)
    if len(target) < min_consonants:
        return []
    out = []
    for e in entries:
        if e['forms'].get(code) or re.search(r'[=\-]', e['form'].lstrip('*')):
            continue
        steps = _sc.derive(e['form'], spec, code)
        for cons, complete in predicted(steps, inventory):
            if cons == target:
                out.append({'entry': e, 'steps': explain(steps, spec), 'complete': complete})
                break
    out.sort(key=lambda s: (not s['complete'], -len(s['steps'])))
    return out[:MAX_SUGGESTIONS]


# ── from a form of another language, when the entry has no proto-form ──
MAX_COMBOS = 400


def _alts(rule, code):
    r = rule['reflex'].get(code)
    if r is None:
        return [rule['proto']]
    if r in (_sc.NULL, _sc.LENGTH):
        return []
    if re.match(r'\s*(=|merged with)', r):
        return None                                                   # a merger: the other sound's rule says it
    return [x.strip() for x in r.split('/') if x.strip()]


# {consonant of `a`: {consonants of `b` that it corresponds to: [proto-sounds that give both]}}: the table
# read from one language to another
def _cmap(spec, a, b, inventories):
    inv_a, inv_b, out = inventories.get(a, set()), inventories.get(b, set()), {}
    for r in spec['rules']:
        alts_a, alts_b = _alts(r, a), _alts(r, b)
        if alts_a is None or alts_b is None:
            continue
        for alt_a in alts_a:
            for c in consonants(alt_a, inv_a):
                opts = out.setdefault(c, {})
                for alt in (alts_b or [None]):
                    opts.setdefault(() if alt is None else consonants(alt, inv_b), []).append(r['proto'])
    return out


# The entries that have a form in another language (`a`) and none in language `b`, whose consonants, carried
# from `a` to `b` through the table (each consonant of `a` goes back to the proto-sounds that give it in
def via(word_ipa, b, entries, spec, inventories, min_consonants=2, limit=MAX_SUGGESTIONS):
    inv_b = inventories.get(b, set())
    target = consonants(word_ipa, inv_b)
    if len(target) < min_consonants:
        return []
    maps, out = {}, []
    for e in entries:
        if e['forms'].get(b):
            continue
        for a, form in e['forms'].items():
            if a == b or not form or not e.get('ipa', {}).get(a):
                continue
            if a not in maps:
                maps[a] = _cmap(spec, a, b, inventories)
            skeleton = consonants(e['ipa'][a], inventories.get(a, set()))
            if len(skeleton) < min_consonants:
                continue
            choices = [(c, maps[a].get(c) or {(c,): []}) for c in skeleton]    # a sound the table does not know is assumed kept
            hit = None
            for combo in itertools.islice(itertools.product(*[list(o.items()) for _c, o in choices]), MAX_COMBOS):
                if tuple(x for key, _p in combo for x in key) == target:
                    hit = combo
                    break
            if hit:
                steps = []
                for (c, _o), (key, protos) in zip(choices, hit):
                    if protos:
                        txt = f'*{protos[0]}: {a} {c} ~ {b} {"".join(key) or chr(0x2205)}'
                        if txt not in steps:
                            steps.append(txt)
                out.append({'entry': e, 'from': a, 'form': form, 'steps': steps, 'complete': False})
                break
    return out if limit is None else out[:limit]
