"""
Sound correspondences for the grammar: a table that says, for each sound of a proto-language, what it became in each language of the project
(and in the intermediate proto-languages, if the author names some), and where: always, word-initially, between vowels ...

It is one more kind of phonological table (`kind: "correspondences"`), written into a section as the same fenced block the other charts use:

    ```phonotable
    {"kind": "correspondences", "caption": "Reflexes of PTB consonants", "label": "corr-cons", "proto": "PTB", "stages": [],
     "classes": {"N": "m n ŋ"},
     "rules": [{"proto": "*nd", "context": "#_", "reflex": {"drg": "t͡ʃ", "lkn": "r"}, "effect": {"lkn": "prev-long"}, "status": "regular", "note": ""}]}
    ```

Contexts: "" (always), `#_` (word-initially), `_#` (word-finally), `medial`, `V_V`, `C_C`, or anything of the form `left_right` made of `#`,
the classes C and V, the author's own classes (N = m n ŋ) and sounds (`_a`, `r_`, `N_#`). An effect on the neighbours is `prev-long` (the preceding
vowel is lengthened), `next-long`, or a sentence of the author's own. The reflex "∅" is a deletion.

The rules are only a description; with the entries of the dictionary that have an etymon in the proto-language they give, for each rule, the
examples that show it (and are the words in which its sound is found in the right place). Nothing here knows the web framework.
"""
import html as _html
import re
import unicodedata

import captions as _cap

MAX_RULES, MAX_PROTO, MAX_REFLEX, MAX_EFFECT, MAX_NOTE, MAX_CONTEXT = 300, 16, 16, 80, 300, 30
MAX_EXCEPTIONS = 60
MAX_STAGES, MAX_NAME, MAX_CLASSES, MAX_MEMBERS, MAX_EXAMPLES = 4, 30, 12, 40, 6
NULL = '\u2205'
LENGTH = 'V\u02d0'                                            # Vː: the sound is lost and the vowel before it is lengthened                                              # ∅: the sound is lost
EFFECTS = {'prev-long': 'the preceding vowel is lengthened', 'next-long': 'the following vowel is lengthened'}
_CONTEXT_ALIASES = {
    'always': '', 'anywhere': '', 'everywhere': '', 'all': '',
    'initial': '#_', 'word-initial': '#_', 'word-initially': '#_', 'initially': '#_',
    'final': '_#', 'word-final': '_#', 'word-finally': '_#', 'finally': '_#',
    'medial': 'medial', 'word-medial': 'medial', 'word-medially': 'medial', 'medially': 'medial',
    'intervocalic': 'V_V', 'between vowels': 'V_V', 'between consonants': 'C_C',
}
_VOWEL_BASES = set('aeiouyɛɔɪʊəɨɯøæɑɐœɒɤɵʉɜɞʌɘɶɚɝ')
_PRE = '\u1d50\u207f\u1d51'                                  # ᵐ ⁿ ᵑ: a prenasalised sound is one sound, the superscript belongs to the letter after it
_MARKS = re.compile(r'[\u0300-\u036f\u02b0-\u02ff\u1d2c-\u1d6a\u0361\u035c]')   # combining marks, modifier letters (ʰ ʷ ː ˈ ...), ⁿ, ties
_CLASS_NAME = re.compile(r'[A-Z][A-Za-z]{0,2}')


def _nfc(s):
    return unicodedata.normalize('NFC', str(s if s is not None else ''))


def _one(s, limit):
    return re.sub(r'\s+', ' ', _nfc(s)).strip()[:limit]


def _hex(color):
    c = str(color or '').strip()
    if re.fullmatch(r'#[0-9a-fA-F]{6}', c):
        return c.lower()
    if re.fullmatch(r'#[0-9a-fA-F]{3}', c):
        return '#' + ''.join(ch * 2 for ch in c[1:]).lower()
    return '#808080'


# ── what the author wrote, as it is kept ──
def normalise_context(text):
    """'word-initially' -> '#_'; 'always' or nothing -> ''; 'medial' stays; anything else is kept (at most MAX_CONTEXT characters, no spaces around _)."""
    c = _one(text, MAX_CONTEXT)
    if c.startswith('!'):                                   # "!_#": everywhere except there
        inner = normalise_context(c[1:])
        return '!' + inner if inner else ''
    low = c.lower()
    if low in _CONTEXT_ALIASES:
        return _CONTEXT_ALIASES[low]
    return re.sub(r'\s*_\s*', '_', c).replace(' ', '')


