# The glosses typed in the texts, seen by form and by gloss, and changed in one go
import unicodedata
from collections import Counter


# the form without the punctuation and quotation marks around it, in lower case
def form_key(form):
    form = unicodedata.normalize('NFC', str(form))
    start, end = 0, len(form)
    while start < end and unicodedata.category(form[start])[0] in 'PS':
        start += 1
    while end > start and unicodedata.category(form[end - 1])[0] in 'PS':
        end -= 1
    return form[start:end].lower()


# (column, language, form, gloss) for every glossed word of one sentence; a plain list of tokens belongs to `code`
def columns(entry, code):
    if not isinstance(entry, dict):
        return
    tokens, glosses = entry.get('tokens'), entry.get('glosses')
    if isinstance(tokens, list):
        tokens = {code: tokens}
    if not isinstance(tokens, dict) or not isinstance(glosses, list):
        return
    for i, gloss in enumerate(glosses):
        if not gloss or not isinstance(gloss, str):
            continue
        for lang, forms in tokens.items():
            if isinstance(forms, list) and i < len(forms) and forms[i]:
                yield i, lang, forms[i], gloss


# stores: [(source, code, {sentence id: entry})]. One group for each language, form (case ignored) and gloss:
# how many times, and the first places [source, sentence id] where it stands
def tally(stores, max_places=30):
    groups = {}
    for source, code, entries in stores:
        for sid, entry in entries.items():
            for _i, lang, form, gloss in columns(entry, code):
                g = groups.setdefault((lang, form_key(form), gloss), {'lang': lang, 'gloss': gloss, 'spellings': Counter(), 'n': 0, 'at': []})
                g['spellings'][form] += 1
                g['n'] += 1
                if [source, sid] not in g['at'] and len(g['at']) < max_places:
                    g['at'].append([source, sid])
    return [{'lang': g['lang'], 'form': g['spellings'].most_common(1)[0][0], 'gloss': g['gloss'], 'n': g['n'], 'at': g['at']}
            for g in groups.values()]


# Give the gloss `new` to every column of the sentence that has `old`, in `lang` (any language if None) and, when
# `form` is given, on that form. Returns the number of columns changed.
def replace(entry, code, lang, form, old, new):
    wanted = None if form is None else form_key(form)
    hit = {i for i, l, f, g in columns(entry, code)
           if g == old and (lang is None or l == lang) and (wanted is None or form_key(f) == wanted)}
    for i in hit:
        entry['glosses'][i] = new
    return len(hit)
