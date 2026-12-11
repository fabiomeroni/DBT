# The glossary: concepts that the grammar and the dictionary can link to
import html as _html
import os
import re
import unicodedata

from dbt import captions as _cap

ID_MAX = 60
_ID = re.compile(r'[a-z0-9][a-z0-9_-]*')


# An entry id as it is kept: lower case letters, digits, - and _ (anything else becomes _), at most 60
# characters; '' if nothing is left
def clean_id(s):
    return re.sub(r'[^a-z0-9_-]+', '_', str(s or '').strip().lower()).strip('_-')[:ID_MAX]


# The id made from a term (accents dropped): 'Case marking' -> 'case_marking'
def slug_id(term):
    s = unicodedata.normalize('NFKD', str(term or ''))
    return clean_id(''.join(c for c in s if not unicodedata.combining(c)))


# The term of an entry: its first heading (the markup of the heading removed); the id as words if there is
# none
def term_of(md, fallback=''):
    for line in str(md or '').split('\n'):
        m = re.match(r'^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$', line)
        if m:
            t = re.sub(r'\{[^}]*\}', '', m.group(1))                       # {#id} attributes
            t = re.sub(r'[*_`]+', '', t).strip()
            if t:
                return t
    return (fallback or '').replace('_', ' ').replace('-', ' ').strip().capitalize()


# The beginning of the definition as plain text, from the source (so that an entry that refers to itself
# cannot loop): no heading, code, image, shortcode, link address or emphasis
def snippet(md, n=300):
    s = re.sub(r'```.*?```', ' ', str(md or ''), flags=re.S)
    s = re.sub(r'^\s{0,3}#{1,6}\s+.*$', '', s, count=1, flags=re.M)             # the term itself
    s = re.sub(r'!\[[^\]]*\]\([^)]*\)(\{[^}]*\})?', ' ', s)                      # images
    s = re.sub(r'\{\{[^}]*\}\}', ' ', s)                                         # shortcodes
    s = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', s)                               # links: their text
    s = re.sub(r'<[^>]+>', ' ', s)
    s = re.sub(r'[*_`>|#]+', '', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0].rstrip(',;:') + '…'


def sort_key(term):
    s = unicodedata.normalize('NFKD', str(term or ''))
    return ''.join(c for c in s if not unicodedata.combining(c)).casefold()


_CACHE = {}


# ([{'id', 'term', 'snippet'}] sorted by term, {id: entry}) for the entries of the folder
def entry_index(folder):
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith('.md') and _ID.fullmatch(n[:-3]))
    except OSError:
        return [], {}
    out = []
    for name in names:
        path = os.path.join(folder, name)
        try:
            st = os.stat(path)
            key = (path, st.st_mtime_ns, st.st_size)
            if key not in _CACHE:
                with open(path, encoding='utf-8') as f:
                    src = f.read()
                _CACHE[key] = {'id': name[:-3], 'term': term_of(src, name[:-3]), 'snippet': snippet(src)}
            out.append(_CACHE[key])
        except OSError:
            continue
    out.sort(key=lambda e: (sort_key(e['term']), e['id']))
    return out, {e['id']: e for e in out}


# ── the shortcode ──
_SHORTCODE = re.compile(r'\{\{\s*glossary\s*:\s*([^}|]*?)\s*(?:\|\s*([^}]*?)\s*)?\}\}')


def link_html(spec_id, shown, by_id, base='glossary.html'):
    e = by_id.get(clean_id(spec_id))
    if not e:
        return '<span class="shortcode-error">Glossary entry not found: %s</span>' % _html.escape(str(spec_id).strip() or '(empty)')
    return '<a class="gloss-link" href="%s#%s" title="%s">%s</a>' % (_html.escape(base), e['id'], _html.escape(e['snippet']), _html.escape(shown or e['term']))


# {{glossary: …}} in a text made of HTML become links, in the text between the tags only; inside <pre> and
# <code> they are left as written
def expand(text, by_id, base='glossary.html'):
    out = []
    for part in _cap._CODE.split(text):
        if _cap._CODE.fullmatch(part):
            out.append(part)
        else:
            out.append(''.join(tok if tok.startswith('<') and tok.endswith('>') else _SHORTCODE.sub(lambda m: link_html(m.group(1), m.group(2), by_id, base), tok)
                               for tok in _cap._TAG.split(part)))
    return ''.join(out)


# {{glossary: …}} in a line for LaTeX: the words shown, or the term, as plain text (the Glossary is a page of
# the site); ?? if the entry does not exist
def latex_text(line, by_id, escape):
    def one(m):
        e = by_id.get(clean_id(m.group(1)))
        return escape(m.group(2) or e['term']) if e else '\\textbf{??}'
    return _SHORTCODE.sub(one, line)