def clean_classes(raw):
    """{name: 'm n ŋ'}: the author's classes of sounds (N for nasals ...). A name is a capital letter and at most two letters more; C and V may be redefined."""
    out = {}
    for name, members in (raw if isinstance(raw, dict) else {}).items():
        if not isinstance(name, str) or not _CLASS_NAME.fullmatch(name) or not isinstance(members, str) or len(out) >= MAX_CLASSES:
            continue
        ms = []
        for m in re.split(r'[\s,;]+', _nfc(members)):
            if m and len(m) <= 8 and m not in ms and len(ms) < MAX_MEMBERS:
                ms.append(m)
        if ms:
            out[name] = ' '.join(ms)
    return out


def _ids(raw):
    """The entries the author declares exceptions to a rule: a list, or ids separated by spaces or commas."""
    items = re.split(r'[\s,;]+', raw) if isinstance(raw, str) else raw if isinstance(raw, list) else []
    out = []
    for i in items:
        i = _one(i, 80) if isinstance(i, str) else ''
        if i and i not in out and len(out) < MAX_EXCEPTIONS:
            out.append(i)
    return out


def clean(spec, language_codes=None):
    """A definition as it will be kept: (spec, None), or (None, why not)."""
    stages = []
    for s in (spec.get('stages') if isinstance(spec.get('stages'), list) else []):
        s = _one(s, MAX_NAME) if isinstance(s, str) else ''
        if s and s not in stages and len(stages) < MAX_STAGES:
            stages.append(s)
    proto = _one(spec.get('proto'), MAX_NAME) if isinstance(spec.get('proto'), str) else ''
    if not proto:
        return None, 'Give the name of the proto-language the sounds come from (for example PTB).'
    stages = [s for s in stages if s != proto]
    keys = set(language_codes or []) | {'stage:' + s for s in stages}          # a reflex is for a language of the project or for an intermediate stage
    rules = []
    for raw in (spec.get('rules') if isinstance(spec.get('rules'), list) else []):
        if not isinstance(raw, dict) or len(rules) >= MAX_RULES:
            continue
        p = _one(raw.get('proto'), MAX_PROTO + 1) if isinstance(raw.get('proto'), str) else ''
        p = p.lstrip('*').strip()[:MAX_PROTO]
        if not p:
            continue
        refl, eff = {}, {}
        for k, v in (raw.get('reflex') if isinstance(raw.get('reflex'), dict) else {}).items():
            if isinstance(k, str) and isinstance(v, str) and (language_codes is None or k in keys):
                t = _one(v, MAX_REFLEX)
                if t in ('0', '\u00d8', '\u2205', '\u2205'):
                    t = NULL
                elif t.replace(':', '\u02d0') == LENGTH:
                    t = LENGTH
                if t:
                    refl[k] = t
        for k, v in (raw.get('effect') if isinstance(raw.get('effect'), dict) else {}).items():
            if isinstance(k, str) and isinstance(v, str) and k in refl:        # an effect belongs to a reflex that is given
                t = _one(v, MAX_EFFECT)
                if t:
                    eff[k] = t
        status = raw.get('status') if raw.get('status') in ('regular', 'tendency') else 'regular'
        rules.append({'proto': p, 'context': normalise_context(raw.get('context')), 'reflex': refl, 'effect': eff, 'status': status,
                      'exceptions': _ids(raw.get('exceptions')),
                      'note': _one(raw.get('note'), MAX_NOTE) if isinstance(raw.get('note'), str) else ''})
    caption = _cap.caption_text(spec['caption'] if isinstance(spec.get('caption'), str) else spec.get('title') if isinstance(spec.get('title'), str) else '')
    return {'kind': 'correspondences', 'caption': caption, 'label': _cap.clean_label(spec['label'] if isinstance(spec.get('label'), str) else ''),
            'proto': proto, 'stages': stages, 'classes': clean_classes(spec.get('classes')), 'rules': rules,
            'columns': [], 'rows': [], 'inventory': {}, 'segments': {}}, None


def languages_of(spec, languages):
    """The languages of the project (in its order) that have a reflex in some rule."""
    used = {k for r in spec.get('rules', []) for k in r['reflex']}
    return [l for l in languages if l['code'] in used]


# ── segments and contexts ──
def is_vowel(seg):
    base = unicodedata.normalize('NFD', seg)[:1].lower()
    for ch in unicodedata.normalize('NFD', seg):
        if ch.isalpha():
            base = ch.lower()
            break
    return base in _VOWEL_BASES


def class_members(classes):
    """{name: set of sounds} for the classes the author defined (C and V keep their meaning unless redefined)."""
    return {n: set(_g(m).split()) for n, m in (classes or {}).items()}


def in_class(name, seg, classes):
    if name in classes:
        return seg in classes[name]
    if name == 'V':
        return is_vowel(seg)
    if name == 'C':
        return any(ch.isalpha() for ch in seg) and not is_vowel(seg)
    return False


def _g(s):
    return s.replace('\u0261', 'g')                        # ɡ (script g) and g are one letter when forms are compared


def proto_form(raw):
    """The proto-form of an etymon as a string of sounds: no asterisk, no brackets of uncertainty, no morpheme boundaries."""
    return _g(re.sub(r'[*\[\]()\-=.,;?!]', '', _nfc(raw)).strip())


def tokenise(form, vocab):
    """A form as a list of sounds: the longest of `vocab` (the sounds the rules and the classes name, more than one letter) first, otherwise one letter
    with the marks that go with it (length, aspiration, ties); ⁿ stands before the letter it belongs to."""
    out, i, n = [], 0, len(form)
    words = sorted((w for w in vocab if len(w) > 1), key=len, reverse=True)
    while i < n:
        hit = next((w for w in words if form.startswith(w, i)), None)
        if hit:
            out.append(hit); i += len(hit); continue
        j = i + 1
        if form[i] in _PRE and j < n:                        # a prenasalised sound
            j += 1
        while j < n and _MARKS.match(form[j]) and form[j] not in _PRE:
            j += 1
        if j < n and form[j - 1:j] in ('\u0361', '\u035c'):  # a tie takes the letter after it
            j += 1
            while j < n and _MARKS.match(form[j]) and form[j] not in _PRE:
                j += 1
        out.append(form[i:j]); i = j
    return out


def vocabulary(spec):
    v = {_g(r['proto']) for r in spec.get('rules', [])}
    for m in (spec.get('classes') or {}).values():
        v.update(_g(m).split())
    return v


def _side(text, classes, vocab):
    """One side of a context as a list of items: '#', ('class', name) or ('seg', sound)."""
    text = _g(text)
    items, i = [], 0
    names = sorted(set(classes) | {'C', 'V'}, key=len, reverse=True)
    while i < len(text):
        if text[i] == '#':
            items.append(('#', None)); i += 1; continue
        hit = next((n for n in names if text.startswith(n, i)), None)
        if hit:
            items.append(('class', hit)); i += len(hit); continue
        seg = tokenise(text[i:], vocab)[0]
        items.append(('seg', seg)); i += len(seg)
    return items


def parse_context(context, classes, vocab):
    """-> (left items, right items), or None for 'always' (and for a context that is not of the form left_right, which matches nothing: 'unreadable')."""
    if context == '':
        return None
    if context == 'medial':
        return 'medial'
    if context.count('_') != 1:
        return 'unreadable'
    left, right = context.split('_')
    return _side(left, classes, vocab), _side(right, classes, vocab)


def _match_right(items, segs, pos, classes):
    for kind, val in items:
        if kind == '#':
            if pos != len(segs):
                return False
            continue
        if pos >= len(segs):
            return False
        s = segs[pos]
        if (kind == 'class' and not in_class(val, s, classes)) or (kind == 'seg' and s != val):
            return False
        pos += 1
    return True


def _match_left(items, segs, pos, classes):
    """The items before the sound, read from the sound outwards; `pos` is where the sound begins."""
    for kind, val in reversed(items):
        if kind == '#':
            if pos != 0:
                return False
            continue
        if pos <= 0:
            return False
        s = segs[pos - 1]
        if (kind == 'class' and not in_class(val, s, classes)) or (kind == 'seg' and s != val):
            return False
        pos -= 1
    return True


def context_here(context, segs, i, k, classes, vocab):
    """Does the context hold for the sound(s) segs[i:i+k]? A context starting with ! is the opposite: everywhere except there."""
    neg = context.startswith('!')
    if ',' in context and context.count('_') == 1:         # "_o,u": before o or before u (the alternatives are those after the comma)
        body = context[1:] if neg else context
        left, right = body.split('_')
        here = any(context_here(left + '_' + alt, segs, i, k, classes, vocab) for alt in right.split(',') if alt)
        return here != neg
    ctx = parse_context(context[1:] if neg else context, classes, vocab)
    if ctx == 'unreadable' or (neg and ctx is None):
        return False
    if ctx is None:
        return True
    if ctx == 'medial':
        here = i > 0 and i + k < len(segs)
    else:
        here = _match_left(ctx[0], segs, i, classes) and _match_right(ctx[1], segs, i + k, classes)
    return here != neg


def rule_applies(rule, form, spec, masked=False):
    """Does the proto-form (a string) have the sound of the rule in the place the rule says? True / False."""
    classes, vocab = class_members(spec.get('classes')), vocabulary(spec)
    if masked:                                              # a sound in [ ] is not certain: the rule is not tried on it
        form = re.sub(r'\[([^\]]*)\]', lambda m: '\u2022' * len(m.group(1)), _nfc(form))
    segs = tokenise(proto_form(form), vocab)
    want = tokenise(_g(rule['proto']), vocab)
    k = len(want)
    if not k or len(segs) < k:
        return False
    for i in range(len(segs) - k + 1):
        if segs[i:i + k] == want and context_here(rule['context'], segs, i, k, classes, vocab):
            return True
    return False


def examples_for(rule, spec, entries, limit=MAX_EXAMPLES):
    """The entries (from `entries`: [{'id', 'form', 'gloss', 'forms': {code: form}}]) whose proto-form shows the rule, at most `limit`; with how many there are."""
    hits = [e for e in entries if rule_applies(rule, e['form'], spec)]
    return hits[:limit], len(hits)


_IPA_SAME = {'\u0261': 'g', '\u02a7': 't\u0361\u0283', '\u02a4': 'd\u0361\u0292', '\u02a6': 't\u0361s', '\u02a3': 'd\u0361z', '\u035c': '\u0361',
             '\u207f': 'n', '\u1d50': 'm', '\u1d51': '\u014b', '\u02c8': '', '\u02cc': '', '.': '', '[': '', ']': '', '/': ''}


def norm_ipa(s):
    """A form of the dictionary (or a reflex of the table) with the spellings of one sound made one: ʧ and t͡ʃ, ⁿd and nd; stress marks and brackets dropped."""
    s = _nfc(s)
    return ''.join(_IPA_SAME.get(ch, ch) for ch in s)


def check_entry(rule, entry, spec, languages):
    """{language code: True (the expected reflex is in the form), False (it is not), None (nothing to check)} for the languages of the table.
    What is expected is the reflex the rule gives for the language, or the proto-sound itself where the table has a dash; alternatives are written a/b.
    It is made on the IPA of the entry (its phonetic form, else the form as written). It is a quick check (the reflex is somewhere in the word), not an alignment: it finds the words to look at, it does not judge them."""
    out = {}
    for l in languages_of(spec, languages):
        code = l['code']
        form = norm_ipa((entry.get('ipa') or {}).get(code) or '')           # the IPA of the entry, where it has one; otherwise its form as written
        form = form or norm_ipa(entry['forms'].get(code, ''))
        if not form:
            continue
        want = rule['reflex'].get(code, rule['proto'])
        if want in (NULL, LENGTH) or want.startswith('=') or want.lower().startswith('merged'):                # a deletion, or "= *nd" (merged with another sound): nothing to look for
            out[code] = None
            continue
        out[code] = any(w.strip() and norm_ipa(w.strip()) in form for w in want.split('/'))
    return out


def verdict(rule, entry, spec, languages):
    """'exception' (the author says so), 'skip' (not checked: an etymon of several morphemes, whose forms cannot be lined up with the words, or a sound
    in [ ] that is not certain), 'miss' (a language lacks the expected reflex) or 'fit'."""
    if entry['id'] in rule.get('exceptions', []):
        return 'exception'
    if re.search(r'[=\-]', _nfc(entry['form']).lstrip('*')) or not rule_applies(rule, entry['form'], spec, masked=True):
        return 'skip'
    return 'miss' if any(v is False for v in check_entry(rule, entry, spec, languages).values()) else 'fit'


def merge_specs(specs):
    """One table out of several of the same proto-language: the rules in order, the classes together."""
    out = {'kind': 'correspondences', 'proto': specs[0]['proto'] if specs else '', 'stages': [], 'classes': {}, 'rules': []}
    for s in specs:
        out['classes'].update(s['classes'])
        out['rules'].extend(s['rules'])
    return out


def derive(form, spec, code):
    """What the proto-form became in language `code`, sound by sound: [{'proto', 'vowel', 'alts', 'rule', 'context', 'effect', 'listed'}].
    `alts` are the reflexes the table gives (several for t/s; empty for a lost sound); a sound the table does not mention stays as it is (`listed`
    False). A sound that the table says is merged with another takes that one's reflex. A vowel is only marked: the table is of consonants."""
    classes, vocab = class_members(spec.get('classes')), vocabulary(spec)
    segs = tokenise(proto_form(form), vocab)
    protos = [_g(r['proto']) for r in spec['rules']]

    def pick(s, i):                                          # the rule for this sound here: one with a context first, then one without
        found = [n for n, r in enumerate(spec['rules']) if protos[n] == s and context_here(r['context'], segs, i, 1, classes, vocab)]
        found.sort(key=lambda n: spec['rules'][n]['context'] == '')
        return found[0] if found else None

    steps = []
    for i, s in enumerate(segs):
        n = pick(s, i)
        if n is None:
            steps.append({'proto': s, 'vowel': is_vowel(s), 'alts': [s], 'rule': None, 'context': '', 'effect': '', 'listed': False})
            continue
        r, reflex = spec['rules'][n], spec['rules'][n]['reflex'].get(code)
        if reflex is None:
            alts = [s]
        else:
            m = re.match(r'\s*(?:=|merged with)\s*\*?\s*(\S+)', reflex)
            if m:                                            # "merged with *ⁿd": that sound's reflex here
                target = _g(m.group(1))
                n2 = next((k for k, q in enumerate(protos) if q == target and context_here(spec['rules'][k]['context'], segs, i, 1, classes, vocab)), None)
                reflex = spec['rules'][n2]['reflex'].get(code, target) if n2 is not None else target
            alts = [] if reflex in (NULL, LENGTH) else [x.strip() for x in reflex.split('/') if x.strip()]
        steps.append({'proto': s, 'vowel': False, 'alts': alts, 'rule': n, 'context': r['context'], 'effect': 'prev-long' if reflex == LENGTH else r['effect'].get(code, ''), 'listed': True})
    return steps


# ── showing the rules ──
def effect_text(code):
    return EFFECTS.get(code, code)


def where_text(ctx, e=lambda s: s):
    """'everywhere', 'word-medially', or the context itself; '!_#' reads 'not _#'."""
    if not ctx:
        return 'everywhere'
    if ctx == 'medial':
        return 'word-medially'
    if ctx.startswith('!'):
        return 'not ' + e(ctx[1:])
    return e(ctx)


def rule_notation(rule, spec, languages):
    """*nd > Drg t͡ʃ, Lkn r / #_ — the rule as a linguist would write it."""
    by = {l['code']: l for l in languages}
    parts = []
    for k, v in rule['reflex'].items():
        name = k[6:] if k.startswith('stage:') else str((by.get(k) or {}).get('abbr') or k).title()
        parts.append(f'{name} {v}')
    ctx = ' / ' + where_text(rule['context']).replace('word-medially', 'medially') if rule['context'] else ''
    return f'*{rule["proto"]} > ' + ', '.join(parts) + ctx


_MERGE = re.compile(r'\s*(?:=|merged with)\s*\*?\s*(\S+)', re.I)

def merged_into(rule):
    """The proto-sound that `rule` is wholly merged with ("merged with *ⁿd" in every language), or None."""
    targets = set()
    for v in rule['reflex'].values():
        m = _MERGE.match(str(v))
        if not m:
            return None
        targets.add(m.group(1).lstrip('*'))
    return targets.pop() if len(targets) == 1 else None

def groups(spec):
    """The rows of the table as the reader sees them: [{'protos': ['ⁿd', 'ⁿdr'], 'rules': [index, …]}]. The contexts of one proto-sound
    are rows of one merged cell, and a sound merged with another shares that other's cell (*ⁿd / *ⁿdr)."""
    rules = spec['rules']
    target = {n: merged_into(r) for n, r in enumerate(rules)}
    out, pending = [], []
    for n, r in enumerate(rules):
        t = target[n]
        if t and not r['context'] and any(q['proto'] == t and target[i] is None for i, q in enumerate(rules)):
            pending.append(n); continue                    # attached to its target's cell below
        if out and out[-1]['protos'][0] == r['proto'] and not target[out[-1]['rules'][0]]:
            out[-1]['rules'].append(n)
        else:
            out.append({'protos': [r['proto']], 'rules': [n]})
    for n in pending:                                      # a merged sound is named in the cell of the sound it merged with
        g = next(x for x in out if x['protos'][0] == target[n])
        if rules[n]['proto'] not in g['protos']:
            g['protos'].append(rules[n]['proto'])
    return out

def effective(spec, n, target_of=None):
    """The reflexes of rule n as the table shows them: a rule merged with another sound shows that sound's reflexes."""
    r = spec['rules'][n]
    t = merged_into(r)
    if t:
        for q in spec['rules']:
            if q['proto'] == t and merged_into(q) is None:
                return q['reflex'], q['effect']
    return r['reflex'], r['effect']

def render_html(spec, languages, number=None, lab=None, anchors=True, examples=None):
    """The table of correspondences with its caption, and under it the rules in detail, each with the dictionary entries that show it.
    `examples` is a list of entries (see examples_for) of the proto-language of the table, or None."""
    e = _html.escape
    by = {l['code']: l for l in languages}
    cols = [('stage:' + s, s, None) for s in spec['stages']] + [(l['code'], str(l.get('abbr') or l['code']).upper(), l) for l in languages_of(spec, languages)]
    head = f'<th scope="col" class="corr-proto">{e(spec["proto"])}</th>'
    for _k, name, l in sorted(cols, key=lambda c: c[2] is not None):    # the stages (PTB) come right after the proto-language, then the context, then the languages
        if l is not None and 'Where</th>' not in head:
            head += '<th scope="col">Where</th>'
        if l:
            head += '<th scope="col" class="corr-lang" style="--tag:%s" title="%s">%s</th>' % (_hex(l.get('color')), e(l['name']), e(name))
        else:
            head += '<th scope="col" class="corr-stage">%s</th>' % e(name)
    if 'Where</th>' not in head:
        head += '<th scope="col">Where</th>'
    body, details, notes = '', '', ''
    grp = groups(spec)
    first = {g['rules'][0]: g for g in grp}
    shown = {n for g in grp for n in g['rules']}
    rowbodies = {}
    for n, r in enumerate(spec['rules']):
        ctx = r['context']
        where = where_text(ctx, lambda s: '<span class="corr-ctx">' + e(s) + '</span>') if ctx not in ('', 'medial') else where_text(ctx)
        gx = next((g for g in grp if n in g['rules']), None)
        if gx and any(spec['rules'][m]['proto'] != gx['protos'][0] for m in gx['rules']):      # rows of different proto-sounds share the cell: name the sound in each
            where = f'<span class="corr-form">*{e(r["proto"])}</span> ' + where
        tag = ' <span class="corr-tend" title="A tendency: not without exceptions">tendency</span>' if r['status'] == 'tendency' else ''
        tds, std = '', ''
        rfl, fxr = effective(spec, n)
        g0 = next((g for g in grp if n in g['rules']), None)
        for k, _name, l in sorted(cols, key=lambda c: c[2] is not None):
            v = rfl.get(k)
            if g0 is None:                                 # a sound merged into another's row: no row of its own
                if l is None:
                    continue
                span, rs = 1, ''
            else:                                          # equal neighbours within one proto-sound are one merged cell, in every column
                flat = [m for g in grp for m in g['rules']]
                def linked(a, b):                          # the next row continues the cell: in the same proto-sound, or a sound merged (in a context) with the other
                    if a in g0['rules'] and b in g0['rules']:
                        return True
                    return merged_into(spec['rules'][a]) == spec['rules'][b]['proto'] or merged_into(spec['rules'][b]) == spec['rules'][a]['proto']
                same = lambda m: effective(spec, m)[0].get(k) == v and effective(spec, m)[1].get(k) == fxr.get(k)
                i = flat.index(n)
                if i > 0 and linked(flat[i - 1], n) and same(flat[i - 1]):
                    continue
                span = 1
                for m in flat[i + 1:]:
                    if not (linked(flat[flat.index(m) - 1], m) and same(m)):
                        break
                    span += 1
                rs = f' rowspan="{span}"' if span > 1 else ''
            if l is None:
                std += f'<td class="corr-stage"{rs}>' + ('<span class="corr-form">' + e(v) + '</span>' if v else '\u2013') + '</td>'
                continue
            if v is None:
                tds += f'<td class="corr-same"{rs}>\u2013</td>'
                continue
            fx = fxr.get(k)
            mark = f'<sup class="corr-fx" title="{e(effect_text(fx))}">+</sup>' if fx else ''
            style = ' style="--cell-bg:%s2e"' % _hex(l.get('color')) if l else ''
            tds += f'<td class="corr-cell"{style}{rs}><span class="corr-form">{e(v)}</span>{mark}</td>'
        g = first.get(n)
        cls = ' class="corr-first"' if g else ''
        label = f'<th scope="row" class="corr-proto" rowspan="{len(g["rules"])}"><span class="corr-form">{" / ".join("*" + e(x) for x in g["protos"])}</span></th>' if g else ''
        if n in shown:
            rowbodies[n] = f'<tr data-rule="{n}"{cls}>{label}{std}<td class="corr-where">{where}{tag}</td>{tds}</tr>'
        # the rule in detail: its notation, what it does to the neighbours, the note, and the examples
        lines = f'<div class="corr-notation">{e(rule_notation(r, spec, languages))}</div>'
        for k, _name, l in cols:
            if k in r['effect']:
                who = (l or {}).get('name') or _name
                lines += f'<div class="corr-effect"><b>{e(who)}:</b> {e(effect_text(r["effect"][k]))}.</div>'
        if r['note']:
            lines += f'<div class="corr-note">{e(r["note"])}</div>'
        badge = ''
        if examples is not None and not anchors:
            allhits = [h for h in examples if rule_applies(r, h['form'], spec)]
            total = len(allhits)
            checking = not anchors                              # the check is for the author (the preview); the reader page shows the examples only
            verd = {h['id']: (verdict(r, h, spec, languages) if checking else 'fit') for h in allhits}
            misses = sum(1 for v in verd.values() if v == 'miss')
            excs = sum(1 for v in verd.values() if v == 'exception')
            skips = sum(1 for v in verd.values() if v == 'skip')
            if total:
                badge = '' if not checking else f' <span class="corr-count{" corr-bad" if misses else ""}">{total - misses - excs - skips} of {total} fit' + (f', {misses} to look at' if misses else '') + (f', {excs} exception{"s" if excs != 1 else ""}' if excs else '') + (f', {skips} not checked' if skips else '') + '</span>'
                order = sorted(allhits, key=lambda h: {'miss': 0, 'exception': 1, 'fit': 2, 'skip': 3}[verd[h['id']]])[:MAX_EXAMPLES]
                items = ''
                for h in order:
                    v, chk = verd[h['id']], (check_entry(r, h, spec, languages) if checking else {})
                    forms = ''
                    for c, f in h['forms'].items():
                        if c in by and f:
                            cls = ' corr-miss' if chk.get(c) is False else ''
                            forms += f'<span class="corr-ex-lang" style="--tag:{_hex(by[c].get("color"))}">{e(str(by[c].get("abbr") or c).title())}</span> <span class="corr-form{cls}">{e(f)}</span> '
                    gl = f' <span class="corr-gloss">‘{e(h["gloss"])}’</span>' if h.get('gloss') else ''
                    tagx = {'miss': ' <span class="corr-flag" title="A language lacks the reflex the table gives">to look at</span>', 'exception': ' <span class="corr-flag corr-exc">exception</span>', 'fit': '', 'skip': ' <span class="corr-flag corr-exc" title="Several morphemes, or the sound is in [ ]: the words cannot be lined up with the etymon">not checked</span>'}[v]
                    ident = f' <span class="corr-id" title="Entry id: to declare an exception, write it in the rule">{e(h["id"])}</span>' if not anchors else ''
                    items += f'<li class="corr-{v}"><a class="corr-ex-link" href="dictionary.html#{e(h["id"])}"><span class="corr-form">{e(h["form"])}</span></a>{gl} → {forms}{tagx}{ident}</li>'
                more = f' <span class="corr-more">({total} in the dictionary)</span>' if total > len(order) else ''
                lines += f'<ul class="corr-examples">{items}</ul>{more}'
            else:
                lines += '<div class="corr-none">No entry of the dictionary has an etymon in %s that shows this rule yet.</div>' % e(spec['proto'])
        if r['note'] and anchors:
            notes += f'<li><span class="corr-form">*{e(r["proto"])}</span>{"" if not ctx else " (" + where_text(ctx, e) + ")"}: {e(r["note"])}</li>'
        if anchors:                                           # the reader sees the table and its notes; the rules with their examples and checks are for the author (the preview)
            continue
        details += f'<details class="corr-rule"><summary><span class="corr-form">*{e(r["proto"])}</span> {where}{tag}{badge}</summary>{lines}</details>'
    for g in grp:
        body += ''.join(rowbodies[n] for n in g['rules'])
    legend = ''
    if spec['classes']:
        legend = '<div class="corr-classes">' + '; '.join(f'<b>{e(n)}</b> = {e(m)}' for n, m in spec['classes'].items()) + '</div>'
    legend += '<div class="corr-legend">A dash means that the sound is the same as in the proto-language. ∅ means that the sound is lost.' + (' Vː means that it is lost and the vowel before it is lengthened.' if any(LENGTH in r['reflex'].values() for r in spec['rules']) else '') + (' “+” marks a reflex that also changes a neighbouring sound (hover over it).' if any(r['effect'] for r in spec['rules']) else '') + '</div>'
    ident = f' id="{e(_cap.anchor("table", spec["label"]))}" data-label="{e(spec["label"])}"' if spec.get('label') and anchors else ''
    names = [l['name'] for l in (languages_of(spec, languages) or languages)]
    return (f'<figure class="phonotable corr" data-kind="correspondences"{ident}>{_cap.caption_html("table", number, _cap.fill_language(spec["caption"], names, lab), lab)}'
            f'<div class="phono-scroll"><table class="phono corr-table"><thead><tr>{head}</tr></thead><tbody>{body or "<tr><td>No rule yet.</td></tr>"}</tbody></table></div>'
            f'{legend}{f'<ul class="corr-notes">{notes}</ul>' if notes else ''}<div class="corr-rules">{details}</div></figure>')


def render_latex(spec, languages, render_text=None, lab=None):
    """One plain table: the proto-sound, where, and the reflex of each language."""
    render_text = render_text or (lambda s: s)
    tex = lambda s: ''.join({'\\': r'\textbackslash{}', '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#', '_': r'\_', '{': r'\{', '}': r'\}', '~': r'\textasciitilde{}', '^': r'\textasciicircum{}'}.get(c, c) for c in str(s))
    cols = [('stage:' + s, s) for s in spec['stages']] + [(l['code'], str(l.get('abbr') or l['code']).upper()) for l in languages_of(spec, languages)]
    names = [l['name'] for l in (languages_of(spec, languages) or languages)]
    caption = render_text(_cap.fill_language(spec['caption'], names, lab))
    label = ('\\label{tab:%s}\n' % spec['label']) if spec.get('label') else ''
    head = f'{tex(spec["proto"])} & Where & ' + ' & '.join(tex(n) for _k, n in cols) + r' \\'
    rows = []
    for g in groups(spec):
        for i, n in enumerate(g['rules']):
            r = spec['rules'][n]
            where = where_text(r['context']).replace('word-medially', 'medially')
            rf, fe = effective(spec, n)
            cells = [tex(rf.get(k, '--')) + ('$^{+}$' if k in fe else '') for k, _n in cols]
            first = tex(' / '.join('*' + x for x in g['protos'])) if i == 0 else ''
            rows.append(f'{first} & {tex(where)}{" (tendency)" if r["status"] == "tendency" else ""} & ' + ' & '.join(cells) + r' \\')
        rows[-1] += r' \addlinespace[2pt]'
    note = '\\\\[2pt]{\\footnotesize A dash: the sound is the same as in the proto-language; $\\varnothing$: the sound is lost; $^{+}$: a neighbouring sound changes too.}' if spec['rules'] else ''
    spec_cols = 'll|' + '|'.join('c' for _ in cols)
    return ('\\begin{table}[ht]\n\\centering\n\\caption{%s}\n%s{\\ipafont\\resizebox{\\linewidth}{!}{%%\n\\begin{tabular}{%s}\n\\toprule\n%s\n\\midrule\n%s\n\\bottomrule\n\\end{tabular}}}\n\\end{table}\n'
            % (caption, label, spec_cols, head, '\n'.join(rows)))
