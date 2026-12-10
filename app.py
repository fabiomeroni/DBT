"""
Digital Boasian Trilogy: a comparative dictionary, grammar and text corpus for a language or a group of languages.
Everything specific to one project (its languages, titles and files) is read from project/project.json.
Flask backend: auth · XML upload · grammar rendering · shortcode resolution
Run: python app.py   (then open http://localhost:5000)
"""

import os
import copy
import secrets
import time
import shutil
import re
import sys
import json
import unicodedata
import html as _html
from html import escape as _esc
from flask import Flask, request, jsonify, session, send_from_directory, send_file, abort, Response, redirect
from lxml import etree
import markdown as md_lib

import security
import references as refs_lib
import concordance as conc
import phonotable as phono
import minpairs as mp
import soundcorr as sc_lib
import cognates as cog_lib
import captions as captions_lib
import xmlimport as xmlimport_lib
import glossary as glossary_lib
import backup as backup_lib
import fnsplit
import datetime
import tempfile
import threading

# python app.py --set-password : store the author's password (hashed, in instance/) and stop
if __name__ == '__main__' and '--set-password' in sys.argv:
    security.cli_set_password()
    sys.exit(0)

# ── App setup ──────────────────────────────────────────────────
app = Flask(__name__, static_folder=None)      # static files are served by static_files() below, which restricts them
app.secret_key = security.secret_key()          # random, kept in instance/ (never in the code)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')

# ── The project: everything specific to one language or group of languages ────
# project/project.json holds the project's name, its languages (code, name, abbreviation, colour and the other
# codes texts use for them), the wording of the pages, and where its data files are. It is read once, at start-up.
PROJECT_PATH = os.path.join('project', 'project.json')
# Without a project file this DBT has not been set up yet: the site only offers the first-run setup page (/setup),
# and a placeholder project keeps the rest of the code happy until the real one is written.
SETUP_MODE = not os.path.exists(PROJECT_PATH)

def _load_project():
    def fail(msg):
        raise SystemExit(f"{PROJECT_PATH}: {msg}")
    if SETUP_MODE:
        p = {'name': 'DBT', 'languages': [{'code': 'aaa', 'name': 'Language', 'abbr': 'Lng', 'color': '#8a5f18'}]}
    else:
        try:
            with open(PROJECT_PATH, encoding='utf-8') as f:
                p = json.load(f)
        except ValueError as e:
            fail(f"is not valid JSON ({e})")
    langs = p.get('languages')
    if not isinstance(langs, list) or not langs:
        fail('needs a non-empty "languages" list.')
    seen = set()
    for l in langs:
        code = str(l.get('code', '')).strip()
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,11}', code):
            fail(f'language code "{code}" must be lower case letters, digits, - or _ (e.g. "num").')
        if code in seen:
            fail(f'language code "{code}" is used twice.')
        seen.add(code)
        l['code'] = code
        l['name'] = str(l.get('name') or code)
        l['abbr'] = str(l.get('abbr') or l['name'][:3])
        col = str(l.get('color') or '')
        l['color'] = col.lower() if re.fullmatch(r'#[0-9a-fA-F]{6}', col) else '#888888'
        l['aliases'] = [str(x) for x in (l.get('aliases') or [])]
    p['name'] = str(p.get('name') or 'DBT')
    p.setdefault('titleSuffix', p['name'])
    p.setdefault('homeTitle', p['name'])
    p['nav'] = p.get('nav') or {}
    p['recordings'] = p.get('recordings') or {}
    p['latex'] = p.get('latex') or {}
    p['footer'] = str(p.get('footer') or '')
    p['captions'] = captions_lib.labels(p.get('captions'))          # the words of "Table 3 –" and "Figure 2 –"
    p['redirects'] = p.get('redirects') or {}
    p['legacyFiles'] = p.get('legacyFiles') or {}
    p['grammaticalDomains'] = [str(x) for x in (p.get('grammaticalDomains') or ['Grammar'])]
    p['headwordLanguage'] = p.get('headwordLanguage') if p.get('headwordLanguage') in seen else langs[0]['code']
    files = {'dictionary': 'project/dictionary.xml', 'fieldnotes': 'project/fieldnotes.xml',
             'grammarDir': 'project/grammar', 'recordingsDir': 'project/texts', 'imagesDir': 'project/images',
             'orthography': 'project/orthography.json', 'seedPhonetic': 'project/seed-phonetic-forms.json',
             'pagesDir': 'project/pages', 'references': 'project/references.json', 'glossaryDir': 'project/glossary',
             'audioDir': 'project/audio'}
    files.update(p.get('files') or {})
    p['files'] = files
    return p

PROJECT = _load_project()

UPLOAD_FOLDER  = 'uploads'
GRAMMAR_FOLDER = PROJECT['files']['grammarDir']
GLOSSARY_FOLDER = PROJECT['files']['glossaryDir']

DICT_FILE             = PROJECT['files']['dictionary']
REFERENCES_FILE       = PROJECT['files']['references']
GRAMMATICAL_DOMAINS   = {d.strip().lower() for d in PROJECT['grammaticalDomains']}
FIELDNOTES_FILE       = PROJECT['files']['fieldnotes']
IMAGES_FOLDER         = PROJECT['files']['imagesDir']
AUDIO_FOLDER          = PROJECT['files']['audioDir']             # the recordings of the sounds of the phonological charts
TRANSCRIPTIONS_FOLDER = PROJECT['files']['recordingsDir']
GLOSSES_FOLDER        = os.path.join(TRANSCRIPTIONS_FOLDER, 'glosses')
TRANSCRIPTIONS_INDEX  = os.path.join(TRANSCRIPTIONS_FOLDER, 'index.json')

# ── Moving a project's data into the project folder (once) ──────────────────────
# Before the data lived in the site's root (dbt_dictionary.xml, grammar_content/, transcribed_narratives/ ...).
# project.json lists those old locations in "legacyFiles", next to the "files" they became. The first time the
# server starts and finds one of them, it moves the data into the project folder:
#   1. a full copy of every old location goes to uploads/backups/legacy-layout-<date>/
#   2. the old data is copied into the project folder; the LIVE (old) version wins over a shipped copy
#   3. every file is checked (size) in its new place
#   4. only then are the old locations removed
# If anything fails, the server stops with a message and nothing has been deleted. It happens once, recorded in
# uploads/layout-migrated.json, so an old file that reappears later (e.g. through git) can never overwrite live data.
def _migrate_legacy_layout():
    import shutil, time
    legacy = PROJECT.get('legacyFiles') or {}
    marker = os.path.join(UPLOAD_FOLDER, 'layout-migrated.json')
    if SETUP_MODE or not legacy or os.path.exists(marker):
        return
    todo = [(old, PROJECT['files'][key]) for key, old in legacy.items()
            if key in PROJECT['files'] and old and os.path.normpath(old) != os.path.normpath(PROJECT['files'][key]) and os.path.exists(old)]
    if not todo:
        return
    backup = os.path.join(UPLOAD_FOLDER, 'backups', 'legacy-layout-' + time.strftime('%Y%m%d-%H%M%S'))
    def copy(src, dst):
        if os.path.isdir(src):
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            os.makedirs(os.path.dirname(dst) or '.', exist_ok=True)
            shutil.copy2(src, dst)
    def files_of(path):
        if os.path.isdir(path):
            return [os.path.relpath(os.path.join(d, f), path) for d, _, fs in os.walk(path) for f in fs]
        return ['']
    try:
        for old, new in todo:
            copy(old, os.path.join(backup, old))                    # 1. a safe copy of what was there
        for old, new in todo:
            copy(old, new)                                          # 2. into the project folder, live version winning
        for old, new in todo:                                       # 3. every file arrived whole
            for rel in files_of(old):
                src, dst = os.path.join(old, rel) if rel else old, os.path.join(new, rel) if rel else new
                if not os.path.exists(dst) or os.path.getsize(src) != os.path.getsize(dst):
                    raise RuntimeError(f'{dst} did not arrive whole')
        for old, new in todo:                                       # 4. only now remove the old locations
            shutil.rmtree(old) if os.path.isdir(old) else os.remove(old)
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        with open(marker, 'w', encoding='utf-8') as f:
            json.dump({'movedAt': time.strftime('%Y-%m-%d %H:%M:%S'), 'backup': backup,
                       'moved': [{'from': o, 'to': n} for o, n in todo]}, f, indent=1)
    except Exception as e:
        raise SystemExit(f"\nCould not move the data into the project folder: {e}\n"
                         f"Nothing has been deleted. A copy of the old data is in {backup} (if it got that far).\n")
    print("\n  Your data now lives in the project folder:")
    for old, new in todo:
        print(f"    {old}  ->  {new}")
    print(f"  A backup of the old locations is in {backup}\n", flush=True)

_migrate_legacy_layout()

os.makedirs(UPLOAD_FOLDER,         exist_ok=True)
os.makedirs(GRAMMAR_FOLDER,        exist_ok=True)
os.makedirs(GLOSSARY_FOLDER,       exist_ok=True)
os.makedirs(IMAGES_FOLDER,         exist_ok=True)
os.makedirs(TRANSCRIPTIONS_FOLDER, exist_ok=True)
os.makedirs(GLOSSES_FOLDER,        exist_ok=True)

# ── Language tables, all derived from the project's language list ──────────────
_LANGS      = PROJECT['languages']
LANG_NAMES      = [l['name'] for l in _LANGS]                      # names, in the project's order
LANG_CODES  = [l['code'] for l in _LANGS]
LANG_MAP    = dict(zip(LANG_CODES, LANG_NAMES))
LANG_ABBR   = {l['name']: l['abbr'] for l in _LANGS}
_DEFAULT_COLORS = {l['code']: l['color'] for l in _LANGS}      # the Settings can override them
_COLOR_NAMES   = {l['code']: l['name'] for l in _LANGS}
# every code a text may use for a language (its own code, plus the other codes such as ISO 639-3 / Pangloss)
_LANG_FROM_CODE  = {c: l['name'] for l in _LANGS for c in [l['code']] + l['aliases']}
_TX_LANG_TO_CODE = {c: l['code'] for l in _LANGS for c in [l['code']] + l['aliases']}
_FN_LANGS   = [(l['code'], l['abbr'], l['name']) for l in _LANGS]
# language whose form seeds the id of a new dictionary entry (then the others, in the project's order)
_ID_ORDER   = [PROJECT['headwordLanguage']] + [c for c in LANG_CODES if c != PROJECT['headwordLanguage']]

class _LiveColors(dict):
    """LANG_COLORS[name] -> the colour the author chose in the Settings for that language (read at each use)."""
    def _cur(self):
        return {_COLOR_NAMES[k]: v for k, v in _colors_current().items()}
    def __getitem__(self, k): return self._cur()[k]
    def get(self, k, default=None): return self._cur().get(k, default)
    def __contains__(self, k): return k in self._cur()

LANG_COLORS = _LiveColors()

# ══════════════════════════════════════════════════════════════
#  XML HELPERS
# ══════════════════════════════════════════════════════════════

def _load_xml(upload_name, fallback):
    """Load XML from uploads/ folder, falling back to project root."""
    primary = os.path.join(UPLOAD_FOLDER, upload_name)
    path = primary if os.path.exists(primary) else fallback
    if not os.path.exists(path):
        return None
    try:
        return etree.parse(path)
    except etree.XMLSyntaxError:
        return None

def get_dict_xml():
    return _load_xml('dictionary.xml', DICT_FILE)

def get_fieldnotes_xml():
    return _load_xml('fieldnotes.xml', FIELDNOTES_FILE)

# ══════════════════════════════════════════════════════════════

# ── Citation builders ─────────────────────────────────────────

def _stored_tokens(g, code):
    """The tokens of a recording's saved alignment: {code: [...]} (shared with fieldwork texts) or the older plain list."""
    t = g.get('tokens') if isinstance(g, dict) else None
    if isinstance(t, list):
        return t
    if isinstance(t, dict):
        return t[code] if code in t else next(iter(t.values()), [])
    return []

def _tokenize_form(form):
    """Python mirror of the JS tokenizeForm() in transcription.html.
    Splits on whitespace then on morpheme boundaries (- and =),
    keeping the marker with the left fragment and stripping trailing punctuation."""
    if not form or form == '—':
        return []
    tokens = []
    for word in form.strip().split():
        clean = re.sub(r'[.,;!?]+$', '', word)
        if not clean:
            continue
        if '-' not in clean and '=' not in clean:
            tokens.append(clean)
            continue
        parts = re.split(r'([-=])', clean)
        current = ''
        frags   = []
        for p in parts:
            if p in ('-', '='):
                current += p
                frags.append(current)
                current = ''
            else:
                current = p
        if current:
            frags.append(current)
        tokens.extend(f for f in frags if f)
    return tokens

def _load_stored_glosses(key):
    p = _gloss_path(key)
    if not os.path.exists(p):
        return {}
    with open(p, encoding='utf-8') as f:
        content = f.read().strip()
    if not content:
        return {}
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # File may have extra data (two objects concatenated after interrupted save).
        # raw_decode parses the first valid JSON value and ignores the rest.
        try:
            obj, _ = json.JSONDecoder().raw_decode(content)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
        return {}

_GLOSS_SPLIT = re.compile(r'([.\-=~:;,()<>/\s]+)')
def _gloss_caps(seg):
    """A segment of a gloss written in capitals (3SG, PFV, NEG): a grammatical label, as the Leipzig Glossing Rules write them."""
    return bool(re.fullmatch(r'[A-Z0-9\u2080-\u2089]+', seg)) and bool(re.search(r'[A-Z]', seg))

def _gloss_html(text):
    """A gloss as HTML (escaped), the Leipzig conventions in small caps (<span class="sc">)."""
    return ''.join(f'<span class="sc">{_esc(seg)}</span>' if _gloss_caps(seg) else _esc(seg) for seg in _GLOSS_SPLIT.split(str(text or '')))

def _gloss_latex(text):
    """A gloss for LaTeX, the Leipzig conventions in small caps: \\textsc{3sg}."""
    return ''.join(f'\\textsc{{{seg.lower()}}}' if _gloss_caps(seg) else _le(seg) for seg in _GLOSS_SPLIT.split(str(text or '')))

def _parse_cite_spec(spec):
    """'fieldnotes#0#d01.Road:23 | words=2-4 | translation=Their own words' -> (key, options).
    words = the columns kept (numbered from 1, as in the aligned example): a portion cut from a longer utterance.
    translation = the translation shown instead of the sentence's own; it is the last option, and may hold any text."""
    parts = _html.unescape(spec).split('|')
    key, opts = parts[0].strip(), {}
    for i, part in enumerate(parts[1:], 1):
        name, _eq, val = part.partition('=')
        name = name.strip().lower()
        if name in ('translation', 'tr'):
            opts['translation'] = re.sub(r'<[^>]+>', '', '|'.join(parts[i:]).partition('=')[2]).strip()
            break
        m = re.fullmatch(r'\s*(\d+)\s*(?:[-\u2013]\s*(\d+))?\s*', val) if name in ('words', 'cols') else None
        if m:
            a, b = int(m.group(1)), int(m.group(2) or m.group(1))
            opts['crop'] = (max(1, min(a, b)), max(a, b))
    return key, opts

def _crop_list(items, crop):
    return list(items)[crop[0] - 1:crop[1]] if crop else list(items)

def _crop_example(tokens, col_glosses, n_cols, transl, opts):
    """The columns of an aligned example that a {{cite: … | words=a-b | translation=…}} keeps, and its translation."""
    opts = opts or {}
    if opts.get('crop'):
        tokens = {c: _crop_list(t, opts['crop']) for c, t in tokens.items()}
        col_glosses = _crop_list(col_glosses, opts['crop'])
        n_cols = len(_crop_list(range(n_cols), opts['crop']))
    return tokens, col_glosses, n_cols, (opts['translation'] if opts.get('translation') is not None else transl)

_PARTIAL_TIP = 'This example is part of a longer utterance, see the full text for the bigger picture'

def _partial_mark(opts, n_all):
    """The "!" at the right of the reference of an example that is a portion of a longer utterance."""
    crop = (opts or {}).get('crop')
    if crop and (crop[0] > 1 or crop[1] < n_all):
        return f' <span class="cite-partial" title="{_esc(_PARTIAL_TIP)}">!</span>'
    return ''

def _cite_ref_html(ref, link=None):
    """The reference of a cited example; a link to that sentence in the corpus when it has one."""
    return f'<a class="cite-ref-link" href="{_esc(link)}">{_esc(ref)}</a>' if link else _esc(ref)

def _cite_ilg_table(words, stored_gloss, lang_code='', form=''):
    """Word-aligned interlinear table from _parse_tx words + stored gloss. `form` is the whole sentence, shown
    when the sentence has no word-by-word glosses (yet)."""
    if words and any(w.get('gloss') for w in words):
        fc = ''.join(f'<td class="cite-form-cell" data-lang="{lang_code}" data-form="{w["form"]}">{w["form"]}</td>' for w in words)
        gc = ''.join(f'<td class="cite-gloss-cell">{_gloss_html(w["gloss"])}</td>' for w in words)
        return f'<table class="cite-ilg-table"><tr>{fc}</tr><tr class="cite-gloss-row">{gc}</tr></table>'
    elif isinstance(stored_gloss, str) and stored_gloss:
        form = words[0]['form'] if words else form
        return (f'<table class="cite-ilg-table">'
                f'<tr><td class="cite-form-cell">{form}</td></tr>'
                f'<tr class="cite-gloss-row"><td class="cite-gloss-cell">{_gloss_html(stored_gloss)}</td></tr>'
                f'</table>')
    else:
        form = words[0]['form'] if words else form
        return f'<table class="cite-ilg-table"><tr><td class="cite-form-cell">{form}</td></tr></table>'

def build_narrative_citation(filename, sent_id, n, opts=None):
    path = os.path.join(TRANSCRIPTIONS_FOLDER, filename)
    if not os.path.exists(path):
        return f'<span class="shortcode-error">Transcription not found: {filename}</span>'
    try:
        data = _parse_tx(path)
    except Exception as e:
        return f'<span class="shortcode-error">Parse error in {filename}: {e}</span>'
    sent = next((s for s in data['sentences'] if s['id'] == sent_id), None)
    if not sent:
        return f'<span class="shortcode-error">Sentence {sent_id} not found in {filename}</span>'
    stored_glosses = _load_stored_glosses(filename)
    stored   = stored_glosses.get(sent_id)
    lang_code = data.get('lang', '')
    lang_name = _LANG_FROM_CODE.get(lang_code, lang_code)
    color     = LANG_COLORS.get(lang_name, '#8a5f18')
    credit    = ' '.join(x for x in (PROJECT['recordings'].get('author'), PROJECT['recordings'].get('year')) if x)
    ref       = ' · '.join(x for x in (lang_name, filename[:-4], sent_id, credit) if x)
    nlink     = f"transcription.html?key={_urlq(filename)}&title={_urlq(data.get('title') or filename)}&lang={_urlq(lang_code)}#{_urlq(sent_id)}"
    if isinstance(stored, dict) and stored.get('tokens'):          # glossed and aligned in the viewer
        code = _TX_LANG_TO_CODE.get(lang_code) or lang_code
        toks = _stored_tokens(stored, code)
        transl = stored.get('translation') if stored.get('translation') is not None else sent['transl']
        abbr = next((x[1] for x in _FN_LANGS if x[0] == code), str(code).upper())
        return _cite_fn_table({code: toks}, stored.get('glosses', []), len(toks), transl, ref, n,
                              langs=[(code, abbr, lang_name)], show_abbr=False, ref_link=nlink, opts=opts)
    opts      = opts or {}
    words     = sent.get('words', [])
    mark      = _partial_mark(opts, len(words))
    if opts.get('crop') and words:
        words = _crop_list(words, opts['crop'])
    shown_tr  = opts['translation'] if opts.get('translation') is not None else sent['transl']
    ilg       = _cite_ilg_table(words, stored, lang_code, form=sent['form'])
    return (f'<div class="grammar-cite">'
            f'<span class="cite-n">({n})</span>'
            f'<div class="cite-body">'
            f'<div class="cite-ilg" style="--cite-color:{color};">{ilg}</div>'
            f'<div class="cite-transl">‘{_esc(shown_tr)}’</div>'
            f'<div class="cite-ref">[{_cite_ref_html(ref, nlink)}]{mark}</div>'
            f'</div></div>')

def build_fieldnotes_citation(group_index, sent_id, n, opts=None):
    xml = get_fieldnotes_xml()
    if xml is None:
        return '<span class="shortcode-error">No fieldnotes XML loaded</span>'
    tgs = xml.findall('.//tiGroup')
    if group_index < 0 or group_index >= len(tgs):
        return f'<span class="shortcode-error">Fieldnotes group {group_index} not found</span>'
    tg  = tgs[group_index]
    ti  = (tg.findtext('ti') or '').strip()
    rfg = next((r for r in tg.findall('rfGroup')
                if (r.findtext('rf') or '').strip() == sent_id), None)
    if rfg is None:
        return f'<span class="shortcode-error">{sent_id} not found in fieldnotes group {group_index}</span>'
    grp    = rfg.find('bslGroup') or rfg.find('frGroup')
    prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip() if grp else ''
    raw = {}
    for code, abbr, name in _FN_LANGS:
        nodes = grp.findall(code) if grp else []
        vals  = [nd.text.strip() for nd in nodes if nd.text and nd.text.strip()]
        raw[code] = ' '.join(vals) if vals else '—'
    stored_glosses = _load_stored_glosses(f'fieldnotes_{group_index}')
    stored         = stored_glosses.get(sent_id)
    if stored and isinstance(stored, dict) and stored.get('tokens'):
        tokens      = stored['tokens']
        col_glosses = stored.get('glosses', [])
        n_cols      = max((len(tokens.get(c, [])) for c, _, _ in _FN_LANGS), default=0)
    else:
        tokens = {}; n_cols = 0
        for code, _, _ in _FN_LANGS:
            toks = _tokenize_form(raw[code]) if raw[code] != '—' else []
            tokens[code] = toks; n_cols = max(n_cols, len(toks))
        col_glosses = [''] * n_cols
        for code, _, _ in _FN_LANGS:
            while len(tokens[code]) < n_cols: tokens[code].append('')
    # Prefer author-stored translation; fall back to the prompt of the questionnaire
    display_transl = (
        stored.get('translation')
        if stored and isinstance(stored, dict) and stored.get('translation') is not None
        else prompt
    )
    return _cite_fn_table(tokens, col_glosses, n_cols, display_transl,
                          f'Fieldnotes \u00b7 {ti} \u00b7 {sent_id}', n,
                          ref_link=f'transcription.html?fieldnotes=1&index={group_index}&title={_urlq(ti)}#{_urlq(sent_id)}', opts=opts)


# ── "Examples from papers": a text made of the <Example>s of the corpus XML ──────────
# Shown and cited exactly like a fieldwork text (aligned columns, glosses, translation),
# but with its own gloss store (glosses/papers_0.json) so fieldnotes glosses are never touched.
PAPERS_TITLE = 'Examples from papers'

def _root_tag(path):
    """Root element name, read without parsing the whole file (or fetching its DTD)."""
    try:
        for _ev, el in etree.iterparse(path, events=('start',), load_dtd=False,
                                       no_network=True, resolve_entities=False):
            return el.tag
    except Exception:
        return None

def _is_examples_file(path):
    return _root_tag(path) == 'Examples'

def _paper_examples():
    """Every <Example> of the files in transcribed_narratives/ whose root is <Examples>."""
    out, seen = [], set()
    for fn in sorted(os.listdir(TRANSCRIPTIONS_FOLDER)):
        path = os.path.join(TRANSCRIPTIONS_FOLDER, fn)
        if not fn.endswith('.xml') or not _is_examples_file(path):
            continue
        try:
            root = etree.parse(path, _XML_PARSER).getroot()
        except Exception:
            continue
        for ex in root.findall('.//Example'):
            if ex.get('id') not in seen:          # ids are unique; the first one wins
                seen.add(ex.get('id'))
                out.append(ex)
    return out

def _paper_example(example_id):
    return next((e for e in _paper_examples() if e.get('id') == example_id), None)

def _paper_tokens(ex):
    """{lang code: [token, ...]} from an <Example>'s tiers ('—' = no word in that language)."""
    out = {}
    for code, _abbr, _name in _FN_LANGS:
        tier = ex.find(f'Tier[@lang="{code}"]')
        toks = tier.text.split() if tier is not None and tier.text else []
        out[code] = ['' if t == '\u2014' else t for t in toks]
    return out

def _paper_defaults(ex):
    """Alignment + glosses exactly as published; used until the author edits them."""
    tokens  = _paper_tokens(ex)
    glosses = (ex.findtext('Glosses') or '').split()
    n = max([len(glosses)] + [len(v) for v in tokens.values()])
    for c in tokens:
        tokens[c] += [''] * (n - len(tokens[c]))
    return {'tokens': tokens, 'glosses': glosses + [''] * (n - len(glosses))}

def _paper_link_map(ex):
    """(lang code, cleaned form) -> dictionary entry id, from the example's <TokenLinks>.
    Keyed by form rather than column, so the links survive a re-alignment by the author."""
    toks, links = _paper_tokens(ex), {}
    for tk in ex.findall('TokenLinks/Token'):
        idx, did = tk.get('index', ''), tk.get('dictId', '')
        if idx.isdigit() and did:
            for code in toks:
                t = toks[code][int(idx)] if int(idx) < len(toks[code]) else ''
                if t:
                    links[(code, _clean_form(t))] = did
    return links

def _paper_state(ex):
    """(tokens, column glosses, n columns, translation) to display for an example."""
    stored = _load_stored_glosses('papers_0').get(ex.get('id'))
    d = _paper_defaults(ex)
    if isinstance(stored, dict) and isinstance(stored.get('tokens'), dict):
        tokens, glosses = stored['tokens'], stored.get('glosses', [])
    else:
        tokens, glosses = d['tokens'], d['glosses']
    n_cols = max((len(tokens.get(c, [])) for c, _, _ in _FN_LANGS), default=0)
    transl = (stored.get('translation') if isinstance(stored, dict) and stored.get('translation') is not None
              else (ex.findtext('Translation[@lang="eng"]') or '').strip())
    return tokens, glosses, n_cols, transl

def _cite_fn_table(tokens, col_glosses, n_cols, transl, ref, n, dict_links=None, langs=None, show_abbr=None, ref_link=None, opts=None):
    """Numbered example: the forms in each language, gloss line, translation, reference.
    Each form carries data-lang / data-form / data-gloss so the page can link it to the
    dictionary (only where the gloss agrees); words with a known entry also carry data-dict-id."""
    dict_links = dict_links or {}
    opts = opts or {}
    mark = _partial_mark(opts, n_cols)                    # a portion cut from the sentence: the columns kept, and perhaps its own translation
    if opts.get('crop'):
        tokens = {c: _crop_list(t, opts['crop']) for c, t in tokens.items()}
        col_glosses = _crop_list(col_glosses, opts['crop'])
        n_cols = len(_crop_list(range(n_cols), opts['crop']))
    if opts.get('translation') is not None:
        transl = opts['translation']
    if show_abbr is None:
        show_abbr = len(langs or _FN_LANGS) > 1          # one language: no label in front of its row
    lang_rows = ''
    for code, abbr, name in (langs or _FN_LANGS):
        color = LANG_COLORS.get(name, '#888')
        toks, cells = tokens.get(code, []), ''
        for i in range(n_cols):
            tok   = toks[i] if i < len(toks) else ''
            gl    = col_glosses[i] if i < len(col_glosses) else ''
            shown = tok or '\u2014'
            link  = dict_links.get((code, _clean_form(tok))) if tok else None
            attrs = (f' data-lang="{code}" data-form="{_esc(shown)}" data-gloss="{_esc(gl)}"'
                     + (f' data-dict-id="{_esc(link)}"' if link else ''))
            cells += f'<td class="cite-fn-form" style="color:{color};"{attrs}>{_esc(shown)}</td>'
        lang_rows += f'<tr><td class="cite-fn-abbr" style="color:{color};">{abbr if show_abbr else ""}</td>{cells}</tr>'
    sep    = '<td></td>' * (n_cols + 1)
    gcells = ''.join(f'<td class="cite-fn-gloss">{_gloss_html(col_glosses[i]) if i < len(col_glosses) else ""}</td>'
                     for i in range(n_cols))
    return (f'<div class="grammar-cite">'
            f'<span class="cite-n">({n})</span>'
            f'<div class="cite-body">'
            f'<div class="cite-ilg"><table class="cite-fn-table">{lang_rows}'
            f'<tr class="cite-fn-sep">{sep}</tr>'
            f'<tr><td></td>{gcells}</tr></table></div>'
            f'<div class="cite-transl">\u2018{_esc(transl)}\u2019</div>'
            f'<div class="cite-ref">[{_cite_ref_html(ref, ref_link)}]{mark}</div>'
            f'</div></div>')

def build_papers_citation(example_id, n, opts=None):
    """{{cite: papers#ID}} - an example from the "Examples from papers" text."""
    ex = _paper_example(example_id)
    if ex is None:
        return f'<span class="shortcode-error">Example not found in "{PAPERS_TITLE}": {_esc(example_id)}</span>'
    tokens, glosses, n_cols, transl = _paper_state(ex)
    label = (ex.findtext('Label') or '').strip()
    ref   = f'{PAPERS_TITLE} \u00b7 {label}' if label else f'{PAPERS_TITLE} \u00b7 {example_id}'
    return _cite_fn_table(tokens, glosses, n_cols, transl, ref, n, _paper_link_map(ex),
                          ref_link=f'transcription.html?papers=1&index=0&title={_urlq(PAPERS_TITLE)}#{_urlq(example_id)}', opts=opts)

def build_citation(spec, n):
    """Dispatch {{cite: key | words=a-b | translation=…}} — all exceptions become inline error spans, never HTML."""
    try:
        spec, opts = _parse_cite_spec(spec)
        if spec.startswith('papers#'):
            return build_papers_citation(spec.split('#', 1)[1].strip(), n, opts)
        if spec.startswith('fieldnotes#'):
            parts = spec.split('#', 2)
            if len(parts) < 3:
                return f'<span class="shortcode-error">Invalid fieldnotes cite: {_esc(spec)}</span>'
            try:
                idx = int(parts[1])
            except ValueError:
                return f'<span class="shortcode-error">Bad group index: {_esc(parts[1])}</span>'
            return build_fieldnotes_citation(idx, parts[2].strip(), n, opts)
        elif '#' in spec:
            filename, sent_id = spec.split('#', 1)
            return build_narrative_citation(filename.strip(), sent_id.strip(), n, opts)
        return f'<span class="shortcode-error">Invalid cite spec: {_esc(spec)}</span>'
    except Exception as e:
        import traceback as _tb
        return (f'<details class="shortcode-error">'
                f'<summary>Citation error: {e}</summary>'
                f'<pre>{_tb.format_exc()}</pre></details>')

# ══════════════════════════════════════════════════════════════
#  SHORTCODE RESOLVERS
# ══════════════════════════════════════════════════════════════

def build_example_table(ex_id, n=None):
    """
    Resolve {{example: ID}} — builds a numbered interlinear example
    from the corpus XML: "(n)  <source label>", the aligned forms, the gloss line
    and the translation. Each language row carries data-lang="…" so the client-side
    language-toggle pills can show/hide rows without a round-trip.
    Words that have no explicit <TokenLinks> entry still carry data-lang / data-form /
    data-gloss, so the page can link them to the dictionary - but only where the
    gloss agrees with the dictionary entry (so a homophone is not linked wrongly).
    """
    ex = _paper_example(ex_id)
    if ex is None:
        return f'<p class="shortcode-error">Example not found in "Examples from papers": <code>{_esc(ex_id)}</code></p>'

    translation  = ex.findtext('Translation[@lang="eng"]', '').strip()
    glosses_raw  = ex.findtext('Glosses', '').strip()
    glosses      = glosses_raw.split() if glosses_raw else []
    label        = (ex.findtext('Label') or '').strip()
    pangloss_url = ex.findtext('Source/PanglossURL', '').strip()

    # Token → dict-entry link map
    token_links = {}
    for tok in ex.findall('TokenLinks/Token'):
        idx     = tok.get('index', '')
        dict_id = tok.get('dictId', '')
        if idx.isdigit() and dict_id:
            token_links[int(idx)] = dict_id

    # Build one table row per language
    rows_html = ''
    for code in LANG_CODES:
        lang = LANG_MAP[code]
        tier = ex.find(f'Tier[@lang="{code}"]')
        if tier is None or not tier.text:
            continue
        forms  = tier.text.strip().split()
        color  = LANG_COLORS[lang]
        abbr   = LANG_ABBR[lang]

        cells = ''
        for i, form in enumerate(forms):
            dict_id = token_links.get(i, '')
            f_esc   = _esc(form)
            if form == '—':
                cells += '<td class="ex-cell ex-dash">—</td>'
            elif dict_id:
                cells += (f'<td class="ex-cell">'
                          f'<a class="lexlink" href="dictionary.html#{dict_id}" '
                          f'data-dict-id="{dict_id}">{f_esc}</a></td>')
            else:
                g_esc = _esc(glosses[i]) if i < len(glosses) else ''
                cells += (f'<td class="ex-cell" data-lang="{code}" '
                          f'data-form="{f_esc}" data-gloss="{g_esc}">{f_esc}</td>')

        rows_html += (f'<tr data-lang="{lang}">'
                      f'<td class="ex-abbr" style="color:{color};">{abbr}</td>'
                      f'{cells}</tr>\n')

    # Separator + gloss row
    n_cols     = len(glosses)
    sep_cells  = '<td></td>' + '<td></td>' * n_cols
    gloss_cells = ''.join(f'<td class="ex-gloss">{_gloss_html(g)}</td>' for g in glosses)

    pangloss_link = ''
    if pangloss_url:
        pangloss_link = (f'<a class="corpus-ref" href="{_esc(pangloss_url)}" target="_blank" '
                         f'rel="noopener">🎧 Pangloss archive →</a>')

    number = f'<span class="cite-n">({n})</span>' if n is not None else ''
    source = f'<div class="ex-source">{_esc(label)}</div>' if label else ''
    transl = f'<div class="ex-transl">\u2018{_esc(translation)}\u2019</div>' if translation else ''

    return f'''<div class="example-block grammar-cite" data-example-id="{_esc(ex_id)}">
  {number}
  <div class="cite-body">
    {source}
    <div class="example-wrap">
      <table class="ex-table">
        {rows_html}
        <tr class="ex-sep">{sep_cells}</tr>
        <tr><td class="ex-gloss-empty"></td>{gloss_cells}</tr>
      </table>
      {transl}
      {pangloss_link}
    </div>
  </div>
</div>'''


def _entry_is_grammatical(el):
    """Grammatical material (markers, pronouns, TAMP forms …) is marked by its semantic domain, set in the project's
    `grammaticalDomains` (default: Grammar). Everything else is lexical."""
    return (el.findtext('DomaineSémantique') or '').strip().lower() in GRAMMATICAL_DOMAINS

def _chip_forms(el):
    """The forms of an entry a grammar chip shows, {language code: form}.
    Grammatical material: every form. Lexical material: only the cognates, i.e. the languages of the entry's etymons (an etymon
    that names no languages covers all of them). An entry that names no cognates shows its form in the project's headword
    language (or, lacking it, the first form), since the words that merely mean the same are not its parallels."""
    forms = {}
    for node in el.findall('Lemme/ReprésentationDeForme'):
        code, text = node.get('langue', ''), _lc_first(node.text)
        if code in LANG_MAP and text and text != '\u2014':
            forms[code] = text
    if _entry_is_grammatical(el):
        return forms
    cognate, everywhere = set(), False
    for et in el.findall('Étymologie/Étymon'):
        codes = _langs_attr(et)
        if codes is None:
            everywhere = True
        else:
            cognate.update(codes)
    if everywhere:
        return forms
    if cognate:
        return {c: f for c, f in forms.items() if c in cognate}
    own = PROJECT.get('headwordLanguage')
    first = own if own in forms else next((c for c in LANG_CODES if c in forms), None)
    return {first: forms[first]} if first else {}

def build_entry_chip(entry_id):
    """
    Resolve {{entry: ID}} — builds a compact inline citation chip
    showing the forms in every language and the gloss, hyperlinked to
    the full dictionary entry.
    """
    d = get_dict_xml()
    if d is None:
        return f'<span class="shortcode-error">Dictionary XML not found</span>'

    entry = d.find(f'.//EntréeLexicale[@identifiant="{entry_id}"]')
    if entry is None:
        return f'<span class="shortcode-error">Dictionary entry not found: <code>{entry_id}</code></span>'

    shown = _chip_forms(entry)                         # code -> form
    forms = {LANG_MAP[c]: f for c, f in shown.items()}
    gloss = (entry.findtext('Sens/Glose[@langue="eng"]', '') or '').strip()
    pos   = (entry.findtext('ClasseGrammaticale', '') or '').strip()

    # grammatical material shows a slot for every language (— where there is no form); lexical material only its cognates
    langs = LANG_NAMES if _entry_is_grammatical(entry) else [l for l in LANG_NAMES if l in forms]
    forms_html = ' · '.join(
        f'<span class="chip-form" style="color:{LANG_COLORS[lang]};">'
        f'{forms.get(lang, "—")}</span>'
        for lang in langs
    )

    return (f'<a href="dictionary.html#{entry_id}" class="entry-chip" '
            f'title="{pos} — {gloss}">'
            f'<span class="chip-forms">{forms_html}</span>'
            f'<span class="chip-gloss"> \u2018{gloss}\u2019</span>'
            f'</a>')


# ══════════════════════════════════════════════════════════════
#  CONCORDANCE  (search the texts for a string, with its context)
#  concordance.py does the searching; here the corpus is turned into lines (one sentence in one language) and served.
# ══════════════════════════════════════════════════════════════
from urllib.parse import quote as _urlq

_CORPUS = {'sig': None, 'lines': [], 'stats': {}}

def _corpus_signature():
    paths = [os.path.join(UPLOAD_FOLDER, 'fieldnotes.xml'), FIELDNOTES_FILE]
    for folder in (TRANSCRIPTIONS_FOLDER, GLOSSES_FOLDER):
        try:
            paths += [os.path.join(folder, f) for f in os.listdir(folder) if f.endswith(('.xml', '.json'))]
        except OSError:
            pass
    sig = []
    for p in sorted(paths):
        try:
            st = os.stat(p)
            sig.append((p, st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(sig)

def _tokens_of(forms, glosses):
    return [{'form': f, 'gloss': (glosses[i] if i < len(glosses) else '') or ''} for i, f in enumerate(forms) if f]

def _lines_fieldnotes():
    xml, out = get_fieldnotes_xml(), []
    if xml is None:
        return out
    for idx, tg in enumerate(xml.findall('.//tiGroup')):
        title = (tg.findtext('ti') or '').strip()
        stored_all = _load_stored_glosses(f'fieldnotes_{idx}')
        for rfg in tg.findall('rfGroup'):
            sid = (rfg.findtext('rf') or '').strip()
            grp = rfg.find('bslGroup') if rfg.find('bslGroup') is not None else rfg.find('frGroup')
            if grp is None or not sid:
                continue
            prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip()
            st = stored_all.get(sid) if isinstance(stored_all.get(sid), dict) else None
            transl = st.get('translation') if st and st.get('translation') is not None else prompt
            for code in LANG_CODES:
                text = ' '.join(nd.text.strip() for nd in grp.findall(code) if nd.text and nd.text.strip())
                if not text or text == '\u2014':
                    continue
                if st and isinstance(st.get('tokens'), dict) and st['tokens'].get(code):
                    tokens = _tokens_of(st['tokens'][code], st.get('glosses', []))
                else:
                    tokens = [{'form': t, 'gloss': ''} for t in _tokenize_form(text)]
                out.append({'src': 'fieldnotes', 'lang': code, 'sid': sid, 'label': f'{title} · {sid}', 'text': text, 'translation': transl, 'tokens': tokens,
                            'tkey': f'fieldnotes:{idx}', 'ttitle': title,
                            'link': f'transcription.html?fieldnotes=1&index={idx}&title={_urlq(title)}#{_urlq(sid)}'})
    return out

def _lines_papers():
    out = []
    for ex in _paper_examples():
        sid = ex.get('id', '')
        tokens, glosses, _n, transl = _paper_state(ex)
        label = (ex.findtext('Label') or '').strip() or sid
        for code in LANG_CODES:
            tier = ex.find(f'Tier[@lang="{code}"]')
            text = (tier.text or '').strip() if tier is not None else ''
            if not text or text == '\u2014':
                continue
            out.append({'src': 'papers', 'lang': code, 'sid': sid, 'label': f'{PAPERS_TITLE} · {label}', 'text': text, 'translation': transl, 'tkey': 'papers:0', 'ttitle': PAPERS_TITLE,
                        'tokens': _tokens_of(tokens.get(code, []), glosses),
                        'link': f'transcription.html?papers=1&index=0&title={_urlq(PAPERS_TITLE)}#{_urlq(sid)}'})
    return out

def _lines_recordings():
    out = []
    for fn in sorted(os.listdir(TRANSCRIPTIONS_FOLDER)):
        path = os.path.join(TRANSCRIPTIONS_FOLDER, fn)
        if not fn.endswith('.xml') or _is_examples_file(path):
            continue
        try:
            data = _parse_tx(path)
        except Exception:
            continue
        tx_lang = data['lang']
        code = _TX_LANG_TO_CODE.get(tx_lang) or tx_lang             # a recording in a language outside the project keeps its own code
        stored_all = _load_stored_glosses(fn)
        for s in data['sentences']:
            st = stored_all.get(s['id']) if isinstance(stored_all.get(s['id']), dict) else None
            if st and st.get('tokens'):
                tokens = _tokens_of(_stored_tokens(st, code), st.get('glosses', []))
                transl = st.get('translation') if st.get('translation') is not None else s['transl']
            else:
                tokens = [{'form': w['form'], 'gloss': w.get('gloss', '')} for w in s.get('words', [])]
                transl = s['transl']
            out.append({'src': 'recording', 'lang': code, 'sid': s['id'], 'label': f"{data['title']} · {s['id']}", 'text': s['form'], 'translation': transl, 'tokens': tokens,
                        'tkey': f'recording:{fn}', 'ttitle': data['title'],
                        'link': f"transcription.html?key={_urlq(fn)}&title={_urlq(data['title'])}&lang={_urlq(tx_lang)}#{_urlq(s['id'])}"})
    return out

def _corpus_lines():
    """The corpus as lines. Built again only when a text, a gloss file or the questionnaire has changed."""
    sig = _corpus_signature()
    if _CORPUS['sig'] != sig:
        _CORPUS['lines'] = [conc.prepare_line(l) for l in _lines_fieldnotes() + _lines_papers() + _lines_recordings()]
        _CORPUS['sig'] = sig
        _CORPUS['stats'] = {}
    return _CORPUS['lines']

_SOURCE_LABELS = {'fieldnotes': 'Fieldnotes', 'papers': PAPERS_TITLE, 'recording': 'Recordings'}

def _form_annotator():
    """annotate(line, token) -> {entry, pos}: the dictionary entry whose form in that language is the word (when only one is)."""
    d = get_dict_xml()
    index = {}
    if d is not None:
        for el in d.findall('.//EntréeLexicale'):
            pos = (el.findtext('ClasseGrammaticale') or '').strip()
            for code, form in _entry_forms_clean(el).items():
                index.setdefault((code, form), []).append((el.get('identifiant', ''), pos))
    def annotate(line, token):
        found = index.get((line.get('lang'), _clean_form(token.get('form', ''))), [])
        return {'entry': found[0][0], 'pos': found[0][1]} if len(found) == 1 else {}
    return annotate

def _flag(name, default):
    v = request.args.get(name)
    return default if v is None else v not in ('0', 'false', '')

@app.route('/api/concordance/info')
def concordance_info():
    """What can be searched: the languages and the sources of the corpus, with their sizes."""
    lines = _corpus_lines()
    by_lang, by_src, words = {}, {}, 0
    for l in lines:
        by_lang[l['lang']] = by_lang.get(l['lang'], 0) + 1
        by_src[l['src']] = by_src.get(l['src'], 0) + 1
        words += len(l['text'].split())
    known = {l['code']: l for l in PROJECT['languages']}
    order = [c for c in LANG_CODES if c in by_lang] + sorted(c for c in by_lang if c not in known)
    return jsonify({'lines': len(lines), 'words': words,
                    'languages': [{'code': c, 'name': known[c]['name'] if c in known else c.upper(), 'abbr': known[c]['abbr'] if c in known else c.upper(),
                                   'lines': by_lang[c]} for c in order],
                    'sources': [{'id': s, 'label': _SOURCE_LABELS[s], 'lines': by_src[s]} for s in ('fieldnotes', 'recording', 'papers') if s in by_src]})

@app.route('/api/ngrams')
def concordance_ngrams():
    """The n-grams that contain the query: /api/ngrams?q=…&n=3&unit=word|morpheme&scope=forms|glosses|translation&case=1&diac=0
    &lang=code&source=…&min=1&limit=200"""
    try:
        n, mn, limit = int(request.args.get('n', 3)), int(request.args.get('min', 1)), int(request.args.get('limit', 200))
    except ValueError:
        return jsonify({'error': 'n, min and limit must be numbers.'}), 400
    sources = [s for s in request.args.get('source', '').split(',') if s]
    if any(s not in _SOURCE_LABELS for s in sources):
        return jsonify({'error': 'Unknown source.'}), 400
    try:
        res = conc.ngrams(_corpus_lines(), request.args.get('q', ''), n=n, scope=request.args.get('scope', 'forms'), unit=request.args.get('unit', 'word'),
                          ignore_case=_flag('case', True), ignore_diacritics=_flag('diac', False), lang=request.args.get('lang') or None,
                          sources=sources or None, min_count=mn, limit=limit)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(res)

def _grammar_specs():
    """Every chart of the grammar that can be shown, cleaned: [spec]."""
    out, codes = [], {l['code'] for l in PROJECT['languages']}
    try:
        names = sorted(os.listdir(GRAMMAR_FOLDER))
    except OSError:
        return out
    for fn in names:
        if not fn.endswith('.md'):
            continue
        try:
            with open(os.path.join(GRAMMAR_FOLDER, fn), encoding='utf-8') as f:
                _md, blocks = phono.extract(f.read())
        except OSError:
            continue
        for b in blocks:
            spec = phono.parse_block(b)[0]
            spec = phono.clean(spec, codes)[0] if spec is not None else None
            if spec is not None:
                out.append(spec)
    return out

def _phoneme_inventory():
    """{language code: set of sounds}: what the consonant and vowel charts of the grammar say each language has."""
    inv = {}
    for spec in _grammar_specs():
        if spec['kind'] not in ('consonants', 'vowels'):
            continue
        for code, by_row in spec['inventory'].items():
            for by_col in by_row.values():
                for cell in by_col.values():
                    inv.setdefault(code, set()).update(phono.phonemes(cell))
    return inv

def _correspondence_tables():
    """{proto-language, in lower case: its table of correspondences} (the tables of one proto-language put together)."""
    by = {}
    for spec in _grammar_specs():
        if spec['kind'] == 'correspondences':
            by.setdefault(spec['proto'].strip().lower(), []).append(spec)
    return {k: sc_lib.merge_specs(v) for k, v in by.items()}

def _text_words(code):
    """[{'form', 'glosses', 'count', 'link', 'label'}]: the words of the texts in language `code`, glossed or not: one for each form, with the glosses it has. The IPA is the entry's phonetic form when the dictionary has the word, otherwise what the orthography table gives."""
    d = get_dict_xml()
    ipa_of = {}
    for el in (d.findall('.//EntréeLexicale') if d is not None else []):
        phon = {n.get('langue', ''): _text_of(n) for n in el.findall('Lemme/FormePhonétique') if _text_of(n)}
        for c, f in _entry_forms_clean(el).items():
            if c == code and phon.get(c):
                ipa_of.setdefault(f, _ipa_norm(phon[c]))
    words = {}
    for line in _corpus_lines():
        if line['lang'] != code:
            continue
        for tok in line['tokens']:
            gloss = (tok.get('gloss') or '').strip()
            if not (tok.get('form') or '').strip():
                continue
            w = words.setdefault(tok['form'], {'form': tok['form'], 'glosses': [], 'count': 0, 'link': line['link'], 'label': line['label']})
            w['count'] += 1
            if gloss and gloss not in w['glosses']:
                w['glosses'].append(gloss)
    return list(words.values()), ipa_of

@app.route('/api/minimal-pairs')
def minimal_pairs():
    """Minimal pairs among the words of the texts in one language: /api/minimal-pairs?lang=code&stress=0&tone=0&indels=1&bound=0&same=0"""
    code = request.args.get('lang', '')
    if code not in LANG_CODES:
        return jsonify({'error': 'Unknown language.'}), 400
    words, ipa_of = _text_words(code)
    bound = _flag('bound', False)
    todo = []
    for w in words:
        c = mp.clean_form(w['form'], bound=bound)
        if c:
            todo.append(dict(w, form=c, ipa=ipa_of.get(_clean_form(w['form'])) or ipa_of.get(c) or _orth_to_ipa(c)))
    inv = _phoneme_inventory().get(code, set())
    res = mp.find_pairs(todo, inv, stress=_flag('stress', False), tone=_flag('tone', False), indels=_flag('indels', True), same_gloss=_flag('same', False))
    res['language'] = code
    res['glossed'] = len(todo)
    res['inventory'] = len(inv)
    return jsonify(res)

def _glossed_ipa_map(code):
    """{orthographic form: IPA} of the entries of the dictionary, in language `code`."""
    d, out = get_dict_xml(), {}
    for el in (d.findall('.//EntréeLexicale') if d is not None else []):
        phon = {n.get('langue', ''): _text_of(n) for n in el.findall('Lemme/FormePhonétique') if _text_of(n)}
        for c, f in _entry_forms_clean(el).items():
            if c == code and phon.get(c):
                out.setdefault(f, _ipa_norm(phon[c]))
    return out

def _entries_with_ipa():
    """[{'id', 'gloss', 'forms': {code: form}, 'ipa': {code: IPA}}] for every entry of the dictionary that has a form (variants are left out)."""
    d, out = get_dict_xml(), []
    _index, glosses = _dictionary_index()
    for el in (d.findall('.//EntréeLexicale') if d is not None else []):
        if el.find('VarianteDe') is not None:
            continue
        forms = {n.get('langue', ''): _lc_first(n.text) for n in el.findall('Lemme/ReprésentationDeForme')
                 if n.get('langue', '') in LANG_CODES and (n.text or '').strip() not in ('', '\u2014')}
        if not forms:
            continue
        phon = {n.get('langue', ''): _ipa_norm(_text_of(n)) for n in el.findall('Lemme/FormePhonétique') if _text_of(n)}
        ident = el.get('identifiant', '')
        out.append({'id': ident, 'gloss': glosses.get(ident, ''), 'forms': forms, 'ipa': {c: phon.get(c) or _orth_to_ipa(_clean_form(f)) for c, f in forms.items()}})
    return out

_TEXT_POOL = {'sig': None, 'by': {}}

def _text_pool(code):
    """The glossed words of the texts in the OTHER languages, as entries for cog_lib.via: [{'id', 'gloss', 'forms': {lang: form}, 'ipa': {lang: IPA}}],
    one for each form and gloss (the first two glosses of a form). What the author has glossed in one language is what can be suggested in another."""
    _corpus_lines()
    if _TEXT_POOL['sig'] != _CORPUS['sig']:
        _TEXT_POOL.update(sig=_CORPUS['sig'], by={})
    if code not in _TEXT_POOL['by']:
        pool = []
        for a in LANG_CODES:
            if a == code:
                continue
            words, _none = _text_words(a)
            ipa_of = _glossed_ipa_map(a)
            for w in words:
                c = mp.clean_form(w['form'])
                if not c:
                    continue
                ipa = ipa_of.get(_clean_form(w['form'])) or ipa_of.get(c) or _orth_to_ipa(c)
                for g in w['glosses'][:2]:
                    pool.append({'id': f'text:{a}:{c}', 'gloss': g, 'forms': {a: c}, 'ipa': {a: ipa}})
        _TEXT_POOL['by'][code] = pool
    return _TEXT_POOL['by'][code]

def _word_ipa(code, form, ipa_of=None):
    c = _clean_form(form)
    return (ipa_of or {}).get(c) or _orth_to_ipa(c)

@app.route('/api/cognate-suggestions')
def cognate_suggestions():
    """The entries that could be these words, by the regular sound changes of the grammar's tables of correspondences, for the author who is glossing
    or reviewing proposals: /api/cognate-suggestions?f=lkn:gēj&f=drg:gēn  ->  {'suggestions': [{id, gloss, proto, protoform, forms, matches: [{lang, form,
    steps}], complete}]}. An entry that has a form of its own in the language of a word is not suggested for it."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    asked = []
    for f in request.args.getlist('f')[:12]:
        code, _sep, form = f.partition(':')
        if code in LANG_CODES and form.strip():
            asked.append((code, form.strip()))
    tables, inv_all, found = _correspondence_tables(), _phoneme_inventory(), {}
    if tables and asked:
        examples_for, ipa_cache = _corr_examples_fn(), {}
        for code, form in asked:
            if code not in ipa_cache:
                ipa_cache[code] = _glossed_ipa_map(code)
            ipa = _word_ipa(code, form, ipa_cache[code])
            for proto, spec in tables.items():
                entries = [e for e in examples_for(spec['proto']) if not e['only'] or code in e['only']]
                for s in cog_lib.suggest(ipa, code, entries, spec, inv_all.get(code, set())):
                    e = s['entry']
                    item = found.setdefault(e['id'], {'id': e['id'], 'gloss': e['gloss'], 'proto': spec['proto'], 'protoform': e['form'], 'forms': e['forms'], 'matches': [], 'complete': True})
                    item['matches'].append({'lang': code, 'form': form, 'steps': s['steps']})
                    item['complete'] = item['complete'] and s['complete']
    if tables and asked:                                           # entries with no proto-form: from their form in another language, through the table
        every = _entries_with_ipa()
        for code, form in asked:
            ipa = _word_ipa(code, form, ipa_cache[code])
            for proto, spec in tables.items():
                for s in cog_lib.via(ipa, code, every, spec, inv_all):
                    e = s['entry']
                    if e['id'] in found:
                        continue
                    found[e['id']] = {'id': e['id'], 'gloss': e['gloss'], 'proto': spec['proto'], 'protoform': '', 'forms': e['forms'], 'complete': False, 'from': s['from'],
                                      'matches': [{'lang': code, 'form': form, 'steps': s['steps']}]}
    asked_here = {(c, mp.clean_form(f)) for c, f in asked}
    texts = {}                                                     # what the author glossed in another language: the same word, by the table
    if tables and asked:
        for code, form in asked:
            ipa = _word_ipa(code, form, ipa_cache[code])
            for proto, spec in tables.items():
                for s in cog_lib.via(ipa, code, _text_pool(code), spec, inv_all, limit=None):
                    e = s['entry']
                    a = s['from']
                    if (a, mp.clean_form(s['form'])) in asked_here:        # the words of this very column are not suggestions for each other
                        continue
                    same = cog_lib.consonants(e['ipa'][a], inv_all.get(a, set())) == cog_lib.consonants(ipa, inv_all.get(code, set())) and e['ipa'][a] == ipa
                    item = texts.setdefault(e['gloss'], {'gloss': e['gloss'], 'sources': []})
                    if not any(x['lang'] == a and x['form'] == s['form'] for x in item['sources']):
                        item['sources'].append({'lang': a, 'form': s['form'], 'steps': s['steps'], 'for': code, 'same': same})
    ranked = sorted(texts.values(), key=lambda x: (not any(ch.islower() for ch in x['gloss']), -len({s['lang'] for s in x['sources']}), not any(s['same'] for s in x['sources']), x['gloss']))
    for x in ranked:
        x['sources'] = sorted(x['sources'], key=lambda s: (not s['same'], s['lang']))[:4]
    out = sorted(found.values(), key=lambda x: (not x['complete'], -len(x['matches'])))
    return jsonify({'suggestions': out[:cog_lib.MAX_SUGGESTIONS], 'texts': ranked[:8]})

@app.route('/api/texts/stats')
def texts_stats():
    """Tokens, types, TTR and Root TTR of each text, of each collection (fieldnotes, recordings, papers) and by language."""
    unit = request.args.get('unit', 'word')
    lines = _corpus_lines()
    if unit not in conc.UNITS:
        return jsonify({'error': 'Unknown unit.'}), 400
    if unit not in _CORPUS['stats']:
        _CORPUS['stats'][unit] = conc.corpus_stats(lines, unit=unit)
    return jsonify(_CORPUS['stats'][unit])

@app.route('/api/concordance')
def concordance_search():
    """Search the texts for a string: /api/concordance?q=…&scope=forms|glosses|translation&match=anywhere|word|morpheme
    &case=1&diac=0&lang=code&source=fieldnotes,recording,papers&width=6&limit=1000"""
    q = request.args.get('q', '')
    try:
        width, limit = int(request.args.get('width', 6)), int(request.args.get('limit', 1000))
    except ValueError:
        return jsonify({'error': 'width and limit must be numbers.'}), 400
    sources = [s for s in request.args.get('source', '').split(',') if s]
    if any(s not in _SOURCE_LABELS for s in sources):
        return jsonify({'error': 'Unknown source.'}), 400
    try:
        res = conc.search(_corpus_lines(), q, scope=request.args.get('scope', 'forms'), match=request.args.get('match', 'anywhere'),
                          ignore_case=_flag('case', True), ignore_diacritics=_flag('diac', False), lang=request.args.get('lang') or None,
                          sources=sources or None, width=width, limit=limit, annotate=_form_annotator())
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(res)

_SUGGEST_PER_LANG = 40

def _cite_key(line):
    """The {{cite: …}} key of a corpus line: fieldnotes#group#sentence, papers#sentence, or file.xml#sentence."""
    kind, _, ref = (line.get('tkey') or '').partition(':')
    sid = line.get('sid', '')
    if kind == 'fieldnotes' and ref.isdigit():
        return f'fieldnotes#{ref}#{sid}'
    if kind == 'papers':
        return f'papers#{sid}'
    if kind == 'recording' and ref:
        return f'{ref}#{sid}'
    return ''

@app.route('/api/cite/search')
def cite_search():
    """The sentences of the corpus that can be cited in the grammar, for the editor's picker: /api/cite/search?q=… finds the text in a sentence (any
    language) or in its translation, or a key written out (fieldnotes#0#d01.Road:23). One result for each citable sentence."""
    q = (request.args.get('q') or '').strip()[:200]
    if len(q) < 2:
        return jsonify({'results': []})
    fold = lambda t: ''.join(c for c in unicodedata.normalize('NFD', str(t or '')) if unicodedata.category(c) != 'Mn').lower()
    needle = fold(q)
    out, by_key = [], {}
    for line in _corpus_lines():
        key = _cite_key(line)
        if not key:
            continue
        if key.lower() != q.lower() and needle not in fold(line.get('text')) and needle not in fold(line.get('translation')):
            continue
        r = by_key.get(key)
        if r is None:
            if len(out) >= 40:
                continue
            r = by_key[key] = {'key': key, 'label': line.get('label', ''), 'translation': conc.nfc(line.get('translation', '')), 'texts': []}
            out.append(r)
        r['texts'].append({'lang': line.get('lang', ''), 'text': conc.nfc(line.get('text', ''))})
    return jsonify({'results': out})

@app.route('/api/cite/preview')
def cite_preview():
    """A sentence as {{cite: key}} shows it, for the picker where the author chooses the columns to keep: {html, translation}."""
    key = (request.args.get('key') or '').strip()
    html = build_citation(key, 1)
    m = re.search(r'<div class="cite-transl">\u2018(.*?)\u2019</div>', html, re.S)
    return jsonify({'html': html, 'translation': _html.unescape(re.sub(r'<[^>]+>', '', m.group(1))) if m else '', 'error': 'shortcode-error' in html})

@app.route('/api/dictionary/example-suggestions', methods=['POST'])
def dictionary_example_suggestions():
    """For the entry being edited: the sentences of the corpus where its word (its form in each language) appears, one suggestion for each
    sentence that can be cited. Body: {forms: {code: form}}. A sentence found in several languages is one suggestion with all of them.
    The suggestions say how the word is glossed there, so that the editor can offer each to the sense it fits."""
    data = request.get_json(silent=True) or {}
    forms = data.get('forms') if isinstance(data.get('forms'), dict) else {}
    lines = _corpus_lines()
    by_key, order = {}, []
    for code, raw in forms.items():
        form = _clean_form(str(raw or ''))
        if code not in LANG_CODES or not form or form == '\u2014' or len(form) > 80:
            continue
        match = 'phrase' if ' ' in form else 'word'
        n = 0
        for line in lines:
            if line.get('lang') != code:
                continue
            key = _cite_key(line)
            if not key:
                continue
            text = conc._scope_text(line, 'forms')
            spans = conc.find_spans(text, form, match, True, False)
            if not spans:
                continue
            n += 1
            if n > _SUGGEST_PER_LANG:
                break
            left, found, right, _lc, _rc = conc.context(text, spans[0], 8)
            toks = [t for t, pos in zip(line.get('tokens', []), conc.align_tokens(line.get('text', ''), line.get('tokens', []))) if pos and pos[0] < spans[0][1] and pos[1] > spans[0][0]]
            gloss = ' '.join(t['gloss'] for t in toks if t.get('gloss'))
            sug = by_key.get(key)
            if sug is None:
                sug = by_key[key] = {'key': key, 'src': line.get('src'), 'label': line.get('label', ''), 'link': line.get('link', ''),
                                     'translation': conc.nfc(line.get('translation', '')), 'hits': []}
                order.append(key)
            sug['hits'].append({'lang': code, 'left': left, 'match': found, 'right': right, 'gloss': gloss, 'sentence': conc.nfc(line.get('text', ''))})
    return jsonify({'suggestions': [by_key[k] for k in order]})

# ══════════════════════════════════════════════════════════════
#  REFERENCES (the project's bibliography, APA 7)
#  project/references.json holds what the author typed in the form; the formatting is done by references.py.
#  {{source: key}} cites one in the grammar; the References page lists them; they export to BibTeX and EndNote.
# ══════════════════════════════════════════════════════════════
import threading as _threading
_REFS_LOCK = _threading.Lock()

def _refs_load():
    try:
        with open(REFERENCES_FILE, encoding='utf-8') as f:
            raw = (json.load(f) or {}).get('references', [])
    except (OSError, ValueError):
        return []
    out, taken = [], set()
    for r in raw if isinstance(raw, list) else []:
        c, err = refs_lib.clean(r)
        if c is None:
            continue
        c['id'] = c['id'] or refs_lib.suggest_id(c, taken)
        if c['id'] in taken:
            continue
        taken.add(c['id'])
        out.append(c)
    return out

def _refs_save(refs):
    os.makedirs(os.path.dirname(REFERENCES_FILE) or '.', exist_ok=True)
    tmp = REFERENCES_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'references': refs}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, REFERENCES_FILE)

_NOTE_RE = re.compile(r'\{\{\s*note\s*:((?:[^{}]|\{\{[^{}]*\}\})*)\}\}', re.S)          # {{note: text}}, the text may hold other shortcodes
_SOURCE_RE = re.compile(r'\{\{\s*source\s*:\s*([^\}]+)\}\}')

def _grammar_citations():
    """{reference key: [grammar section ids that cite it]} (a citation by author and year counts for the reference it finds)"""
    found = {}
    refs = _refs_load()
    ctx = refs_lib.Context(refs)
    keys = {r['id'] for r in refs}
    try:
        names = sorted(os.listdir(GRAMMAR_FOLDER))
    except OSError:
        return found
    for fn in names:
        if not fn.endswith('.md'):
            continue
        with open(os.path.join(GRAMMAR_FOLDER, fn), encoding='utf-8') as f:
            text = f.read()
        for m in _SOURCE_RE.finditer(text):
            for key, _loc, _nar in refs_lib.parse_source_spec(_html.unescape(m.group(1)), keys):
                ref, _why = refs_lib.find_reference(key, refs, ctx)
                rid = ref['id'] if ref else key
                if fn[:-3] not in found.setdefault(rid, []):
                    found[rid].append(fn[:-3])
    return found

def _resolve_sources(spec):
    """Parse a {{source: …}} spec against the stored references: each item is a key, or the author(s) and year as one writes
    them in the text (Smith 2020b). Returns (items, narrative, ctx, problems); a problem is a ready-made message."""
    refs = _refs_load()
    ctx = refs_lib.Context(refs)
    items, problems, narrative = [], [], False
    for what, loc, nar in refs_lib.parse_source_spec(spec, {r['id'] for r in refs}):
        ref, why = refs_lib.find_reference(what, refs, ctx)
        if ref:
            items.append((ref, loc))
            narrative = narrative or nar
        elif why.startswith('ambiguous'):
            problems.append(f'Ambiguous reference: {what} ({why[len("ambiguous: "):]}): add the letter')
        else:
            problems.append(f'Reference not found: {what}')
    return items, narrative, ctx, problems

def build_source_cite(spec):
    """{{source: smith2020, p. 12}} -> (Smith, 2020, p. 12), a link to the reference with the full APA entry on hover."""
    items, narrative, ctx, missing = _resolve_sources(spec)
    if missing and not items:
        return f'<span class="shortcode-error">{_esc("; ".join(missing))}</span>'
    text, parts = refs_lib.intext(items, ctx, narrative and len(items) == 1)
    byid = {r['id']: r for r, _ in items}
    def link(label, rid):
        return (f'<a class="source-cite" href="references.html#{_esc(rid)}" '
                f'data-ref="{_esc(refs_lib.apa(byid[rid], ctx)[0], quote=True)}">{_esc(label)}</a>')
    if narrative and len(items) == 1:
        out = link(parts[0][0], parts[0][1])
    else:
        out = '(' + '; '.join(link(t, rid) for t, rid in parts) + ')'
    if missing:
        out += f' <span class="shortcode-error">{_esc("; ".join(missing))}</span>'
    return out

def _source_latex(spec, cited):
    items, narrative, ctx, missing = _resolve_sources(spec)
    if missing and not items:
        return f'\\textit{{[{_le("; ".join(missing))}]}}'
    text, _parts = refs_lib.intext(items, ctx, narrative and len(items) == 1)
    cited.update(r['id'] for r, _ in items)
    return _le(text)

def _cited_positions(refs):
    """{reference id: where the grammar first cites it} (the sections in their order, the citations in theirs)."""
    pos, n = {}, 0
    ctx, keys = refs_lib.Context(refs), {r['id'] for r in refs}
    try:
        names = sorted(os.listdir(GRAMMAR_FOLDER))
    except OSError:
        return pos
    for fn in names:
        if not fn.endswith('.md'):
            continue
        with open(os.path.join(GRAMMAR_FOLDER, fn), encoding='utf-8') as f:
            text = f.read()
        for m in _SOURCE_RE.finditer(text):
            for what, _loc, _nar in refs_lib.parse_source_spec(_html.unescape(m.group(1)), keys):
                ref, _why = refs_lib.find_reference(what, refs, ctx)
                if ref and ref['id'] not in pos:
                    pos[ref['id']] = n
                n += 1
    return pos

def _describe_groups(groups, before):
    """What the author's window needs to know about the references that share their authors and year."""
    old_ids, cited_pos, cited_in = {r['id'] for r in before}, _cited_positions(before), _grammar_citations()
    out = []
    for key, members in groups:
        suggested = refs_lib.suggest_letters(members, cited_pos)
        base = refs_lib.split_year(members[0].get('year'))[0]
        plain = lambda r: dict(r, year=base)
        ctx0 = refs_lib.Context([plain(members[0])])
        out.append({'who': refs_lib.author_text(plain(members[0]), ctx0), 'year': base, 'anyCited': any(m['id'] in cited_pos for m in members),
                    'members': [{'id': m['id'], 'isNew': m['id'] not in old_ids, 'letter': refs_lib.split_year(m.get('year'))[1], 'suggested': suggested[m['id']],
                                 'text': refs_lib.apa(plain(m), refs_lib.Context([plain(m)]))[1], 'html': refs_lib.apa(plain(m), refs_lib.Context([plain(m)]))[0],
                                 'citedIn': cited_in.get(m['id'], []), 'cited': m['id'] in cited_pos} for m in members]})
    return out

def _letters_step(before, after, touched, letters):
    """Where a save may put a reference in a group with the same authors and year: returns (references to keep, groups, error).
    The references are None while the author has still to choose (groups says what); the error is why the choice was refused."""
    groups = refs_lib.groups_needing_choice(before, after, touched)
    if not groups:
        return after, [], None
    if letters is None:
        return None, groups, None
    final, err = refs_lib.apply_letters(after, groups, letters)
    return final, groups, err

def _needs_letters_response(groups, before):
    return jsonify({'ok': False, 'error': 'These references share their authors and year: choose their letters.', 'needsLetters': _describe_groups(groups, before)}), 409

def _rewrite_letters_in_grammar(old_refs, new_refs):
    """The citations by author and year in the grammar follow the letters. Returns [(section, [(old, new) ...])]."""
    changed = []
    for fn in sorted(os.listdir(GRAMMAR_FOLDER)):
        if not fn.endswith('.md'):
            continue
        path = os.path.join(GRAMMAR_FOLDER, fn)
        with open(path, encoding='utf-8') as f:
            text = f.read()
        done = []
        def fix(m):
            spec, ch = refs_lib.rewrite_source_spec(m.group(1), old_refs, new_refs)
            done.extend(ch)
            return '{{source:' + (' ' if not m.group(1).startswith(' ') else '') + spec.lstrip(' ') + '}}' if ch else m.group(0)
        new_text = _SOURCE_RE.sub(fix, text)
        if new_text != text:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(new_text)
            changed.append((fn[:-3], done))
    return changed

def _ref_view(r, ctx, cited_in=None):
    html_, text_ = refs_lib.apa(r, ctx)
    return dict(r, html=html_, text=text_, yearDisplay=ctx.year(r),
                intext=refs_lib.intext([(r, '')], ctx)[0], narrative=refs_lib.intext([(r, '')], ctx, True)[0],
                citedIn=(cited_in or {}).get(r['id'], []))

@app.route('/api/references')
def references_list():
    refs = _refs_load()
    ctx = refs_lib.Context(refs)
    cited = _grammar_citations()
    return jsonify({'references': [_ref_view(r, ctx, cited) for r in ctx.sorted()],
                    'types': [{'id': i, 'label': l} for i, l in refs_lib.TYPES]})

@app.route('/api/references/preview', methods=['POST'])
def references_preview():
    """How a reference that is being typed will look (the author's form calls this as they type)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    ref, err = refs_lib.clean(data)
    if err:
        return jsonify({'ok': False, 'error': err})
    others = [r for r in _refs_load() if r['id'] != (data.get('editing') or '')]
    taken = {r['id'] for r in others}
    ref['id'] = ref['id'] or refs_lib.suggest_id(ref, taken)
    ctx = refs_lib.Context(others + [ref])
    view = _ref_view(ref, ctx)
    view['suggestedId'] = refs_lib.suggest_id(ref, taken)
    before = _refs_load()
    same_id = [dict(r, id=ref['id']) if r['id'] == (data.get('editing') or '') else r for r in before]
    groups = refs_lib.groups_needing_choice(same_id, others + [ref], {ref['id']})
    view['sharesYear'] = [{'id': m['id'], 'text': refs_lib.apa(dict(m, year=refs_lib.split_year(m.get('year'))[0]), refs_lib.Context([m]))[1]} for _k, ms in groups for m in ms if m['id'] != ref['id']]
    return jsonify({'ok': True, 'view': view})

@app.route('/api/references', methods=['POST'])
def references_create():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    ref, err = refs_lib.clean(request.get_json(silent=True) or {})
    if err:
        return jsonify({'ok': False, 'error': err}), 400
    letters = (request.get_json(silent=True) or {}).get('letters')
    with _REFS_LOCK:
        refs = _refs_load()
        taken = {r['id'] for r in refs}
        if ref['id'] and ref['id'] in taken:
            return jsonify({'ok': False, 'error': f'The key "{ref["id"]}" is already used by another reference.'}), 409
        ref['id'] = ref['id'] or refs_lib.suggest_id(ref, taken)
        final, groups, err = _letters_step(refs, refs + [ref], {ref['id']}, letters)
        if err:
            return jsonify({'ok': False, 'error': err}), 400
        if final is None:
            return _needs_letters_response(groups, refs)
        _refs_save(final)
        updated = _rewrite_letters_in_grammar(refs, final) if groups else []
    return jsonify({'ok': True, 'id': ref['id'], 'lettered': bool(groups), 'updatedCitations': [{'section': s, 'changes': c} for s, c in updated]})

def _rename_in_grammar(old, new):
    """Rewrite {{source: old …}} as {{source: new …}} in every grammar section. Returns the sections changed."""
    changed = []
    for fn in sorted(os.listdir(GRAMMAR_FOLDER)):
        if not fn.endswith('.md'):
            continue
        path = os.path.join(GRAMMAR_FOLDER, fn)
        with open(path, encoding='utf-8') as f:
            text = f.read()
        def fix(m):
            chunks = m.group(1).split(';')
            for i, ch in enumerate(chunks):
                core = ch.lstrip()
                head = re.match(r'[^,;\s}]+', core)
                if head and head.group(0).lower() == old:
                    chunks[i] = ch[:len(ch) - len(core)] + new + core[len(head.group(0)):]
            return '{{source:' + (' ' if not m.group(1).startswith(' ') else '') + ';'.join(chunks) + '}}'
        new_text = _SOURCE_RE.sub(fix, text)
        if new_text != text:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(new_text)
            changed.append(fn[:-3])
    return changed

@app.route('/api/references/<ref_id>', methods=['PUT'])
def references_update(ref_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    ref, err = refs_lib.clean(request.get_json(silent=True) or {})
    if err:
        return jsonify({'ok': False, 'error': err}), 400
    with _REFS_LOCK:
        refs = _refs_load()
        idx = next((i for i, r in enumerate(refs) if r['id'] == ref_id), None)
        if idx is None:
            return jsonify({'ok': False, 'error': 'Reference not found.'}), 404
        new_id = ref['id'] or ref_id
        if new_id != ref_id and any(r['id'] == new_id for r in refs):
            return jsonify({'ok': False, 'error': f'The key "{new_id}" is already used by another reference.'}), 409
        ref['id'] = new_id
        after = list(refs); after[idx] = ref
        same_id = [dict(r, id=new_id) if r['id'] == ref_id else r for r in refs]          # to compare the groups as they were, under the new key
        final, groups, err = _letters_step(same_id, after, {new_id}, (request.get_json(silent=True) or {}).get('letters'))
        if err:
            return jsonify({'ok': False, 'error': err}), 400
        if final is None:
            return _needs_letters_response(groups, same_id)
        updated = _rewrite_letters_in_grammar(same_id, final) if groups else []
        _refs_save(final)
        renamed_in = _rename_in_grammar(ref_id, new_id) if new_id != ref_id else []
    return jsonify({'ok': True, 'id': new_id, 'updatedGrammarSections': renamed_in, 'lettered': bool(groups), 'updatedCitations': [{'section': s, 'changes': c} for s, c in updated]})

@app.route('/api/references/<ref_id>', methods=['DELETE'])
def references_delete(ref_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    with _REFS_LOCK:
        refs = _refs_load()
        kept = [r for r in refs if r['id'] != ref_id]
        if len(kept) == len(refs):
            return jsonify({'ok': False, 'error': 'Reference not found.'}), 404
        _refs_save(kept)
    return jsonify({'ok': True, 'citedIn': _grammar_citations().get(ref_id, [])})

def _export_name(ext):
    return f"{re.sub(r'[^a-z0-9]+', '-', str(PROJECT.get('id') or 'dbt').lower()).strip('-') or 'dbt'}-references.{ext}"

@app.route('/api/references/export/bibtex')
def references_export_bibtex():
    return Response(refs_lib.to_bibtex(_refs_load()), mimetype='text/plain; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{_export_name("bib")}"'})

@app.route('/api/references/export/endnote')
def references_export_endnote():
    return Response(refs_lib.to_endnote(_refs_load()), mimetype='text/plain; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{_export_name("enw")}"'})

# One reference as a file, for anybody: BibTeX or EndNote, to drop into one's own reference manager
@app.route('/api/references/<ref_id>/export/<fmt>')
def references_export_one(ref_id, fmt):
    if fmt not in ('bibtex', 'endnote'):
        return jsonify({'error': 'Unknown format.'}), 404
    ref = next((r for r in _refs_load() if r['id'] == ref_id), None)
    if ref is None:
        return jsonify({'error': 'Reference not found.'}), 404
    body = refs_lib.to_bibtex([ref]) if fmt == 'bibtex' else refs_lib.to_endnote([ref])
    return Response(body, mimetype='text/plain; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="{ref_id}.{"bib" if fmt == "bibtex" else "enw"}"'})

_FORMAT_NAMES = {'bibtex': 'BibTeX', 'endnote': 'EndNote', 'ris': 'RIS'}

@app.route('/api/references/import', methods=['POST'])
def references_import():
    """Read lists of references in BibTeX, EndNote (tagged format) or RIS: {files: [{name, text}], text: 'pasted', commit: false}.
    Without commit nothing is saved: the answer says what would happen to each reference (new, renamed, duplicate, rejected)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    if (request.content_length or 0) > 3 * refs_lib.MAX_IMPORT_CHARS:
        return jsonify({'ok': False, 'error': 'That is too much to read at once (more than 2 million characters).'}), 413
    data = request.get_json(silent=True) or {}
    sources = [(str(f.get('name') or 'file')[:120], f.get('text')) for f in (data.get('files') or [])[:50] if isinstance(f, dict)]
    if isinstance(data.get('text'), str) and data['text'].strip():
        sources.append(('the pasted text', data['text']))
    sources = [(n, t) for n, t in sources if isinstance(t, str)]
    if not sources:
        return jsonify({'ok': False, 'error': 'Choose a file, or paste the references.'}), 400
    if sum(len(t) for _n, t in sources) > refs_lib.MAX_IMPORT_CHARS:
        return jsonify({'ok': False, 'error': 'That is too much to read at once (more than 2 million characters).'}), 413
    items, formats, unrecognised = [], [], []
    for name, text in sources:
        fmt, found = refs_lib.parse_references(text)
        if not fmt:
            unrecognised.append(name); continue
        formats.append({'name': name, 'format': _FORMAT_NAMES[fmt], 'count': len(found)})
        items += [dict(it, source=name) for it in found]
    if not items:
        return jsonify({'ok': False, 'error': 'No references were found: the file should be in BibTeX (.bib), EndNote (.enw) or RIS (.ris) format.',
                        'unrecognised': unrecognised}), 400
    commit = bool(data.get('commit'))
    with _REFS_LOCK:
        existing = _refs_load()
        add, report = refs_lib.merge_import(existing, items)
        final, groups, err = _letters_step(existing, existing + add, {r['id'] for r in add}, data.get('letters') if commit else None)
        if commit and add and err:
            return jsonify({'ok': False, 'error': err}), 400
        if commit and add and final is None:
            return _needs_letters_response(groups, existing)
        updated = []
        if commit and add:
            updated = _rewrite_letters_in_grammar(existing, final) if groups else []
            _refs_save(final)
    ctx = refs_lib.Context(existing + add)
    byid = {r['id']: r for r in add}
    entries = [{'status': x['status'], 'id': x['id'], 'source': x['source'], 'what': x.get('what', ''), 'error': x.get('error'), 'warnings': x.get('warnings', []),
                'html': refs_lib.apa(byid[x['id']], ctx)[0] if x['status'] in ('new', 'renamed') else ''} for x in report]
    counts = {k: sum(1 for e in entries if e['status'] == k) for k in ('new', 'renamed', 'duplicate', 'rejected')}
    return jsonify({'ok': True, 'committed': bool(commit and add), 'counts': counts, 'formats': formats, 'unrecognised': unrecognised, 'entries': entries,
                    'needsLetters': len(groups) if not commit else 0, 'updatedCitations': [{'section': s, 'changes': c} for s, c in updated]})

# ══════════════════════════════════════════════════════════════
#  GRAMMAR RENDERER
#  Pass 1: Markdown → HTML
#  Pass 2: resolve {{example:…}}, {{cite:…}}, {{entry:…}} and {{source:…}} shortcodes
# ══════════════════════════════════════════════════════════════

_MD = md_lib.Markdown(extensions=['extra', 'tables', 'attr_list', 'toc'])

_SECTION_ITEMS = {}                                            # (file, mtime, size, languages) -> what a section can be referred to by

def _count_captions(source):
    """(tables, figures) of a section: what the page numbers (see _section_items)."""
    found = _section_items(source)
    return len(found['tables']), len(found['figures'])

def _section_items(source):
    """What a section holds that has a number: its tables (the charts that can be shown) and its figures (the images alone in their paragraph),
    each as (label, caption), in the order of the text."""
    md_text, blocks = phono.extract(source)
    html = md_lib.Markdown(extensions=['extra', 'tables', 'attr_list', 'toc']).convert(md_text)
    return {'tables': phono.list_charts(blocks, PROJECT['languages']), 'figures': captions_lib.list_figures(html)}

def _all_section_items():
    """[(section id, items)] for all the sections, in the order of the grammar (the file names). A file is read again only when it changed."""
    out = []
    try:
        names = sorted(n for n in os.listdir(GRAMMAR_FOLDER) if n.endswith('.md'))
    except OSError:
        return out
    codes = tuple(l['code'] for l in PROJECT['languages'])
    for name in names:
        path = os.path.join(GRAMMAR_FOLDER, name)
        try:
            st = os.stat(path)
            key = (path, st.st_mtime_ns, st.st_size, codes)
            if key not in _SECTION_ITEMS:
                with open(path, encoding='utf-8') as fh:
                    _SECTION_ITEMS[key] = _section_items(fh.read())
            out.append((name[:-3], _SECTION_ITEMS[key]))
        except OSError:
            continue
    return out

def _caption_index():
    """(items, by_label, duplicates): every numbered table and figure of the grammar, and what {{ref: label}} can refer to."""
    return captions_lib.build_index(_all_section_items())

def _caption_offsets(section_id):
    """(tables, figures) in the sections before this one, in the order of the grammar: the numbers of its own begin after these."""
    here = re.sub(r'[^a-zA-Z0-9_]', '', section_id)
    t = f = 0
    for sid, found in _all_section_items():
        if sid + '.md' >= here + '.md':
            break
        t, f = t + len(found['tables']), f + len(found['figures'])
    return t, f

def render_grammar(md_text, offsets=(0, 0), glossary_base='glossary.html', ref_base=''):
    """A section as HTML. `offsets` = the tables and figures of the sections before it, so that its captions are numbered on from them."""
    md_text, phono_blocks = phono.extract(md_text)            # the phonological charts are lifted out before Markdown can touch them
    _MD.reset()
    html = _MD.convert(md_text)
    html, _n = captions_lib.number_figures(html, offsets[1], PROJECT['captions'])        # an image alone in its paragraph: a numbered figure

    # A shortcode alone on a line becomes <p>{{…}}</p>; the block it expands to must not sit in a <p>
    html = re.sub(r'<p>\s*(\{\{\s*(?:example|cite)\s*:[^}]*\}\})\s*</p>', r'\1', html)

    # {{note: text}}: a note for the margin, numbered in the order of the text (the number is repeated beside the note)
    notes = [0]
    def _note(m):
        notes[0] += 1
        n = notes[0]
        return f'<sup class="fn-ref">{n}</sup><span class="fn-note"><sup class="fn-num">{n}</sup>{m.group(1).strip()}</span>'
    html = _NOTE_RE.sub(_note, html)

    # {{example:}} and {{cite:}} share one counter, numbered in document order
    counter = [0]
    def _numbered(m):
        counter[0] += 1
        kind, arg = m.group(1), m.group(2).strip()
        return (build_example_table(arg, counter[0]) if kind == 'example'
                else build_citation(arg, counter[0]))
    html = re.sub(r'\{\{\s*(example|cite)\s*:\s*([^\}]+)\}\}', _numbered, html)

    html = re.sub(
        r'\{\{\s*entry\s*:\s*([^\}]+)\}\}',
        lambda m: build_entry_chip(m.group(1).strip()),
        html
    )
    html = _SOURCE_RE.sub(lambda m: build_source_cite(_html.unescape(m.group(1)).strip()), html)
    html = phono.put_back(html, phono_blocks, PROJECT['languages'], 'html', offsets[0], PROJECT['captions'], resolver=_entry_resolver() if any('lexical' in b for b in phono_blocks) else None,
                         examples_for=_corr_examples_fn() if any('correspondences' in b for b in phono_blocks) else None)
    html = captions_lib.expand_refs(html, _caption_index()[1], PROJECT['captions'], ref_base)   # {{ref: label}}: Table 2, Figure 3 ... with the number they have now
    return glossary_lib.expand(html, glossary_lib.entry_index(GLOSSARY_FOLDER)[1], glossary_base)   # {{glossary: id}}: a link to the entry of the Glossary


def _section_path(section_id):
    # Sanitise: only allow alphanumeric + underscore to prevent path traversal
    safe = re.sub(r'[^a-zA-Z0-9_]', '', section_id)
    return os.path.join(GRAMMAR_FOLDER, f'{safe}.md')


# ══════════════════════════════════════════════════════════════
#  API ROUTES
# ══════════════════════════════════════════════════════════════

# ── Auth ──────────────────────────────────────────────────────

@app.route('/api/auth/status')
def auth_status():
    return jsonify({'logged_in': bool(session.get('author'))})


_LOGIN_LIMITER = security.LoginLimiter()

def _too_many(key):
    wait = _LOGIN_LIMITER.blocked_for(key)
    if wait:
        return jsonify({'ok': False, 'error': f'Too many wrong passwords. Try again in {wait // 60 + 1} min.'}), 429
    return None

@app.route('/api/auth/login', methods=['POST'])
def auth_login():
    data = request.get_json(silent=True) or {}
    key = request.remote_addr or '?'
    refused = _too_many(key)
    if refused:
        return refused
    if not security.password_configured():
        return jsonify({'ok': False, 'error': 'No author password has been set on this server yet. '
                        'On the server, run: python app.py --set-password'}), 403
    if security.check_password(data.get('password')):
        _LOGIN_LIMITER.reset(key)
        session['author'] = True
        return jsonify({'ok': True})
    _LOGIN_LIMITER.fail(key)
    return jsonify({'ok': False, 'error': 'Wrong password'}), 401

@app.route('/api/auth/password', methods=['POST'])
def auth_change_password():
    """Change the author's password (author only, and the current password must be given again)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    key = request.remote_addr or '?'
    refused = _too_many(key)
    if refused:
        return refused
    if not security.check_password(data.get('current')):
        _LOGIN_LIMITER.fail(key)
        return jsonify({'ok': False, 'error': 'The current password is not right.'}), 403
    problem = security.validate_new_password(data.get('new'))
    if problem:
        return jsonify({'ok': False, 'error': problem}), 400
    security.set_password(data['new'])
    return jsonify({'ok': True})


@app.route('/api/auth/logout', methods=['POST'])
def auth_logout():
    session.pop('author', None)
    return jsonify({'ok': True})


# ── XML upload ────────────────────────────────────────────────

def _handle_upload(filename):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'No file provided'}), 400
    try:
        etree.parse(f)          # validate XML before saving
    except etree.XMLSyntaxError as e:
        return jsonify({'error': f'Invalid XML: {e}'}), 400
    f.seek(0)
    f.save(os.path.join(UPLOAD_FOLDER, filename))
    if filename == 'dictionary.xml':           # an uploaded dictionary gets the same care as the shipped one
        _auto_orthography(); _auto_ipa()
    return jsonify({'ok': True, 'message': f'{filename} saved.'})


@app.route('/api/upload/dictionary', methods=['POST'])
def upload_dictionary():
    return _handle_upload('dictionary.xml')


# ── Importing any XML dictionary: the wizard (the logic of LExport: https://lexport-anonymous.streamlit.app/) ──
# The author uploads a file in any schema; the server keeps it under a random token for an hour while the wizard asks which node is what, then
# converts it into the DBT's own format. Nothing is written to the dictionary until the author confirms, and the dictionary is backed up first.
_IMPORT_DIR = os.path.join(UPLOAD_FOLDER, 'import')
_IMPORT_TTL = 3600
_IMPORT_CACHE = {}                                  # token -> (time, root, filename): parsing a large file again at each step would be slow

def _import_forget_old():
    now = time.time()
    try:
        for n in os.listdir(_IMPORT_DIR):
            p = os.path.join(_IMPORT_DIR, n)
            if now - os.path.getmtime(p) > _IMPORT_TTL:
                os.remove(p)
    except OSError:
        pass
    for t in [t for t, v in _IMPORT_CACHE.items() if now - v[0] > _IMPORT_TTL]:
        _IMPORT_CACHE.pop(t, None)

def _import_load(token):
    """(root, filename) of an uploaded file, or None if the token is not one of ours or has expired."""
    if not isinstance(token, str) or not re.fullmatch(r'[0-9a-f]{32}', token):
        return None
    hit = _IMPORT_CACHE.get(token)
    if hit:
        return hit[1], hit[2]
    p = os.path.join(_IMPORT_DIR, token + '.xml')
    try:
        with open(p, 'rb') as f:
            data = f.read()
        with open(p + '.name', encoding='utf-8') as f:
            name = f.read()
        root, _ns = xmlimport_lib.parse(data)
    except (OSError, ValueError):
        return None
    if len(_IMPORT_CACHE) >= 3:
        _IMPORT_CACHE.pop(min(_IMPORT_CACHE, key=lambda t: _IMPORT_CACHE[t][0]), None)
    _IMPORT_CACHE[token] = (time.time(), root, name)
    return root, name

def _import_guard():
    """(root, filename, body) for a request of the wizard, or (None, None, response) if it is not allowed or the file is gone."""
    if not session.get('author'):
        return None, None, (jsonify({'error': 'Unauthorized'}), 401)
    body = request.get_json(silent=True) or {}
    loaded = _import_load(body.get('token'))
    if not loaded:
        return None, None, (jsonify({'error': 'This upload has expired: choose the file again.'}), 410)
    return loaded[0], loaded[1], body

@app.route('/api/import/dictionary/parse', methods=['POST'])
def import_parse():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'No file provided'}), 400
    data = f.read(xmlimport_lib.MAX_BYTES + 1)
    try:
        root, had_ns = xmlimport_lib.parse(data)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    _import_forget_old()
    os.makedirs(_IMPORT_DIR, exist_ok=True)
    token = secrets.token_hex(16)
    with open(os.path.join(_IMPORT_DIR, token + '.xml'), 'wb') as out:
        out.write(data)
    name = os.path.basename(f.filename or 'dictionary.xml')[:120]
    with open(os.path.join(_IMPORT_DIR, token + '.xml.name'), 'w', encoding='utf-8') as out:
        out.write(name)
    _IMPORT_CACHE[token] = (time.time(), root, name)
    return jsonify({'ok': True, 'token': token, 'filename': name, 'bytes': len(data), 'namespaces': had_ns, 'native': xmlimport_lib.is_native(root),
                    'rootTag': root.tag, 'candidates': xmlimport_lib.entry_candidates(root)[:60],
                    'project': {'languages': [{'code': l['code'], 'name': l['name']} for l in _LANGS]}})

@app.route('/api/import/dictionary/inspect', methods=['POST'])
def import_inspect():
    root, name, body = _import_guard()
    if root is None:
        return body
    tag = body.get('entryTag')
    ents = xmlimport_lib.entries(root, tag) if isinstance(tag, str) and tag else []
    if not ents:
        return jsonify({'error': 'No entry found with that node.'}), 400
    paths, sampled = xmlimport_lib.describe_paths(root, tag)
    return jsonify({'ok': True, 'count': len(ents), 'sampled': sampled, 'paths': paths, 'samples': xmlimport_lib.sample_xml(root, tag), 'entryAttrs': xmlimport_lib.entry_attrs(root, tag),
                    'suggestion': xmlimport_lib.suggest(root, tag, paths)})

@app.route('/api/import/dictionary/values', methods=['POST'])
def import_values():
    root, name, body = _import_guard()
    if root is None:
        return body
    field = body.get('field') if isinstance(body.get('field'), dict) else {}
    try:
        vals = xmlimport_lib.unique_values(root, body.get('entryTag'), field)
    except (ValueError, SyntaxError) as e:
        return jsonify({'error': f'Not a valid path: {e}'}), 400
    return jsonify({'ok': True, 'values': [{'value': v, 'count': n} for v, n in vals]})

def _import_convert(root, body, limit=None, existing_ids=None, example_start=None):
    cfg = body.get('config')
    errors = xmlimport_lib.validate_config(root, cfg, LANG_CODES)
    if errors:
        return None, None, errors
    try:
        els, rep = xmlimport_lib.convert(root, cfg, LANG_CODES, existing_ids, limit, example_start)
    except (ValueError, SyntaxError) as e:
        return None, None, [str(e)]
    return cfg, (els, rep), []

@app.route('/api/import/dictionary/preview', methods=['POST'])
def import_preview():
    root, name, body = _import_guard()
    if root is None:
        return body
    cfg, done, errors = _import_convert(root, body)
    if errors:
        return jsonify({'ok': False, 'errors': errors}), 400
    els, rep = done
    texts = rep.pop('_texts', {})                                   # the sentences are for the commit; the preview shows a few
    sample = [{'language': c, 'form': i['form'], 'translation': i['transl']} for c, v in texts.items() for i in v[:3]][:6]
    return jsonify({'ok': True, 'report': rep, 'coverage': xmlimport_lib.output_coverage(els, cfg), 'examplesSample': sample,
                    'xml': [etree.tostring(e, encoding='unicode', pretty_print=True)[:2500] for e in els[:5]]})

def _example_text_start(code):
    """How many sentences the text of imported examples in this language already has (the numbering goes on from there when entries are added)."""
    path = os.path.join(TRANSCRIPTIONS_FOLDER, xmlimport_lib.examples_filename(code))
    try:
        ids = [s.get('id', '') for s in etree.parse(path, _XML_PARSER).getroot().findall('S')]
    except (OSError, etree.XMLSyntaxError):
        return 0
    return max([int(i[2:]) for i in ids if re.fullmatch(r'ex\d+', i)] or [0])

def _write_example_texts(texts, mode, text_lang):
    """The examples of an imported dictionary become a text of the Texts page: Examples from pre-existent dictionary (one text for each language: a
    text has one language, so with several the language is added to the title). Adding goes on in the text that is there; replacing starts
    again, after a backup of the old text and of the glosses that were made on it (they belong to its sentences)."""
    written = []
    for code, items in texts.items():
        fn = xmlimport_lib.examples_filename(code)
        path = os.path.join(TRANSCRIPTIONS_FOLDER, fn)
        name = next((l['name'] for l in _LANGS if l['code'] == code), code)
        title = xmlimport_lib.EXAMPLES_TITLE + (f' ({name})' if len(texts) > 1 else '')
        new = xmlimport_lib.build_examples_text(code, items, title, text_lang)
        if mode == 'add' and os.path.exists(path):
            root = etree.parse(path, _XML_PARSER).getroot()
            for s in new.findall('S'):
                root.append(s)
        else:
            if os.path.exists(path):
                bdir = os.path.join(UPLOAD_FOLDER, 'backups'); os.makedirs(bdir, exist_ok=True)
                stamp = time.strftime('%Y%m%d-%H%M%S')
                shutil_copy = shutil.copyfile
                shutil_copy(path, os.path.join(bdir, f'{fn[:-4]}-{stamp}.xml'))
                gp = _gloss_path(fn)
                if os.path.exists(gp):
                    shutil_copy(gp, os.path.join(bdir, f'{fn[:-4]}-{stamp}-glosses.json')); os.remove(gp)
            root = new
        os.makedirs(TRANSCRIPTIONS_FOLDER, exist_ok=True)
        tmp = path + '.tmp'
        etree.ElementTree(root).write(tmp, pretty_print=True, encoding='UTF-8', xml_declaration=True)
        os.replace(tmp, path)
        written.append({'file': fn, 'title': title, 'language': code, 'count': len(items)})
    return written

def _import_header(filename):
    """The <InformationsGlobales> of a dictionary made by an import: that of the current dictionary if there is one, else a new one."""
    try:
        old = _read_dict().getroot().find('InformationsGlobales')
        if old is not None:
            return old
    except (OSError, etree.XMLSyntaxError):
        pass
    h = etree.Element('InformationsGlobales')
    etree.SubElement(h, 'Titre').text = os.path.splitext(filename)[0][:120] or 'Dictionary'
    langs = etree.SubElement(h, 'Langues')
    for l in _LANGS:
        etree.SubElement(langs, 'Langue', **{'rôle': 'source', 'code': l['code']}).text = l['name']
    etree.SubElement(langs, 'Langue', **{'rôle': 'cible', 'code': 'eng'}).text = 'English'
    return h

@app.route('/api/import/dictionary/commit', methods=['POST'])
def import_commit():
    root, name, body = _import_guard()
    if root is None:
        return body
    mode = body.get('mode')
    if mode not in ('replace', 'add'):
        return jsonify({'ok': False, 'errors': ['Choose whether to replace the dictionary or to add to it.']}), 400
    existing, current = set(), None
    if mode == 'add':
        try:
            current = _read_dict()
            existing = {e.get('identifiant') for e in current.getroot().iter('EntréeLexicale')}
        except (OSError, etree.XMLSyntaxError):
            current = None
    start = {c: _example_text_start(c) for c in LANG_CODES} if mode == 'add' else {}
    cfg, done, errors = _import_convert(root, body, existing_ids=existing, example_start=start)
    if errors:
        return jsonify({'ok': False, 'errors': errors}), 400
    els, rep = done
    texts = rep.pop('_texts', {})
    if not els:
        return jsonify({'ok': False, 'errors': ['No entry could be imported with this mapping: nothing was changed.']}), 400
    backup = None
    if os.path.exists(_dict_path()):
        backup = _backup_dictionary('-before-import')
    if mode == 'add' and current is not None:
        tree = current
        holder = tree.getroot().find('Dictionnaire')
        if holder is None:
            holder = etree.SubElement(tree.getroot(), 'Dictionnaire')
    else:
        header = _import_header(name)
        new_root = etree.Element('RessourceLexicale')
        new_root.append(copy.deepcopy(header))
        holder = etree.SubElement(new_root, 'Dictionnaire')
        tree = etree.ElementTree(new_root)
    for el in els:
        holder.append(el)
    dest = os.path.join(UPLOAD_FOLDER, 'dictionary.xml')          # an imported dictionary is an uploaded one: the shipped file is never overwritten
    tmp = dest + '.tmp'
    tree.write(tmp, pretty_print=True, encoding='UTF-8', xml_declaration=True)
    os.replace(tmp, dest)
    tl = ((cfg.get('examples') or {}).get('translation') or {}).get('filterValue') or 'en'
    text_files = _write_example_texts(texts, mode, {'eng': 'en', 'fra': 'fr', 'fre': 'fr'}.get(tl, tl)[:8]) if texts else []
    _auto_orthography(); _auto_ipa()
    token = body.get('token')
    for suffix in ('.xml', '.xml.name'):
        try: os.remove(os.path.join(_IMPORT_DIR, token + suffix))
        except OSError: pass
    _IMPORT_CACHE.pop(token, None)
    msg = f"{rep['imported']} entries imported" + (f" ({rep['senses']} senses)." if rep['senses'] else '.')
    if text_files:
        msg += ' ' + ' '.join(f"{f['count']} example{'s' if f['count'] != 1 else ''} went into the text “{f['title']}” (Texts page)." for f in text_files)
    if rep.get('relations', {}).get('imported'):
        msg += f" {rep['relations']['imported']} semantic relation{'s' if rep['relations']['imported'] != 1 else ''}."
    return jsonify({'ok': True, 'report': rep, 'backup': os.path.basename(backup) if backup else None, 'mode': mode, 'texts': text_files, 'message': msg})


@app.route('/api/upload/fieldnotes', methods=['POST'])
def upload_fieldnotes():
    return _handle_upload('fieldnotes.xml')

# (the language columns of the comparative displays are _FN_LANGS, from the project's languages)

# ── "Examples from papers" text: same shape as a fieldnotes text, so the viewer reuses it ──
@app.route('/api/papers/groups')
def papers_groups():
    n = len(_paper_examples())
    return jsonify({'groups': [{'index': 0, 'title': PAPERS_TITLE, 'count': n}] if n else []})

@app.route('/api/papers/tx/<int:index>')
def papers_tx(index):
    if index != 0:
        return jsonify({'error': 'Group not found'}), 404
    try:
        sentences = []
        for ex in _paper_examples():
            toks = _paper_tokens(ex)
            words = [{'form': ' '.join(t for t in toks[code] if t) or '\u2014',
                      'gloss': abbr, 'lang': code, 'lang_name': name}
                     for code, abbr, name in _FN_LANGS]
            sentences.append({
                'id': ex.get('id'), 'form': '', 'label': (ex.findtext('Label') or '').strip(),
                'transl': (ex.findtext('Translation[@lang="eng"]') or '').strip(),
                'transl_lang': 'eng', 'words': words, 'has_gloss': True,
                'is_comparative': True, 'audio': None})
        return jsonify({'title': PAPERS_TITLE, 'is_fieldnotes': True, 'is_papers': True,
                        'lang': 'comparative', 'sentences': sentences})
    except Exception as e:
        import traceback
        return jsonify({'error': str(e), 'traceback': traceback.format_exc()}), 500

_GLOSS_LOCK = _threading.Lock()

def _store_gloss(key, sent_id, gloss):
    """Keep the glosses of one sentence. The file is read, changed and written under a lock, and written through a temporary file of its
    own, so that saves arriving together (the author tabbing quickly from one box to the next) all take effect and none fails."""
    with _GLOSS_LOCK:
        p = _gloss_path(key)
        stored = _load_stored_glosses(key)                  # robust: handles corrupted files
        stored[sent_id] = gloss
        tmp = f'{p}.{os.getpid()}.{_threading.get_ident()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)

@app.route('/api/papers/tx/<int:index>/glosses', methods=['GET'])
def get_papers_glosses(index):
    # the alignment and glosses as published, overlaid with whatever the author has saved
    merged = {e.get('id'): _paper_defaults(e) for e in _paper_examples()}
    merged.update(_load_stored_glosses('papers_0'))
    return jsonify(merged)

@app.route('/api/papers/tx/<int:index>/glosses', methods=['POST'])
def save_papers_gloss(index):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data    = request.get_json(silent=True) or {}
    sent_id = data.get('sentence_id', '')
    if not sent_id:
        return jsonify({'error': 'No sentence_id'}), 400
    _store_gloss('papers_0', sent_id, data.get('gloss', ''))
    return jsonify({'ok': True})

@app.route('/api/fieldnotes/tx/<int:index>/glosses', methods=['GET'])
def get_fieldnotes_glosses(index):
    """Dedicated gloss GET for fieldnotes — avoids routing ambiguity."""
    return jsonify(_load_stored_glosses(f'fieldnotes_{index}'))

@app.route('/api/fieldnotes/tx/<int:index>/glosses', methods=['POST'])
def save_fieldnotes_gloss(index):
    """Dedicated gloss POST for fieldnotes — avoids routing ambiguity."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data    = request.get_json(silent=True) or {}
    sent_id = data.get('sentence_id', '')
    gloss   = data.get('gloss', '')
    if not sent_id:
        return jsonify({'error': 'No sentence_id'}), 400
    _store_gloss(f'fieldnotes_{index}', sent_id, gloss)
    return jsonify({'ok': True})

def _fieldnotes_path():
    primary = os.path.join(UPLOAD_FOLDER, 'fieldnotes.xml')
    return primary if os.path.exists(primary) else FIELDNOTES_FILE

def _cites_of_sentence(index, sid):
    """Files of the project that cite a fieldnotes sentence ({{cite: fieldnotes#index#sid}}), e.g. in the grammar or in the dictionary's examples."""
    pat = re.compile(re.escape(f'fieldnotes#{index}#{sid}') + r'(?![\w.:-])')
    found = []
    for folder in (GRAMMAR_FOLDER, PROJECT['files'].get('glossaryDir', ''), PROJECT['files'].get('pagesDir', '')):
        for root_, _d, names in os.walk(folder) if folder and os.path.isdir(folder) else []:
            for n in names:
                if n.endswith(('.md', '.html', '.xml', '.json')):
                    fp = os.path.join(root_, n)
                    try:
                        if pat.search(open(fp, encoding='utf-8').read()):
                            found.append(os.path.relpath(fp))
                    except (OSError, UnicodeDecodeError):
                        pass
    for fp in (os.path.join(UPLOAD_FOLDER, 'dictionary.xml'), DICT_FILE):
        if os.path.exists(fp):
            try:
                if pat.search(open(fp, encoding='utf-8').read()):
                    found.append(os.path.relpath(fp))
            except (OSError, UnicodeDecodeError):
                pass
            break
    return found

@app.route('/api/fieldnotes/tx/<int:index>/split', methods=['POST'])
def split_fieldnotes_sentence(index):
    """Split one parallel sentence into several, one per group of languages: {sentence_id, groups: [[code, …], …]}.
    d01.Road:10 becomes d01.Road:10a, d01.Road:10b …; each keeps the prompt, its own languages, and a share of the old alignment and glosses."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    sid, parts = data.get('sentence_id', ''), data.get('groups')
    if not sid:
        return jsonify({'error': 'No sentence_id'}), 400
    tree = get_fieldnotes_xml()
    if tree is None:
        return jsonify({'error': 'No fieldnotes XML found'}), 404
    root = tree.getroot()
    tgs = root.findall('.//tiGroup')
    if index < 0 or index >= len(tgs):
        return jsonify({'error': 'Group not found'}), 404
    codes = [c for c, _a, _n in _FN_LANGS]
    path = _fieldnotes_path()
    try:
        rfg = fnsplit.find_sentence(tgs[index], sid)
        if rfg is None:
            return jsonify({'error': 'Sentence not found.'}), 404
        played = fnsplit.present_codes(rfg, codes)
        before = _cites_of_sentence(index, sid)
        ids = fnsplit.split_sentence(root, tgs[index], sid, parts, codes)
        shutil.copy2(path, os.path.join(BACKUP_DIR_FN(), time.strftime('fieldnotes-before-split-%Y%m%d-%H%M%S.xml')))
    except fnsplit.SplitError as e:
        return jsonify({'error': str(e)}), 400
    tree.write(path, xml_declaration=True, encoding='UTF-8')
    with _GLOSS_LOCK:
        p = _gloss_path(f'fieldnotes_{index}')
        stored = _load_stored_glosses(f'fieldnotes_{index}')
        old = stored.pop(sid, None)
        if old is not None:
            for k, (part, nid) in enumerate(zip(parts, ids)):
                stored[nid] = fnsplit.split_gloss(old, part, played, k == 0)
        tmp = f'{p}.{os.getpid()}.{_threading.get_ident()}.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(stored, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    return jsonify({'ok': True, 'ids': ids, 'cited_in': before})

def BACKUP_DIR_FN():
    d = os.path.join(UPLOAD_FOLDER, 'backups', 'fieldnotes')
    os.makedirs(d, exist_ok=True)
    return d

@app.route('/api/fieldnotes/tx/<int:index>')
def fieldnotes_tx(index):
    """Return a fieldnotes tiGroup in transcription-viewer format."""
    try:
        xml = get_fieldnotes_xml()
        if xml is None:
            return jsonify({'error': 'No fieldnotes XML found'}), 404
        tgs = xml.findall('.//tiGroup')
        if index < 0 or index >= len(tgs):
            return jsonify({'error': 'Group not found'}), 404
        tg = tgs[index]
        ti = (tg.findtext('ti') or '').strip()
        sentences = []
        for rfg in tg.findall('rfGroup'):
            rf  = (rfg.findtext('rf') or '').strip()
            grp = rfg.find('bslGroup')
            if grp is None:
                grp = rfg.find('frGroup')
            if grp is None:
                continue
            prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip()
            words = []
            for code, abbr, name in _FN_LANGS:
                nodes = grp.findall(code)
                vals  = [n.text.strip() for n in nodes if n.text and n.text.strip()]
                if not vals and rfg.get('part') == '1':          # a part of a split sentence shows only its own languages
                    continue
                form  = ' / '.join(vals) if vals else '—'
                words.append({'form': form, 'gloss': abbr,
                              'lang': code, 'lang_name': name})
            if prompt or any(w['form'] != '—' for w in words):
                sentences.append({
                    'id':            rf,
                    'form':          '',
                    'transl':        prompt,
                    'transl_lang':   'bsl',
                    'words':         words,
                    'has_gloss':     True,
                    'is_comparative': True,
                    'audio':         None,
                })
        return jsonify({
            'title':        ti,
            'is_fieldnotes': True,
            'lang':         'comparative',
            'sentences':    sentences,
        })
    except Exception as e:
        import traceback
        return jsonify({'error': str(e), 'traceback': traceback.format_exc()}), 500


# ── Fieldnotes routes ─────────────────────────────────────────

@app.route('/api/fieldnotes/groups')
def fieldnotes_groups():
    xml = get_fieldnotes_xml()
    if xml is None:
        return jsonify({'groups': [], 'error': 'No fieldnotes XML found'})
    groups = []
    for i, tg in enumerate(xml.findall('.//tiGroup')):
        ti = (tg.findtext('ti') or '').strip()
        if ti:
            groups.append({'index': i, 'title': ti})
    return jsonify({'groups': groups})

@app.route('/api/fieldnotes/group/<int:index>')
def fieldnotes_group(index):
    xml = get_fieldnotes_xml()
    if xml is None:
        return jsonify({'error': 'No fieldnotes XML found'}), 404
    tgs = xml.findall('.//tiGroup')
    if index < 0 or index >= len(tgs):
        return jsonify({'error': 'Group not found'}), 404
    tg  = tgs[index]
    ti  = (tg.findtext('ti') or '').strip()
    items = []
    for rfg in tg.findall('rfGroup'):
        rf  = (rfg.findtext('rf') or '').strip()
        grp = rfg.find('bslGroup') or rfg.find('frGroup')
        if grp is None:
            continue
        prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip()
        forms  = {}
        for code in LANG_CODES:
            nodes = grp.findall(code)
            vals  = [n.text.strip() for n in nodes if n.text and n.text.strip()]
            forms[code] = ' / '.join(vals)
        if prompt or any(forms.values()):
            items.append({'rf': rf, 'prompt': prompt, 'forms': forms})
    return jsonify({'title': ti, 'index': index, 'items': items})

@app.route('/api/upload/status')
def upload_status():
    """Tell the client which XMLs are currently loaded."""
    return jsonify({
        'dictionary': os.path.exists(os.path.join(UPLOAD_FOLDER, 'dictionary.xml'))
                      or os.path.exists(DICT_FILE),
    })


# ── Grammar sections ──────────────────────────────────────────

@app.route('/api/grammar/<section_id>')
def get_grammar_html(section_id):
    path = _section_path(section_id)
    if not os.path.exists(path):
        return jsonify({'error': f'Section not found: {section_id}'}), 404
    with open(path, encoding='utf-8') as f:
        source = f.read()
    try:
        html = render_grammar(source, _caption_offsets(section_id))
    except Exception as e:
        html = f'<div class="shortcode-error">Render error: {e}</div>'
    return jsonify({'html': html, 'id': section_id})


# ── The Glossary: concepts the grammar and the dictionary refer to with {{glossary: id}} ──
# One Markdown file for each entry (the file name is its id, the first heading its term), written with the markup of the grammar: every shortcode works.
def _glossary_path(entry_id):
    safe = glossary_lib.clean_id(entry_id)
    return os.path.join(GLOSSARY_FOLDER, safe + '.md') if safe else None

def _glossary_render(source):
    """An entry as HTML: the renderer of the grammar. Its links to other entries stay on the page; its references to the grammar's tables go to the Grammar page."""
    try:
        return render_grammar(source, (0, 0), glossary_base='', ref_base='grammar.html')
    except Exception as e:
        return f'<div class="shortcode-error">Render error: {e}</div>'

@app.route('/api/glossary')
def glossary_list():
    return jsonify({'entries': glossary_lib.entry_index(GLOSSARY_FOLDER)[0]})

@app.route('/api/glossary/<entry_id>')
def glossary_get(entry_id):
    path = _glossary_path(entry_id)
    if not path or not os.path.exists(path):
        return jsonify({'error': f'Entry not found: {entry_id}'}), 404
    with open(path, encoding='utf-8') as f:
        source = f.read()
    eid = glossary_lib.clean_id(entry_id)
    return jsonify({'id': eid, 'term': glossary_lib.term_of(source, eid), 'html': _glossary_render(source)})

@app.route('/api/glossary/<entry_id>/source')
def glossary_source(entry_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    path = _glossary_path(entry_id)
    if not path or not os.path.exists(path):
        return jsonify({'error': f'Entry not found: {entry_id}'}), 404
    with open(path, encoding='utf-8') as f:
        return jsonify({'source': f.read(), 'id': glossary_lib.clean_id(entry_id)})

@app.route('/api/glossary/<entry_id>', methods=['POST'])
def glossary_save(entry_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    path = _glossary_path(entry_id)
    if not path or not os.path.exists(path):
        return jsonify({'error': f'Entry not found: {entry_id}'}), 404          # entries are made by the add button, never by a typed id
    source = (request.get_json(silent=True) or {}).get('source', '')
    if not isinstance(source, str) or len(source) > 200_000:
        return jsonify({'error': 'The entry is too long.'}), 400
    with open(path, 'w', encoding='utf-8') as f:
        f.write(source)
    eid = glossary_lib.clean_id(entry_id)
    return jsonify({'ok': True, 'id': eid, 'term': glossary_lib.term_of(source, eid), 'html': _glossary_render(source)})

@app.route('/api/glossary/<entry_id>', methods=['DELETE'])
def glossary_delete(entry_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    path = _glossary_path(entry_id)
    if path and os.path.exists(path):
        os.remove(path)
    return jsonify({'ok': True})

@app.route('/api/glossary', methods=['POST'])
def glossary_create():
    """A new entry, from its term: the id is made from the term (and made unique)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    term = str((request.get_json(silent=True) or {}).get('term', '')).strip()[:120]
    if not term:
        return jsonify({'error': 'Give the term.'}), 400
    base = glossary_lib.slug_id(term) or 'entry'
    eid, n = base, 2
    os.makedirs(GLOSSARY_FOLDER, exist_ok=True)
    while os.path.exists(_glossary_path(eid)):
        eid = f'{base}_{n}'[:glossary_lib.ID_MAX]; n += 1
    with open(_glossary_path(eid), 'w', encoding='utf-8') as f:
        f.write(f'## {term}\n\n[Write the definition here…]\n')
    return jsonify({'ok': True, 'id': eid, 'term': term})

# ── Backups: what the author edits lives only on the server ─────────────────────────────────────────
# The author downloads an archive of everything (the backup that survives the loss of the server), and once a day, when the site is used and something
# changed, the server keeps a snapshot of the same kind in uploads/backups/snapshots (the safety net against mistakes). Snapshots are never removed by
# themselves: the author can dispose of those that are a month old (see backup.py).
_BACKUP_LOCK = threading.Lock()
_SNAP = {'checked': -1e9, 'running': False}

def _backup_files():
    """Everything the author edits: the files of the project (as configured), the project settings, and the data under uploads (not the backups, not
    the files of an import in progress, not the state of the backups)."""
    f = PROJECT['files']
    paths = [f.get(k) for k in ('dictionary', 'fieldnotes', 'grammarDir', 'glossaryDir', 'recordingsDir', 'imagesDir', 'orthography', 'seedPhonetic', 'pagesDir', 'references', 'audioDir')]
    paths.append(PROJECT_PATH)
    try:
        for n in sorted(os.listdir(UPLOAD_FOLDER)):
            if n in ('backups', 'import', backup_lib.STATE_NAME):
                continue
            paths.append(os.path.join(UPLOAD_FOLDER, n))
    except OSError:
        pass
    return backup_lib.collect('.', paths)

def _backup_author():
    return None if session.get('author') else (jsonify({'error': 'Unauthorized'}), 401)

def _snapshot_if_due():
    try:
        with _BACKUP_LOCK:
            files = _backup_files()
            sig, state, now = backup_lib.signature(files), backup_lib.load_state(UPLOAD_FOLDER), datetime.datetime.now()
            if files and backup_lib.due(state, sig, now):
                backup_lib.take_snapshot(UPLOAD_FOLDER, files, {'project': PROJECT['name']}, now)
                state['lastSnapshotAt'], state['lastSnapshotSig'] = now.isoformat(timespec='seconds'), sig
                backup_lib.save_state(UPLOAD_FOLDER, state)
    except Exception as e:                                           # a snapshot that fails must never hurt the site
        print('The daily snapshot failed:', e)
    finally:
        _SNAP['running'] = False

@app.before_request
def _daily_snapshot_hook():
    """When the site is used, look (at most every ten minutes) whether the daily snapshot is due; it is made in the background."""
    if SETUP_MODE or os.environ.get('DBT_SNAPSHOT_DISABLE') == '1' or not request.path.startswith('/api/') or _SNAP['running']:
        return None
    try:
        gap = float(os.environ.get('DBT_SNAPSHOT_CHECK_SECONDS', '600'))
    except ValueError:
        gap = 600.0
    if time.monotonic() - _SNAP['checked'] < gap:
        return None
    _SNAP['checked'], _SNAP['running'] = time.monotonic(), True
    threading.Thread(target=_snapshot_if_due, daemon=True).start()
    return None

@app.route('/api/backup/status')
def backup_status():
    denied = _backup_author()
    if denied: return denied
    files, now = _backup_files(), datetime.datetime.now()
    snaps = backup_lib.list_snapshots(UPLOAD_FOLDER, now)
    old = [s for s in snaps if s['eligible']]
    out = backup_lib.status(backup_lib.load_state(UPLOAD_FOLDER), backup_lib.signature(files), now)
    out.update({'files': len(files), 'snapshots': {'count': len(snaps), 'bytes': sum(s['bytes'] for s in snaps), 'last': snaps[0]['date'] if snaps else None,
                                                   'eligible': {'count': len(old), 'bytes': sum(s['bytes'] for s in old)}}})
    return jsonify(out)

@app.route('/api/backup/download')
def backup_download():
    denied = _backup_author()
    if denied: return denied
    now = datetime.datetime.now()
    with _BACKUP_LOCK:
        files = _backup_files()
        sig = backup_lib.signature(files)
        f = tempfile.TemporaryFile()
        backup_lib.write_archive(f, files, {'project': PROJECT['name'], 'kind': 'download', 'when': now.isoformat(timespec='seconds')})
        f.seek(0)
        state = backup_lib.load_state(UPLOAD_FOLDER)
        state['lastDownloadAt'], state['lastDownloadSig'] = now.isoformat(timespec='seconds'), sig          # the reminder counts from here
        backup_lib.save_state(UPLOAD_FOLDER, state)
    name = 'dbt-backup-%s-%s.zip' % (re.sub(r'[^A-Za-z0-9_-]+', '-', str(PROJECT.get('id') or PROJECT['name'])).strip('-')[:40] or 'project', now.strftime('%Y%m%d-%H%M%S'))
    return send_file(f, mimetype='application/zip', as_attachment=True, download_name=name)

@app.route('/api/backup/snapshots')
def backup_snapshots():
    denied = _backup_author()
    if denied: return denied
    return jsonify({'snapshots': backup_lib.list_snapshots(UPLOAD_FOLDER, datetime.datetime.now()), 'disposeAfterDays': backup_lib.DISPOSE_AFTER_DAYS})

@app.route('/api/backup/snapshots/<name>')
def backup_snapshot_download(name):
    denied = _backup_author()
    if denied: return denied
    if not backup_lib.SNAPSHOT_RE.fullmatch(name) or not os.path.isfile(os.path.join(backup_lib.snapshot_dir(UPLOAD_FOLDER), name)):
        return jsonify({'error': 'No such snapshot.'}), 404
    return send_from_directory(backup_lib.snapshot_dir(UPLOAD_FOLDER), name, as_attachment=True)

@app.route('/api/backup/snapshots/dispose', methods=['POST'])
def backup_dispose():
    """Dispose of snapshots: those named, or, with {"eligible": true}, all that are a month old. The age is judged here (backup.dispose)."""
    denied = _backup_author()
    if denied: return denied
    body, now = request.get_json(silent=True) or {}, datetime.datetime.now()
    names = body.get('names') if isinstance(body.get('names'), list) else []
    if body.get('eligible') is True:
        names = [s['name'] for s in backup_lib.list_snapshots(UPLOAD_FOLDER, now) if s['eligible']]
    with _BACKUP_LOCK:
        removed, refused = backup_lib.dispose(UPLOAD_FOLDER, names[:500], now)
    return jsonify({'ok': True, 'removed': removed, 'refused': refused, 'freed': sum(r['bytes'] for r in removed)})

@app.route('/api/captions')
def captions_list():
    """The tables and figures of the grammar with their numbers and labels: what {{ref: label}} can refer to (the dictionary and the editor use it)."""
    items, _by, dup = _caption_index()
    lab = PROJECT['captions']
    return jsonify({'items': [dict(i, url='grammar.html#' + i['anchor'] if i['anchor'] else '', name=f"{lab[i['kind']]} {i['number']}") for i in items],
                    'duplicates': dup, 'captions': lab})

# ── Phonological charts: what the editor starts from, and a preview made by the code that makes the page ──
@app.route('/api/phonotable/defaults')
def phonotable_defaults():
    return jsonify({'axes': phono.DEFAULT_AXES, 'captions': PROJECT['captions'],
                    'languages': [{'code': l['code'], 'name': l['name'], 'abbr': l['abbr'], 'color': l['color']} for l in PROJECT['languages']]})

@app.route('/api/phonotable/preview', methods=['POST'])
def phonotable_preview():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    spec, err = phono.clean((request.get_json(silent=True) or {}).get('spec'), {l['code'] for l in PROJECT['languages']})
    if spec is None:
        return jsonify({'ok': False, 'error': err}), 400
    data = request.get_json(silent=True) or {}
    try:
        position = max(0, int(data.get('position') or 0))
    except (TypeError, ValueError):
        position = 0
    section = str(data.get('section') or '')
    number = (0 if section.startswith('glossary-') else _caption_offsets(section)[0]) + position + 1       # the number it will have in the grammar (a glossary entry numbers its own)
    section = '' if section.startswith('glossary-') else section
    taken = None
    if spec['label']:                                           # a label belongs to one item: say if another one has it already
        _items, by_label, _dup = _caption_index()
        it = by_label.get(spec['label'].lower())
        mine = it and bool(data.get('editing')) and it['kind'] == 'table' and it['section'] == section and it['kindIndex'] == position
        if it and not mine:
            taken = {'name': f"{PROJECT['captions'][it['kind']]} {it['number']}", 'section': it['section']}
    return jsonify({'ok': True, 'html': phono.render_html(spec, PROJECT['languages'], number, PROJECT['captions'], anchors=False, resolver=_entry_resolver() if spec['kind'] == 'lexical' else None,
                                                                       examples=_corr_examples_fn()(spec['proto']) if spec['kind'] == 'correspondences' else None), 'spec': spec, 'number': number, 'labelTaken': taken,
                    'problems': phono.segment_problems((data.get('spec') or {}).get('segments'), spec)})

@app.route('/api/grammar/<section_id>/source')
def get_grammar_source(section_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    path = _section_path(section_id)
    if not os.path.exists(path):
        return jsonify({'error': f'Section not found: {section_id}'}), 404
    with open(path, encoding='utf-8') as f:
        return jsonify({'source': f.read(), 'id': section_id})


@app.route('/api/grammar/<section_id>', methods=['POST'])
def save_grammar(section_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    source = data.get('source', '')
    path = _section_path(section_id)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(source)
    _propose_from_tables(source)                           # the words of a comparative table that the dictionary lacks are proposed to the author
    try:
        html = render_grammar(source, _caption_offsets(section_id))
    except Exception as e:
        html = f'<div class="shortcode-error">Render error: {e}</div>'
    tables, figures = _count_captions(source)
    return jsonify({'ok': True, 'html': html, 'tables': tables, 'figures': figures})


@app.route('/api/grammar/<section_id>', methods=['DELETE'])
def delete_grammar(section_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    path = _section_path(section_id)
    if os.path.exists(path):
        os.remove(path)
    return jsonify({'ok': True})


@app.route('/api/grammar', methods=['POST'])
def create_grammar_section():
    """Create a new grammar section with an auto-generated ID."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data    = request.get_json(silent=True) or {}
    title   = data.get('title', '').strip() or 'New section'
    # Auto-generate next available sN id
    n = len([f for f in os.listdir(GRAMMAR_FOLDER) if f.endswith('.md')]) + 1
    section_id = f's{n}'
    while os.path.exists(_section_path(section_id)):
        n += 1
        section_id = f's{n}'
    initial = f'## {title}\n\n[Start writing here…]\n'
    with open(_section_path(section_id), 'w', encoding='utf-8') as f:
        f.write(initial)
    return jsonify({'ok': True, 'id': section_id, 'title': title})


_ALLOWED_IMG_EXT = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg'}

@app.route('/api/upload/image', methods=['POST'])
def upload_image():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'No file provided'}), 400
    ext = os.path.splitext(f.filename or '')[1].lower()
    if ext not in _ALLOWED_IMG_EXT:
        return jsonify({'error': f'Allowed types: {", ".join(_ALLOWED_IMG_EXT)}'}), 400
    safe = re.sub(r'[^a-zA-Z0-9._-]', '_', f.filename)
    f.save(os.path.join(IMAGES_FOLDER, safe))
    return jsonify({'ok': True, 'url': f'images/{safe}', 'filename': safe})


@app.route('/images/<path:filename>')
def serve_image(filename):
    return send_from_directory(IMAGES_FOLDER, filename)


_AUDIO_TYPES = {'.mp3', '.ogg', '.oga', '.opus', '.wav', '.m4a', '.aac', '.flac', '.webm'}

@app.route('/audio/<path:name>')
def serve_audio(name):
    """A recording of a sound of a phonological chart: only audio files, from the audio folder of the project (no hidden part, no ..)."""
    parts = name.split('/')
    if any(not x or x.startswith('.') or x == '..' for x in parts) or os.path.splitext(parts[-1])[1].lower() not in _AUDIO_TYPES:
        abort(404)
    return send_from_directory(os.path.abspath(AUDIO_FOLDER), name)


# ── Dictionary entries (compact JSON for client-side gloss lookup) ────────────
_ABBREV_LINKS_PATH      = os.path.join(TRANSCRIPTIONS_FOLDER, 'abbrev_links.json')
_CONFIRMED_GLOSSES_PATH = os.path.join(TRANSCRIPTIONS_FOLDER, 'confirmed_glosses.json')

def _load_confirmed_glosses():
    if os.path.exists(_CONFIRMED_GLOSSES_PATH):
        with open(_CONFIRMED_GLOSSES_PATH, encoding='utf-8') as f:
            content = f.read().strip()
        if content:
            try:
                return _lower_proposed(json.loads(content))
            except json.JSONDecodeError:
                try:
                    obj, _ = json.JSONDecoder().raw_decode(content)
                    return _lower_proposed(obj) if isinstance(obj, dict) else {}
                except Exception:
                    pass
    return {}

_PROPOSED_ENTRIES_PATH = os.path.join(TRANSCRIPTIONS_FOLDER, 'proposed_entries.json')

def _lower_proposed(data):
    for v in (data or {}).values():
        if isinstance(v, dict) and isinstance(v.get('forms'), dict):
            v['forms'] = {c: (_lc_first(f) if isinstance(f, str) and f != '\u2014' else f) for c, f in v['forms'].items()}
    return data

def _load_proposed_entries():
    if os.path.exists(_PROPOSED_ENTRIES_PATH):
        with open(_PROPOSED_ENTRIES_PATH, encoding='utf-8') as f:
            content = f.read().strip()
        if content:
            try:
                return _lower_proposed(json.loads(content))
            except json.JSONDecodeError:
                try:
                    obj, _ = json.JSONDecoder().raw_decode(content)
                    return _lower_proposed(obj) if isinstance(obj, dict) else {}
                except Exception:
                    pass
    return {}

def _save_proposed_entries(data):
    tmp = _PROPOSED_ENTRIES_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _PROPOSED_ENTRIES_PATH)

def _existing_dict_forms():
    """Return a set of lowercase forms already in the dictionary."""
    d = get_dict_xml()
    if d is None:
        return set()
    forms = set()
    for el in d.findall('.//EntréeLexicale'):
        for node in el.findall('Lemme/ReprésentationDeForme'):
            if node.text:
                forms.add(node.text.strip().lower())
    return forms

@app.route('/api/dictionary/proposed')
def get_proposed_entries():
    """The words that confirmed texts propose to the dictionary: for the author only (a visitor sees the dictionary, not its worklist)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    return jsonify(_load_proposed_entries())

@app.route('/api/dictionary/proposed', methods=['POST'])
def save_proposed_entries():
    """Receive {colKey: {gloss, examples}} from confirmed sentences.
    Skip any entry whose forms are already in the dictionary."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data       = request.get_json(silent=True) or {}
    stored     = _load_proposed_entries()
    existing   = _existing_dict_forms()
    fn_codes   = [c for c, _, _ in _FN_LANGS]

    for col_key, entry_data in data.items():
        gloss    = entry_data.get('gloss', '').strip()
        examples = entry_data.get('examples', [])
        if not gloss:
            continue
        # Headwords begin with a lower-case letter; older callers only send the positional key
        sent = entry_data.get('forms')
        if isinstance(sent, dict):
            forms = {c: _lc_first(str(v)) for c, v in sent.items() if c in fn_codes and str(v).strip()}
        else:
            parts = col_key.split('|')
            forms = {fn_codes[i]: parts[i] for i in range(min(len(fn_codes), len(parts)))}
        # Skip if any form already in dictionary
        if any(f.strip().lower() in existing for f in forms.values() if f and f != '—'):
            continue
        if col_key not in stored:
            stored[col_key] = {'gloss': gloss, 'forms': forms, 'examples': []}
        # Merge examples (deduplicate by sentence_id)
        known = {e['sentence_id'] for e in stored[col_key]['examples']}
        for ex in examples:
            if ex.get('sentence_id') not in known:
                stored[col_key]['examples'].append(ex)
                known.add(ex.get('sentence_id'))

    _save_proposed_entries(stored)
    return jsonify({'ok': True})

@app.route('/api/dictionary/proposed/add', methods=['POST'])
def add_proposed_to_dictionary():
    """Add a proposed entry to the dictionary XML and remove it from proposed."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data    = request.get_json(silent=True) or {}
    col_key = data.get('col_key', '')
    stored  = _load_proposed_entries()
    if col_key not in stored:
        return jsonify({'error': 'Entry not found'}), 404
    entry = stored[col_key]
    gloss = entry.get('gloss', '')
    forms = entry.get('forms', {})

    # Find the active dictionary file
    dict_path = os.path.join(UPLOAD_FOLDER, 'dictionary.xml')
    if not os.path.exists(dict_path):
        dict_path = DICT_FILE
    if not os.path.exists(dict_path):
        return jsonify({'error': 'Dictionary XML not found'}), 404

    tree = etree.parse(dict_path, _XML_PARSER)
    root = tree.getroot()

    # Generate a unique identifiant
    base_id   = re.sub(r'[^a-zA-Z0-9]', '_', gloss.lower())[:20]
    entry_id  = f'proposed_{base_id}'
    taken     = {el.get('identifiant', '') for el in root.findall('.//EntréeLexicale')}
    counter   = 1
    while entry_id in taken:
        entry_id = f'proposed_{base_id}_{counter}'; counter += 1

    dictionnaire = root.find('Dictionnaire')
    if dictionnaire is None:
        return jsonify({'error': 'No <Dictionnaire> element in XML'}), 500

    # Build new entry element (one sense: the confirmed gloss)
    el, _ = _build_entry_el(
        {'forms': {c: f for c, f in forms.items() if f and f != '\u2014'},
         'senses': [{'ref': None, 'definition': gloss, 'shortGloss': gloss}],
         **({'pos': entry['pos']} if entry.get('pos') else {})},
        force_id=entry_id)
    dictionnaire.append(el)

    # Write back atomically
    tmp = dict_path + '.tmp'
    tree.write(tmp, pretty_print=True, encoding='UTF-8', xml_declaration=True)
    os.replace(tmp, dict_path)

    # Remove from proposed
    del stored[col_key]
    _save_proposed_entries(stored)
    return jsonify({'ok': True, 'id': entry_id})

@app.route('/api/dictionary/proposed/dismiss', methods=['POST'])
def dismiss_proposed_entry():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    col_key = (request.get_json(silent=True) or {}).get('col_key', '')
    stored  = _load_proposed_entries()
    stored.pop(col_key, None)
    _save_proposed_entries(stored)
    if col_key.startswith(_TABLE_KEY):                     # a word of a table that was turned down is not proposed again
        gone = _load_dismissed_tables(); gone.add(col_key); _save_dismissed_tables(gone)
    return jsonify({'ok': True})


# ── Comparative tables of words: where each word is in the dictionary, and the words that are not there yet ────────────
_TABLE_KEY = 'tbl_'
_DISMISSED_TABLES_PATH = os.path.join(TRANSCRIPTIONS_FOLDER, 'proposed_dismissed.json')

def _load_dismissed_tables():
    try:
        with open(_DISMISSED_TABLES_PATH, encoding='utf-8') as f:
            v = json.load(f)
        return {x for x in v if isinstance(x, str)} if isinstance(v, list) else set()
    except (OSError, ValueError):
        return set()

def _save_dismissed_tables(keys):
    tmp = _DISMISSED_TABLES_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(sorted(keys), f, ensure_ascii=False, indent=1)
    os.replace(tmp, _DISMISSED_TABLES_PATH)

def _dictionary_index():
    """({(language, cleaned form): [(id, element)]}, {id: gloss}) of the dictionary as it is now."""
    d, index, glosses = get_dict_xml(), {}, {}
    if d is not None:
        for el in d.findall('.//EntréeLexicale'):
            eid = el.get('identifiant', '')
            glosses[eid] = (el.findtext('Sens/Glose[@langue="eng"]', '') or '').strip()
            for code, form in _entry_forms_clean(el).items():
                index.setdefault((code, form), []).append((eid, el))
    return index, glosses

def _with_pos(found, pos):
    """The entries of `found` whose part of speech is `pos` (pro. is pro, pron, pronoun…: it is the beginning that counts); all of them if no pos is asked."""
    pos = (pos or '').strip().lower().rstrip('.')
    if not pos:
        return found
    return [x for x in found if (x[1].findtext('ClasseGrammaticale') or '').strip().lower().rstrip('.').startswith(pos)]

def _etymons_for(el, code, order=()):
    """[(proto-language, proto-form)] of the entry that apply to the language `code` (an etymon without a list of languages applies to all of them),
    in the order of descent of the Settings (oldest proto-language first)."""
    out = []
    for et in el.findall('Étymologie/Étymon'):
        langs = _langs_attr(et)
        form, proto = (et.findtext('Forme') or '').strip(), (et.findtext('Langue') or '').strip()
        if form and proto and (langs is None or code in langs) and (proto, form) not in out:
            out.append((proto, form))
    return sorted(out, key=lambda x: order.index(x[0]) if x[0] in order else len(order))

def _entry_resolver():
    """resolver(language, word, id) -> (entry id, gloss, etymologies) or None, for the links of a comparative table: the entry that has the word as its form in
    that language (when only one has it; of several, the one that is grammatical material if only one is), or the entry named by `word@ID`.
    The etymologies are [(proto-language, form)] that apply to that language."""
    index, glosses = _dictionary_index()
    d = get_dict_xml()
    els = {el.get('identifiant', ''): el for el in d.findall('.//EntréeLexicale')} if d is not None else {}
    order = _proto_order()
    def resolve(code, word, ident='', pos=''):
        if ident:
            return (ident, glosses[ident], _etymons_for(els[ident], code, order)) if ident in glosses else None
        found = _with_pos(index.get((code, _clean_form(word)), []), pos)
        if len(found) > 1:
            gram = [x for x in found if _entry_is_grammatical(x[1])]
            found = gram if len(gram) == 1 else found
        return (found[0][0], glosses.get(found[0][0], ''), _etymons_for(found[0][1], code, order)) if len(found) == 1 else None
    return resolve

def _corr_examples_fn():
    """examples_for(proto) -> [{'id', 'form', 'gloss', 'forms'}]: the entries of the dictionary that have an etymon in the proto-language `proto`, with that
    proto-form, their gloss and their form in each language the etymon applies to (what the table of sound correspondences shows as examples of a rule)."""
    d = get_dict_xml()
    _index, glosses = _dictionary_index()
    cache = {}
    def examples_for(proto):
        key = (proto or '').strip().lower()
        if key in cache:
            return cache[key]
        out = []
        for el in (d.findall('.//EntréeLexicale') if d is not None else []):
            ident = el.get('identifiant', '')
            if el.find('VarianteDe') is not None:                 # the entry made for a variant only says "see ..."
                continue
            forms = {n.get('langue', ''): _lc_first(n.text) for n in el.findall('Lemme/ReprésentationDeForme') if n.get('langue', '') in LANG_CODES and (n.text or '').strip() not in ('', '\u2014')}
            for et in el.findall('Étymologie/Étymon'):
                if (_text_of(et.find('Langue')) or '').strip().lower() != key or not _text_of(et.find('Forme')):
                    continue
                only = (et.get('langues') or '').split()
                ipa = {n.get('langue', ''): _ipa_norm(_text_of(n)) for n in el.findall('Lemme/FormePhonétique') if _text_of(n)}
                for c, f in forms.items():                        # a form with no phonetic form: the one the orthography table gives
                    ipa.setdefault(c, _orth_to_ipa(f))
                out.append({'id': ident, 'form': _text_of(et.find('Forme')), 'gloss': glosses.get(ident, ''),
                            'forms': {c: f for c, f in forms.items() if not only or c in only},
                            'ipa': {c: f for c, f in ipa.items() if not only or c in only}, 'only': only})
        cache[key] = out
        return out
    return examples_for

def _slug_key(s, n=24):
    return re.sub(r'[^a-z0-9]+', '_', unicodedata.normalize('NFKD', s.lower()).encode('ascii', 'ignore').decode()).strip('_')[:n] or 'x'

def _propose_from_tables(source):
    """The words of the comparative tables of a section that the dictionary does not have are proposed to the author, as the words of confirmed texts are
    (dictionary page, “Proposed entries”): one proposal for each cell of a table (a row and a column: 1 exclusive, dual), with the missing words of the languages
    that have them, and the cell as its gloss. A word is in the dictionary when an entry has it as its form in that language (or `word@ID` names an entry that exists).
    What the author dismissed is not proposed again; a proposal whose words have been added to the dictionary since goes away. Never raises."""
    try:
        _md, blocks = phono.extract(source)
        specs = phono.lexical_specs(blocks, PROJECT['languages'])
        stored, gone = _load_proposed_entries(), _load_dismissed_tables()
        index, glosses = _dictionary_index()
        known = lambda code, text, ident, pos='': (ident in glosses) if ident else bool(_with_pos(index.get((code, _clean_form(text)), []), pos))
        changed = False
        for spec in specs:
            name = spec['label'] or spec['caption'] or 'table'
            cells = {}
            for r, c, code, text, ident in phono.entries_of(spec):
                if not known(code, text, ident, spec.get('pos', '')):
                    cells.setdefault((r, c), {}).setdefault(code, text)
            for (r, c), forms in cells.items():
                key = f'{_TABLE_KEY}{_slug_key(name)}_{_slug_key(r)}_{_slug_key(c)}'
                if key in gone:
                    continue
                if key in stored:                              # still waiting: it follows the table (a word that was corrected there)
                    if (stored[key].get('forms'), stored[key].get('pos', '')) != (forms, spec.get('pos', '')):
                        stored[key]['forms'], stored[key]['pos'] = forms, spec.get('pos', '')
                        changed = True
                    continue
                stored[key] = {'gloss': f'{r} {c}'.strip(), 'forms': forms, 'pos': spec.get('pos', ''),
                               'examples': [{'sentence_id': key, 'translation': f'Comparative table: {name}', 'title': 'Grammar'}]}
                changed = True
        for key in [k for k in stored if k.startswith(_TABLE_KEY)]:          # the words of a proposal that are in the dictionary by now: nothing left to propose
            if all(known(code, text, '', stored[key].get('pos', '')) for code, text in (stored[key].get('forms') or {}).items()):
                del stored[key]; changed = True
        if changed:
            _save_proposed_entries(stored)
    except Exception as e:
        print(f'[tables] could not propose the words of the tables: {e}')

def _propose_from_all_tables():
    try:
        for name in sorted(os.listdir(GRAMMAR_FOLDER)):
            if name.endswith('.md'):
                with open(os.path.join(GRAMMAR_FOLDER, name), encoding='utf-8') as f:
                    _propose_from_tables(f.read())
    except OSError:
        pass

@app.route('/api/confirmed_glosses')
def get_confirmed_glosses():
    return jsonify(_load_confirmed_glosses())

@app.route('/api/confirmed_glosses', methods=['POST'])
def save_confirmed_glosses():
    """Receive {colKey: [gloss, ...]} pairs from confirmed sentences."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data   = request.get_json(silent=True) or {}
    stored = _load_confirmed_glosses()
    for col_key, glist in data.items():
        if col_key not in stored:
            stored[col_key] = []
        for g in glist:
            if g and g not in stored[col_key]:
                stored[col_key].append(g)
    tmp = _CONFIRMED_GLOSSES_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(stored, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _CONFIRMED_GLOSSES_PATH)
    return jsonify({'ok': True})

@app.route('/api/abbrev_links')
def get_abbrev_links():
    if os.path.exists(_ABBREV_LINKS_PATH):
        with open(_ABBREV_LINKS_PATH, encoding='utf-8') as f:
            return jsonify(json.load(f))
    return jsonify({})

@app.route('/api/abbrev_links', methods=['POST'])
def save_abbrev_link():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data  = request.get_json(silent=True) or {}
    abbr  = data.get('abbr', '').strip()
    link  = data.get('link', '').strip()
    if not abbr:
        return jsonify({'error': 'No abbreviation provided'}), 400
    links = {}
    if os.path.exists(_ABBREV_LINKS_PATH):
        with open(_ABBREV_LINKS_PATH, encoding='utf-8') as f:
            links = json.load(f)
    if link:
        links[abbr] = link
    else:
        links.pop(abbr, None)   # empty link = remove
    with open(_ABBREV_LINKS_PATH, 'w', encoding='utf-8') as f:
        json.dump(links, f, ensure_ascii=False, indent=2)
    return jsonify({'ok': True})

def _dict_path():
    """Return path of the currently active dictionary XML."""
    p = os.path.join(UPLOAD_FOLDER, 'dictionary.xml')
    return p if os.path.exists(p) else DICT_FILE

def _read_dict():
    return etree.parse(_dict_path(), _XML_PARSER)

def _write_dict(tree):
    p   = _dict_path()
    tmp = p + '.tmp'
    tree.write(tmp, pretty_print=True, encoding='UTF-8', xml_declaration=True)
    os.replace(tmp, p)

# ── Entry editing: multiple senses, homonym numbers, edits made in place ─────────────────
#
# Model (LEXICA-style entries):
#   <EntréeLexicale>  one per homonym; homonyms share a lemma form and carry <NuméroDHomonyme>
#     <Lemme> … <NuméroDHomonyme> <ClasseGrammaticale> <DomaineSémantique> <Étymologie> …
#     <Sens identifiant="…ⓢN">  one per sense, numbered by <NuméroDeSens>
#       <Glose langue="eng">definition</Glose>  <gloss>short gloss</gloss>  <Notes>…</Notes>
#
# An existing entry is edited IN PLACE, so whatever else it contains (examples, semantic
# relations, images … in a LEXICA-style entry) is left alone; a field is only rewritten when
# the author actually changed it.

_ENTRY_ORDER = ['Lemme', 'NuméroDHomonyme', 'ClasseGrammaticale', 'DomaineSémantique',
                'Étymologie', 'Sens']
def _text_of(el):
    return ''.join(el.itertext()).strip() if el is not None else ''

def _set_text(el, text):
    """Set an element's text, but leave it (and any markup inside) alone if it already reads so."""
    text = (text or '').strip()
    if _text_of(el) == text:
        return
    for ch in list(el):
        el.remove(ch)
    el.text = text

def _entry_child(el, tag, create=False):
    """The entry's child <tag>; create it (in the conventional place) if asked and missing."""
    c = el.find(tag)
    if c is None and create:
        c = etree.Element(tag)
        pos, idx = _ENTRY_ORDER.index(tag), 0
        for i, ch in enumerate(el):
            if ch.tag in _ENTRY_ORDER and _ENTRY_ORDER.index(ch.tag) < pos:
                idx = i + 1
        el.insert(idx, c)
    return c

# ── Languages: what a sense or an etymology applies to ──────────────────────────────────
# <Sens langues="aa cc"> and <Étymon langues="aa cc"> name the languages (codes, space separated) whose form of the
# entry the sense, or the etymology, belongs to. No attribute = all the languages, so older dictionaries are unchanged.
def _langs_attr(el):
    """The language codes an element is restricted to, or None for 'all of them'."""
    codes = [c for c in (el.get('langues') or '').split() if c in LANG_CODES]
    return codes or None

def _set_langs_attr(el, codes, keep_all=False):
    """Write the languages an element applies to. For a sense, all of them (or none given) means no restriction: no
    attribute. For an etymon, ticking every language is a statement (cognates in all the languages): keep_all writes it."""
    chosen = [c for c in LANG_CODES if c in {str(x) for x in (codes or [])}]
    if not chosen or (len(chosen) == len(LANG_CODES) and not keep_all):
        el.attrib.pop('langues', None)
    else:
        el.set('langues', ' '.join(chosen))

# ── Examples chosen for a sense ──────────────────────────────────────────────────────────
# <Sens><Exemples>{{cite: fieldnotes#0#d01.Road:02}} …</Exemples></Sens>: the examples the author wants shown for that sense, written
# with the same {{cite: …}} markup as the grammar (fieldnotes#group#sentence, papers#id, or recording.xml#sentence).
_CITE_RE = re.compile(r'\{\{\s*cite\s*:\s*([^}]*?)\s*\}\}')
_CITE_KEY_RE = re.compile(r'(?:fieldnotes#\d+#\S+|papers#\S+|[^#\s]+\.xml#\S+)')

def _example_keys(text):
    """The valid citation keys of a text, in order and without repeats."""
    keys = []
    for m in _CITE_RE.finditer(str(text or '')):
        k = m.group(1).strip()
        if _CITE_KEY_RE.fullmatch(k) and k not in keys:
            keys.append(k)
    return keys

def _examples_text(text):
    return '\n'.join('{{cite: %s}}' % k for k in _example_keys(text))

def _sense_current(s):
    """The values the editor shows for an existing <Sens> (kept in step with the page's parser)."""
    gl = s.find('Glose[@langue="eng"]')
    df = s.find('Définition/ReprésentationDeTexte[@langue="eng"]')
    definition = _text_of(df) or _text_of(gl)
    short = _text_of(s.find('gloss'))          # the real short gloss only (blank if none)
    notes = _text_of(s.find('Notes/ReprésentationDeTexte[@langue="eng"]'))
    return {'definition': definition, 'short': short, 'notes': notes, 'examples': _examples_text(_text_of(s.find('Exemples')))}

def _fill_sense(node, sd, existing):
    definition = (sd.get('definition') or '').strip()
    short      = (sd.get('shortGloss') or '').strip()
    notes      = (sd.get('notes') or '').strip()
    cur = _sense_current(node) if existing else {'definition': '', 'short': '', 'notes': '', 'examples': ''}
    if node.find('NuméroDeSens') is None:
        node.insert(0, etree.Element('NuméroDeSens'))
    nsens = node.find('NuméroDeSens')

    def place_after_number(new_el):
        node.insert(list(node).index(nsens) + 1, new_el)

    # definition: written wherever the page reads it from (Définition and/or Glose)
    if definition != cur['definition']:
        df = node.find('Définition/ReprésentationDeTexte[@langue="eng"]')
        gl = node.find('Glose[@langue="eng"]')
        if df is not None: _set_text(df, definition)
        if gl is not None: _set_text(gl, definition)
        if df is None and gl is None and definition:
            gl = etree.Element('Glose', langue='eng'); gl.text = definition
            place_after_number(gl)
    # short (interlinear) gloss
    want_short = short if existing else (short or definition)
    if existing and want_short == cur['short']:
        pass
    else:
        g = node.find('gloss')
        if want_short:
            if g is None:
                g = etree.Element('gloss')
                gl = node.find('Glose[@langue="eng"]')
                anchor = gl if gl is not None else nsens
                node.insert(list(node).index(anchor) + 1, g)
            _set_text(g, want_short)
        elif g is not None:
            node.remove(g)
    # notes
    if notes != cur['notes']:
        n_el = node.find('Notes')
        if notes:
            if n_el is None:
                n_el = etree.SubElement(node, 'Notes')
            rt = n_el.find('ReprésentationDeTexte[@langue="eng"]')
            if rt is None:
                rt = etree.SubElement(n_el, 'ReprésentationDeTexte', langue='eng')
            _set_text(rt, notes)
        elif n_el is not None:
            node.remove(n_el)
    # the examples chosen for the sense (an unchanged choice rewrites nothing; none removes the element)
    if isinstance(sd.get('examples'), str):
        want = _examples_text(sd['examples'])
        if want != cur['examples']:
            ex_el = node.find('Exemples')
            if want:
                if ex_el is None:
                    ex_el = etree.SubElement(node, 'Exemples')
                _set_text(ex_el, want)
            elif ex_el is not None:
                node.remove(ex_el)
    # the languages the sense applies to (sent whole by the editor; an unchanged choice rewrites nothing)
    if isinstance(sd.get('langs'), list):
        _set_langs_attr(node, sd['langs'])
    # synonyms and antonyms (validated by the route: only existing target senses, no repeats)
    if isinstance(sd.get('relations'), list):
        _set_relations(node, sd['relations'])

# ── Semantic relations: synonymy and antonymy, from a sense to another sense ──────────────────────────────
# <Sens> … <RelationSémantique><Type>synonym</Type><Cible cible="idⓢ2">nir</Cible></RelationSémantique> … </Sens>
# `cible` is the identifier of the target SENSE (the identifiant of a <Sens>); the text is only the target's headword, for people reading the XML.
# A relation is written once, on the sense where the author entered it; the page also shows it on the other sense (both types are symmetric).
# Relations of other types (an older dictionary's own) are left exactly as they are: never shown, never rewritten.
_REL_ALIASES = {'synonym': 'synonym', 'synonyme': 'synonym', 'synonymie': 'synonym', 'synonymy': 'synonym', 'synonyms': 'synonym', 'syn': 'synonym',
                'antonym': 'antonym', 'antonyme': 'antonym', 'antonymie': 'antonym', 'antonymy': 'antonym', 'antonyms': 'antonym', 'ant': 'antonym'}
_REL_TYPES = ('synonym', 'antonym')
_REL_MAX = 50

def _rel_type(text):
    """'synonym' or 'antonym' for what a dictionary may call them (Synonyms, synonymie, syn …); None for any other relation."""
    return _REL_ALIASES.get(re.sub(r'[\s.]+', '', (text or '').strip().lower()))

def _sense_relations(sn):
    out = []
    for r in sn.findall('RelationSémantique'):
        t, c = _rel_type(r.findtext('Type')), r.find('Cible')
        if t and c is not None and c.get('cible'):
            out.append({'type': t, 'target': c.get('cible')})
    return out

def _sense_index(root):
    """{sense identifiant: (entry element, sense element)} for the whole dictionary."""
    return {s.get('identifiant'): (e, s) for e in root.iter('EntréeLexicale') for s in e.findall('Sens') if s.get('identifiant')}

def _entry_label(e):
    forms = {n.get('langue', ''): (n.text or '').strip() for n in e.findall('Lemme/ReprésentationDeForme')}
    return next((forms[c] for c in _ID_ORDER if forms.get(c)), e.get('identifiant', ''))

def _prepare_relations(root, data, entry_el=None):
    """Check the relations the editor sends before they are written: a known type, an existing target sense (not the sense itself), no repeats.
    Senses that send no `relations` keep theirs as they are."""
    if not isinstance(data.get('senses'), list):
        return
    ids = _sense_index(root)
    existing = entry_el.findall('Sens') if entry_el is not None else []
    for sd in data['senses']:
        if not isinstance(sd, dict):
            continue
        rels = sd.get('relations')
        if not isinstance(rels, list):
            sd.pop('relations', None); continue
        ref = sd.get('ref')
        own = existing[ref].get('identifiant') if isinstance(ref, int) and 0 <= ref < len(existing) else None
        clean, seen = [], set()
        for r in rels[:_REL_MAX]:
            t, c = (r.get('type') if isinstance(r, dict) else None), (r.get('target') if isinstance(r, dict) else None)
            if t in _REL_TYPES and isinstance(c, str) and c in ids and c != own and (t, c) not in seen:
                seen.add((t, c)); clean.append({'type': t, 'target': c, 'label': _entry_label(ids[c][0])})
        sd['relations'] = clean

def _set_relations(node, rels):
    """Make the sense's relations of the two known types exactly `rels`; relations of any other type are not touched."""
    want = [(r['type'], r['target'], r.get('label') or r['target']) for r in rels]
    keep = {(t, c) for t, c, _ in want}
    have = set()
    for r in list(node.findall('RelationSémantique')):
        t, c = _rel_type(r.findtext('Type')), r.find('Cible')
        if not t or c is None or not c.get('cible'):
            continue
        if (t, c.get('cible')) in keep: have.add((t, c.get('cible')))
        else: node.remove(r)
    for t, c, label in want:
        if (t, c) not in have:
            r = etree.SubElement(node, 'RelationSémantique')
            etree.SubElement(r, 'Type').text = t
            etree.SubElement(r, 'Cible', cible=c).text = label

def _drop_relations_to(root, gone):
    """When senses (or an entry) disappear, the relations that point to them go too."""
    if not gone:
        return 0
    n = 0
    for r in list(root.iter('RelationSémantique')):
        c = r.find('Cible')
        if c is not None and c.get('cible') in gone:
            r.getparent().remove(r); n += 1
    return n

def _apply_senses(el, eid, payload):
    existing = el.findall('Sens')
    used, ordered = set(), []
    taken = {s.get('identifiant') for s in existing}
    for sd in payload:
        ref, node = sd.get('ref'), None
        if isinstance(ref, int) and 0 <= ref < len(existing) and ref not in used:
            node = existing[ref]; used.add(ref)
            _fill_sense(node, sd, existing=True)
        else:
            if not any((sd.get(k) or '').strip() for k in ('definition', 'shortGloss', 'notes')):
                continue                       # an empty new sense card is simply dropped
            k = 1
            while f'{eid}\u24e2{k}' in taken: k += 1
            sid = f'{eid}\u24e2{k}'; taken.add(sid)
            node = etree.Element('Sens', identifiant=sid)
            _fill_sense(node, sd, existing=False)
        ordered.append(node)
    # existing senses that were not referenced were removed by the author
    insert_at = list(el).index(existing[0]) if existing else len(el)
    for s in existing:
        el.remove(s)
    for i, node in enumerate(ordered):
        el.insert(insert_at + i, node)
        node.find('NuméroDeSens').text = str(i + 1)

def _senses_payload(data):
    """The senses sent by the editor; older callers send one flat sense."""
    if isinstance(data.get('senses'), list):
        return data['senses']
    if any(data.get(k) for k in ('gloss', 'shortGloss', 'notes')):
        return [{'ref': None, 'definition': data.get('gloss', ''),
                 'shortGloss': data.get('shortGloss', ''), 'notes': data.get('notes', '')}]
    return []

def _fill_etymon(ety, ed):
    def put(tag, val, attrs=None, keep_blank=True):
        sel = tag + (f'[@langue="{attrs["langue"]}"]' if attrs else '')
        node = ety.find(sel)
        if val:
            if node is None:
                node = etree.SubElement(ety, tag, **(attrs or {}))
            _set_text(node, val)
        elif node is not None and not keep_blank:
            ety.remove(node)
        elif node is not None:
            _set_text(node, '')
    if not str(ed.get('form') or '').strip():
        # cognates declared, proto-form unknown: the etymon then keeps only the list of its languages
        for tag in ('Langue', 'Forme', 'Glose', 'LienTLOPO', 'LienEtymograph'):
            for n in ety.findall(tag):
                ety.remove(n)
    else:
        put('Langue', str(ed.get('lang') or '').strip())
        put('Forme', str(ed.get('form') or '').strip())
        put('Glose', str(ed.get('gloss') or '').strip(), {'langue': 'eng'})
        put('LienTLOPO', str(ed.get('tlopo') or '').strip(), keep_blank=False)
        put('LienEtymograph', str(ed.get('etymograph') or '').strip(), keep_blank=False)
    if isinstance(ed.get('langs'), list):
        _set_langs_attr(ety, ed['langs'], keep_all=True)

def _apply_etymons(el, payload):
    """Make the entry's etymons the ones listed. An existing etymon is edited in place (its `ref` is its position), so
    anything else it holds is kept. A language belongs to one etymon only: the first one listing it keeps it."""
    ety_el = _entry_child(el, 'Étymologie')
    existing = ety_el.findall('Étymon') if ety_el is not None else []
    used, ordered, taken, chains = set(), [], set(), {}
    def declared(d):           # a proto-form, or at least two languages named as cognates
        return bool(str(d.get('form') or '').strip()) or (isinstance(d.get('langs'), list) and len({c for c in d['langs'] if c in LANG_CODES}) >= 2)
    items = [d for d in payload[:20] if isinstance(d, dict) and declared(d)]
    for ed in items:
        if isinstance(ed.get('langs'), list):
            asked = frozenset(c for c in LANG_CODES if c in {str(x) for x in ed['langs']})
            if asked in chains:                # the same languages as an earlier etymon: the two are stages of one chain (an older proto-language, then a later one), they share them
                mine = chains[asked]
            else:
                mine = [c for c in LANG_CODES if c in asked and c not in taken]
                taken.update(mine); chains[asked] = mine
            if not mine and len(items) > 1:
                continue                       # every language it asked for belongs to another chain
            ed = dict(ed, langs=mine)
        ref, node = ed.get('ref'), None
        if isinstance(ref, int) and 0 <= ref < len(existing) and ref not in used:
            node = existing[ref]; used.add(ref)
        else:
            node = etree.Element('Étymon')
        _fill_etymon(node, ed)
        ordered.append(node)
    if not ordered:
        if ety_el is not None:
            el.remove(ety_el)
        return
    ety_el = _entry_child(el, 'Étymologie', create=True)
    for n in existing:
        ety_el.remove(n)
    for n in ordered:
        ety_el.append(n)

def _split_variants(value, own_form=''):
    """The variants typed for one language: separated by ; or ~, no repeat, never the headword itself."""
    if isinstance(value, list):
        value = ';'.join(str(v) for v in value)
    out, own = [], _clean_form(own_form)
    for part in re.split(r'[;~]', str(value or '')):
        v = unicodedata.normalize('NFC', part.strip())
        if v and v != '\u2014' and _clean_form(v) != own and _clean_form(v) not in [_clean_form(x) for x in out]:
            out.append(v)
    return out

def _redirect_of(el):
    """(language code, id of the main entry) when this entry is the automatic 'see …' entry of a variant, else None."""
    vd = el.find('VarianteDe')
    return (vd.get('langue', ''), (vd.text or '').strip()) if vd is not None else None

def _apply_entry_data(el, eid, data):
    forms = data.get('forms') or {}
    lemme = _entry_child(el, 'Lemme', create=True)
    redirect = _redirect_of(el)
    if redirect:                                   # the form of a variant is the one its main entry gives: only the cognates are free
        cur = lemme.find(f'ReprésentationDeForme[@langue="{redirect[0]}"]')
        forms = dict(forms); forms[redirect[0]] = _text_of(cur) if cur is not None else ''
    for code in LANG_CODES:
        form = _lc_first(forms.get(code) or '')
        node = lemme.find(f'ReprésentationDeForme[@langue="{code}"]')
        if form:
            if node is None:
                node = etree.SubElement(lemme, 'ReprésentationDeForme', langue=code)
            _set_text(node, form)
        elif node is not None:
            lemme.remove(node)

    # form variants (haɣ ~ rɔka): {code: 'rɔka; …'}; absent = left as they are. Their 'see …' entries are made by _sync_variants
    if not redirect and isinstance(data.get('variants'), dict):
        for code in LANG_CODES:
            for n in lemme.findall(f'VarianteDeForme[@langue="{code}"]'):
                lemme.remove(n)
            for v in _split_variants(data['variants'].get(code), forms.get(code)):
                etree.SubElement(lemme, 'VarianteDeForme', langue=code).text = v

    # phonetic forms: {code: {text, auto}}; a language whose form was removed loses its IPA too
    ipa = data.get('ipa') if isinstance(data.get('ipa'), dict) else {}
    for code in LANG_CODES:
        node = lemme.find(f'FormePhonétique[@langue="{code}"]')
        rf_node = lemme.find(f'ReprésentationDeForme[@langue="{code}"]')
        has_form = rf_node is not None and _text_of(rf_node) not in ('', '\u2014')
        v = ipa.get(code)
        text = ((v.get('text') if isinstance(v, dict) else v) or '').strip() if v is not None else None
        if not has_form:
            if node is not None:
                lemme.remove(node)
        elif text:
            if node is None:
                node = etree.SubElement(lemme, 'FormePhonétique', langue=code)
            _set_text(node, text)
            if isinstance(v, dict) and v.get('auto'):
                node.set('statut', 'auto')
            else:
                node.attrib.pop('statut', None)
        elif text == '' and node is not None:
            lemme.remove(node)                 # cleared: it is re-derived just below

    hom = str(data.get('homonym') or '').strip()
    h = _entry_child(el, 'NuméroDHomonyme')
    if redirect:
        pass                                       # a 'see …' entry has no homonym number, part of speech, domain or senses of its own
    elif hom.isdigit():
        h = _entry_child(el, 'NuméroDHomonyme', create=True)
        _set_text(h, hom)
    elif h is not None:
        el.remove(h)

    for tag, key in ((() if redirect else (('ClasseGrammaticale', 'pos'), ('DomaineSémantique', 'domain')))):
        val = (data.get(key) or '').strip()
        c = _entry_child(el, tag)
        if val:
            _set_text(_entry_child(el, tag, create=True), val)
        elif c is not None:
            _set_text(c, '')

    # etymology: `etyms` = the whole list of etymons (absent = leave them as they are), each {ref, lang, form, gloss,
    # tlopo, etymograph, langs}; older callers send one `etym` (absent = leave, {} = remove, {form: …} = write)
    if isinstance(data.get('etyms'), list):
        _apply_etymons(el, data['etyms'])
    elif isinstance(data.get('etym'), dict):                 # older callers: one etymology, written to the first etymon
        e = data['etym']
        if not e.get('form'):
            _apply_etymons(el, [])
        else:
            first = _entry_child(el, 'Étymologie', create=True).find('Étymon')
            if first is None:
                first = etree.SubElement(_entry_child(el, 'Étymologie'), 'Étymon')
            _fill_etymon(first, e)

    if not redirect:
        _apply_senses(el, eid, _senses_payload(data))
    _ensure_ipa(el)                              # whatever is still missing is derived

def _build_entry_el(data, existing_ids=None, force_id=None):
    """A new <EntréeLexicale> built from the editor's data. Returns (element, id)."""
    forms = data.get('forms') or {}
    if force_id:
        eid = force_id
    else:
        base = (_slug_id(next((forms[c] for c in _ID_ORDER if forms.get(c)), ''))
                or _slug_id((_senses_payload(data) or [{}])[0].get('definition', '')) or 'new')
        eid, n = base, 2                       # a second entry with the same form becomes …_2
        while existing_ids and eid in existing_ids:
            eid = f'{base}_{n}'; n += 1
    el = etree.Element('EntréeLexicale', identifiant=eid)
    _apply_entry_data(el, eid, data)
    return el, eid

def _slug_id(s):
    """ASCII id from a form: diacritics dropped (mōrōs -> moros), anything else -> _."""
    s = unicodedata.normalize('NFKD', s or '')
    s = ''.join(c for c in s if not unicodedata.combining(c))
    return re.sub(r'[^a-zA-Z0-9]+', '_', s).strip('_').lower()[:20]

def _entry_form_set(e):
    out = set()
    for n in e.findall('Lemme/ReprésentationDeForme'):
        c, code = _clean_form(n.text), n.get('langue', '')
        if code in LANG_CODES and c and c != '\u2014':
            out.add((code, c))
    return out

def _number_homonyms(root, el):
    """When an entry carries a homonym number, give the other entries that share one of its
    forms (and have no number yet) the smallest free numbers, so the whole group is numbered."""
    h = (el.findtext('NuméroDHomonyme') or '').strip()
    if not h.isdigit():
        return
    mine = _entry_form_set(el)
    sharers = [e for e in root.findall('.//EntréeLexicale') if e is not el and _entry_form_set(e) & mine]
    used = {int(x.findtext('NuméroDHomonyme')) for x in sharers + [el]
            if (x.findtext('NuméroDHomonyme') or '').strip().isdigit()}
    for e in sharers:
        if (e.findtext('NuméroDHomonyme') or '').strip():
            continue
        n = 1
        while n in used: n += 1
        used.add(n)
        _set_text(_entry_child(e, 'NuméroDHomonyme', create=True), str(n))

# ── Orthography <-> IPA correspondences ─────────────────────────────────────────────────
# One table drives every conversion: the IPA suggested for a form, the reading of forms typed in
# IPA, and the start-up clean-up. It is edited in the dictionary's Settings (⚙) and kept in
# uploads/dictionary_settings.json; without that file the project's default table (project/orthography.json) applies.
# Several rows may share an orthographic letter (for a language where one letter stands for two sounds); the row ticked "default" is the
# one suggested when going from orthography to IPA, while EVERY row is understood when reading IPA.
_SETTINGS_PATH = os.path.join(UPLOAD_FOLDER, 'dictionary_settings.json')

def _row(orth, ipa, typ='consonant', default=True):
    return {'orth': unicodedata.normalize('NFC', orth), 'ipa': ipa, 'type': typ, 'default': default}

def _load_orthography():
    """The project's default orthography <-> IPA table (project/orthography.json). Without that file the table
    is empty: nothing is converted until the author fills in the Settings."""
    try:
        with open(PROJECT['files']['orthography'], encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    mk = lambda r: _row(str(r.get('orth', '')), str(r.get('ipa', '')), r.get('type', 'consonant'), bool(r.get('default', True)))
    default = {'name': str(data.get('name') or ''),
               'long_vowel_doubling': bool(data.get('longVowelDoubling', True)),   # a doubled vowel letter is long: ēē = ɪː
               'rows': [mk(r) for r in data.get('rows', []) if r.get('orth') and r.get('ipa')]}
    earlier = [[mk(r) for r in t] for t in data.get('previousDefaults', [])]       # tables of earlier releases
    return default, earlier

_DEFAULT_CORR, _LEGACY_DEFAULTS = _load_orthography()
def _rows_sig(rows):
    return sorted((r['orth'], r['ipa'], r.get('type', 'consonant'), bool(r.get('default'))) for r in rows)

# a settings file saved unchanged from an earlier default table is ignored: the project's current default applies
_AFFRICATES = {'ʧ': 't͡ʃ', 'ʤ': 'd͡ʒ', 'ʦ': 't͡s', 'ʣ': 'd͡z'}   # the one-glyph and the tie-bar spelling of an affricate

def _ipa_norm(s):
    return (s or '').replace('\u2011', '-')

def _clean_corr(cfg):
    """Validate a correspondence table from the Settings dialog. Returns (clean table, error)."""
    if not isinstance(cfg, dict) or not isinstance(cfg.get('rows'), list):
        return None, 'The table is missing.'
    rows, seen = [], set()
    for r in cfg['rows'][:500]:
        if not isinstance(r, dict):
            continue
        o = unicodedata.normalize('NFC', str(r.get('orth') or '').strip())
        i = str(r.get('ipa') or '').strip()
        if not o and not i:
            continue                                   # a blank line
        if not o or not i:
            return None, f'Each row needs both an orthographic letter and an IPA value ("{o or "?"}" / "{i or "?"}").'
        if len(o) > 6 or len(i) > 14:
            return None, f'"{o}" / "{i}" is too long for a single letter or sound.'
        if (o, i) in seen:
            continue
        seen.add((o, i))
        rows.append({'orth': o, 'ipa': i, 'type': 'vowel' if r.get('type') == 'vowel' else 'consonant',
                     'default': bool(r.get('default'))})
    if not rows:
        return None, 'The table needs at least one correspondence.'
    chosen = set()                                     # exactly one default per orthographic letter
    for r in rows:
        if r['default'] and r['orth'] not in chosen:
            chosen.add(r['orth'])
        else:
            r['default'] = False
    for r in rows:
        if r['orth'] not in chosen:
            r['default'] = True; chosen.add(r['orth'])
    return {'name': str(cfg.get('name') or '').strip()[:80],
            'long_vowel_doubling': bool(cfg.get('long_vowel_doubling', True)), 'rows': rows}, None

def _compile_corr(cfg):
    rows = [{'orth': unicodedata.normalize('NFC', r['orth']), 'ipa': r['ipa'],
             'vowel': r.get('type') == 'vowel', 'default': bool(r.get('default'))} for r in cfg['rows']]
    default = {}
    for r in rows:
        if r['default']:
            default.setdefault(r['orth'], r['ipa'])
    for r in rows:
        default.setdefault(r['orth'], r['ipa'])
    ipa_to_orth = {}
    for r in rows:
        ipa_to_orth.setdefault(r['ipa'], r['orth'])
    for glyph, tie in _AFFRICATES.items():           # t͡ʃ and ʧ are one sound: a table row serves both spellings
        if tie in ipa_to_orth and glyph not in ipa_to_orth:
            ipa_to_orth[glyph] = ipa_to_orth[tie]
        elif glyph in ipa_to_orth and tie not in ipa_to_orth:
            ipa_to_orth[tie] = ipa_to_orth[glyph]
    orth_chars = set(''.join(r['orth'] for r in rows))
    ipa_only = {c for c in ''.join(ipa_to_orth) if c not in orth_chars}
    long_v = bool(cfg.get('long_vowel_doubling', True))
    if long_v:
        ipa_only.add('ː')
    return {
        'orth_syms': sorted(default, key=len, reverse=True),          # longest letter first (n̄ before n)
        'default': default, 'ipa_syms': sorted(ipa_to_orth, key=len, reverse=True),
        'ipa_to_orth': ipa_to_orth, 'vowels': {r['orth'] for r in rows if r['vowel']}, 'long': long_v,
        'ipa_only': ipa_only,
        # sequences made of orthographic letters that the orthography writes differently (mb -> b)
        'ambiguous': [i for i, o in ipa_to_orth.items() if len(i) > 1 and i != o and all(c in orth_chars for c in i)],
    }

_corr_cache = {'mtime': None, 'cfg': None, 'compiled': None}

def _cfg_current():
    """The author's table (from Settings) or, if none was saved, the default one."""
    try:
        with open(_SETTINGS_PATH, encoding='utf-8') as f:
            cfg, err = _clean_corr((json.load(f) or {}).get('correspondences'))
        if cfg:
            sig = _rows_sig(cfg['rows'])
            if any(sig == _rows_sig(old) for old in _LEGACY_DEFAULTS):
                return _DEFAULT_CORR, False                  # saved unchanged from an earlier default
            return cfg, True
    except (OSError, ValueError):
        pass
    return _DEFAULT_CORR, False

_HEX = re.compile(r'^#[0-9a-fA-F]{6}$')

def _clean_colors(c):
    """{code: '#rrggbb'} with defaults for anything missing. Returns (colours, error)."""
    out = dict(_DEFAULT_COLORS)
    if isinstance(c, dict):
        for k in _DEFAULT_COLORS:
            v = str(c.get(k) or '').strip()
            if v:
                if not _HEX.match(v):
                    return None, f'"{v}" is not a colour like #2e5c8a.'
                out[k] = v.lower()
    return out, None

def _colors_current():
    try:
        with open(_SETTINGS_PATH, encoding='utf-8') as f:
            cols, err = _clean_colors((json.load(f) or {}).get('colors'))
        if cols:
            return cols
    except (OSError, ValueError):
        pass
    return dict(_DEFAULT_COLORS)

def _corr(cfg=None):
    """The compiled table (cached until the settings file changes)."""
    if cfg is not None:
        return _compile_corr(cfg)
    try:
        mt = os.path.getmtime(_SETTINGS_PATH)
    except OSError:
        mt = None
    if _corr_cache['compiled'] is None or _corr_cache['mtime'] != mt:
        c, _custom = _cfg_current()
        _corr_cache.update(mtime=mt, cfg=c, compiled=_compile_corr(c))
    return _corr_cache['compiled']

def _ipa_to_orth(s, corr=None):
    c = corr or _corr()
    s, out, i = _ipa_norm(s), [], 0
    while i < len(s):
        for ipa in c['ipa_syms']:
            if s.startswith(ipa, i):
                out.append(c['ipa_to_orth'][ipa]); i += len(ipa); break
        else:
            ch = s[i]
            out.append(out[-1] if (ch == 'ː' and c['long'] and out and out[-1] in c['vowels']) else ch)
            i += 1
    return unicodedata.normalize('NFC', ''.join(out))

def _looks_ipa(s, strict=False, corr=None):
    """True only when the form shows IPA-only signs. A form made of plain letters is left alone:
    it is either identical in both notations, or already orthographic (where j is /t͡ʃ/, not [j]).
    strict=True looks for unmistakable IPA symbols only (no 'mb'/'nd' guess): that is what runs
    on its own, because there is nobody to review the preview."""
    c = corr or _corr()
    t = _ipa_norm(s)
    return any(ch in c['ipa_only'] for ch in t) or (not strict and any(q in t for q in c['ambiguous']))

def _orth_to_ipa(s, corr=None):
    """Orthography -> IPA by the default row of each letter (a doubled vowel is long)."""
    c = corr or _corr()
    s = unicodedata.normalize('NFC', (s or '').replace('\u2011', '-')).lower()
    out, i, prev = [], 0, None
    while i < len(s):
        for sym in c['orth_syms']:
            if s.startswith(sym, i):
                long_here = c['long'] and sym in c['vowels'] and prev == sym
                out.append('ː' if long_here else c['default'][sym])
                prev = sym if sym in c['vowels'] else None
                i += len(sym); break
        else:
            out.append(s[i]); prev = None; i += 1
    return ''.join(out)

# ── Phonetic forms: <Lemme><FormePhonétique langue="…"> (as in LEXICA) ─────────
# Every form of an entry carries its IPA, shown in [ ] next to the headword. A transcription that
# was DERIVED from the orthography is stored with statut="auto" until the author confirms it:
# the derivation follows the correspondence table of the Settings (⚙).
def _load_seed_phonetic():
    """project/seed-phonetic-forms.json: {entry id: {language code: IPA}} the author gave for entries that were
    written before phonetic forms existed. Used (as confirmed) only while the entry still has that form."""
    try:
        with open(PROJECT['files']['seedPhonetic'], encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}

_SEED_IPA = _load_seed_phonetic()

def _ensure_ipa(el):
    """Give every form of the entry its phonetic form (none is overwritten). Returns how many were added."""
    lemme = el.find('Lemme')
    if lemme is None or not _corr()['orth_syms']:          # no orthography <-> IPA table: nothing to derive from
        return 0
    added, eid = 0, el.get('identifiant', '')

    def tail():                                # the last orthographic / phonetic form: new IPA goes right after it
        kids = [c for c in lemme if c.tag in ('ReprésentationDeForme', 'FormePhonétique')]
        return kids[-1] if kids else None

    for rf in lemme.findall('ReprésentationDeForme'):
        code, text = rf.get('langue', ''), (rf.text or '').strip()
        if code not in LANG_CODES or not text or text == '\u2014':
            continue
        node = lemme.find(f'FormePhonétique[@langue="{code}"]')
        if node is not None and _text_of(node):
            continue
        known = (_SEED_IPA.get(eid) or {}).get(code)
        confirmed = bool(known) and _ipa_to_orth(known) == text      # the entry still has the author's own form
        ipa = known if confirmed else _orth_to_ipa(text)
        if node is None:
            node = etree.Element('FormePhonétique', langue=code)
            anchor = tail()
            lemme.insert(list(lemme).index(anchor) + 1 if anchor is not None else 0, node)
        node.text = ipa
        if confirmed:
            node.attrib.pop('statut', None)
        else:
            node.set('statut', 'auto')
        added += 1
    return added

def _rederive_auto(tree):
    """Re-derive the phonetic forms still marked statut="auto" from the CURRENT table. A form the
    author wrote or confirmed is never touched. Returns how many changed."""
    n = 0
    for el in tree.getroot().findall('.//EntréeLexicale'):
        lemme = el.find('Lemme')
        if lemme is None:
            continue
        for fp in lemme.findall('FormePhonétique'):
            if fp.get('statut') != 'auto':
                continue
            rf = lemme.find(f'ReprésentationDeForme[@langue="{fp.get("langue", "")}"]')
            text = _text_of(rf) if rf is not None else ''
            if not text or text == '\u2014':
                continue
            new = _orth_to_ipa(text)
            if new != _text_of(fp):
                fp.text = new; n += 1
    return n

def _backup_dictionary(tag=''):
    import shutil, datetime
    bdir = os.path.join(UPLOAD_FOLDER, 'backups'); os.makedirs(bdir, exist_ok=True)
    path = os.path.join(bdir, 'dictionary-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + tag + '.xml')
    shutil.copyfile(_dict_path(), path)
    return path

def _auto_ipa():
    """On start-up (and after a dictionary upload): every entry gets its IPA, and the provisional
    ones are kept in line with the correspondence table. Backed up first."""
    try:
        if not os.path.exists(_dict_path()):
            return
        tree = _read_dict()
        added = sum(_ensure_ipa(el) for el in tree.getroot().findall('.//EntréeLexicale'))
        refreshed = _rederive_auto(tree)
        if added or refreshed:
            backup = _backup_dictionary('-ipa')
            _write_dict(tree)
            print(f"[dictionary] phonetic forms: {added} added, {refreshed} provisional one(s) re-derived "
                  f"from the correspondence table. Backup: {backup}")
    except Exception as e:
        print(f"[dictionary] automatic IPA step skipped: {e}")

@app.route('/api/dictionary/ipa-suggest', methods=['POST'])
def ipa_suggest():
    """IPA suggested for orthographic forms: {code: 'ron̄', …} -> {code: 'rɔŋ', …}."""
    forms = (request.get_json(silent=True) or {}).get('forms') or {}
    if not _corr()['orth_syms']:
        return jsonify({})
    return jsonify({c: _orth_to_ipa(f) for c, f in forms.items()
                    if c in LANG_CODES and (f or '').strip() not in ('', '\u2014')})

@app.route('/api/dictionary/entry/<entry_id>/ipa', methods=['POST'])
def ipa_confirm(entry_id):
    """Confirm (or un-confirm) the derived phonetic form of one language of an entry."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    code = data.get('lang', '')
    try:
        tree = _read_dict()
        node = tree.getroot().find(f'.//EntréeLexicale[@identifiant="{entry_id}"]/Lemme/FormePhonétique[@langue="{code}"]')
        if node is None:
            return jsonify({'error': 'Phonetic form not found'}), 404
        if data.get('confirmed', True):
            node.attrib.pop('statut', None)
        else:
            node.set('statut', 'auto')
        _write_dict(tree)
        return jsonify({'ok': True, 'auto': node.get('statut') == 'auto'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/colors.js')
def colors_js():
    """The language colours, as a script every page loads first: JS maps + CSS variables (--c-<language code> …)."""
    from flask import Response
    c = _colors_current()
    by_name = {_COLOR_NAMES[k]: v for k, v in c.items()}
    css = ':root{' + ''.join(f'--c-{k}:{v};' for k, v in c.items()) + '}'
    js = (f"window.DBT_COLORS={json.dumps(c)};window.DBT_COLORS_BY_NAME={json.dumps(by_name)};"
          f"(function(){{var s=document.createElement('style');s.textContent={json.dumps(css)};document.head.appendChild(s);}})();")
    return Response(js, mimetype='application/javascript', headers={'Cache-Control': 'no-cache'})

_DISPLAY_DEFAULT = {'relations': True}

def _clean_protos(v):
    """The proto-languages in the order of descent the author gave (oldest first): a list of short, distinct names."""
    out = []
    for x in (v if isinstance(v, list) else [])[:30]:
        x = re.sub(r'\s+', ' ', str(x or '')).strip()[:30]
        if x and x not in out:
            out.append(x)
    return out

def _clean_gloss_off(v):
    """The abbreviations of the Leipzig Glossing Rules the author does not need (unticked in the settings): distinct short codes."""
    out = []
    for x in (v if isinstance(v, list) else [])[:300]:
        x = str(x or '').strip()[:12]
        if x and x not in out:
            out.append(x)
    return out

def _clean_gloss_custom(v):
    """The author's own glossing abbreviations (e.g. REDUP, reduplication): [{abbr, name}], abbreviation in capitals, distinct."""
    out, seen = [], set()
    for x in (v if isinstance(v, list) else [])[:200]:
        if not isinstance(x, dict):
            continue
        a = re.sub(r'[^A-Za-z0-9\u2080-\u2089]', '', str(x.get('abbr') or '')).upper()[:12]
        n = re.sub(r'\s+', ' ', str(x.get('name') or '')).strip()[:80]
        if a and a not in seen:
            seen.add(a)
            out.append({'abbr': a, 'name': n})
    return out

# The parts of speech the author chooses from in the dictionary (Settings > Parts of speech): abbreviation, name, and whether the class holds
# lexemes (lexical words) or grammemes (grammatical words). This is the list a new project starts with; the author edits it in the Settings.
_GENERIC_POS = [(a, n, k) for a, n, k in (
    ('N', 'noun', 'lexeme'), ('V', 'verb', 'lexeme'), ('ADJ', 'adjective', 'lexeme'), ('ADV', 'adverb', 'lexeme'), ('NUM', 'numeral', 'lexeme'),
    ('PRO', 'pronoun', 'grammeme'), ('DET', 'determiner', 'grammeme'), ('ADP', 'adposition', 'grammeme'), ('CONJ', 'conjunction', 'grammeme'),
    ('PART', 'particle', 'grammeme'), ('INTJ', 'interjection', 'grammeme'))]

def _clean_pos(v):
    """The parts of speech: [{abbr, name, kind}], abbreviation distinct; kind is 'lexeme' or 'grammeme'."""
    out, seen = [], set()
    for x in (v if isinstance(v, list) else [])[:200]:
        if not isinstance(x, dict):
            continue
        a = re.sub(r'\s+', ' ', str(x.get('abbr') or '')).strip()[:16]
        n = re.sub(r'\s+', ' ', str(x.get('name') or '')).strip()[:80]
        k = 'grammeme' if x.get('kind') == 'grammeme' else 'lexeme'
        if a and a not in seen:
            seen.add(a)
            out.append({'abbr': a, 'name': n, 'kind': k})
    return out

def _default_pos():
    """The starting list of the parts of speech: the project's own (project/parts-of-speech.json: [{abbr, name, kind}]), else a short general one."""
    try:
        with open(os.path.join(os.path.dirname(PROJECT_PATH), 'parts-of-speech.json'), encoding='utf-8') as f:
            own = _clean_pos(json.load(f))
    except (OSError, ValueError):
        own = []
    return own or [{'abbr': a, 'name': n, 'kind': k} for a, n, k in _GENERIC_POS]

def _gloss_legend():
    """The wording this project gives to abbreviations of its own, beyond the standard ones: project/abbreviations.json,
    {"ABBR": {"full": "…", "desc": "…"}}. The code knows no language: what belongs to one project is in its folder."""
    try:
        with open(os.path.join(os.path.dirname(PROJECT_PATH), 'abbreviations.json'), encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(a)[:40]: {'full': str(v.get('full') or a)[:120], 'desc': str(v.get('desc') or '')[:300]}
            for a, v in (raw.items() if isinstance(raw, dict) else []) if isinstance(v, dict)}

def _display_current():
    """How the dictionary is shown (the author's choices, read by everyone): whether the semantic relations appear under the senses, and the order of
    descent of the proto-languages (protoOrder: the order in which the etymons of an entry are read)."""
    try:
        with open(_SETTINGS_PATH, encoding='utf-8') as f:
            d = json.load(f).get('display')
    except (OSError, ValueError, AttributeError):
        d = None
    d = d if isinstance(d, dict) else {}
    return {'relations': bool(d.get('relations', True)), 'protoOrder': _clean_protos(d.get('protoOrder')),
            'glossOff': _clean_gloss_off(d.get('glossOff')), 'glossCustom': _clean_gloss_custom(d.get('glossCustom')),
            'posList': _clean_pos(d['posList']) if 'posList' in d else _default_pos()}

def _merge_display(new):
    cur = _display_current()
    if not isinstance(new, dict):
        return cur
    return {'relations': bool(new.get('relations', cur['relations'])),
            'protoOrder': _clean_protos(new['protoOrder']) if 'protoOrder' in new else cur['protoOrder'],
            'glossOff': _clean_gloss_off(new['glossOff']) if 'glossOff' in new else cur['glossOff'],
            'glossCustom': _clean_gloss_custom(new['glossCustom']) if 'glossCustom' in new else cur['glossCustom'],
            'posList': _clean_pos(new['posList']) if 'posList' in new else cur['posList']}

def _proto_order():
    """The proto-languages in the author's order, then the others in the order they first appear in the dictionary."""
    seen = _display_current()['protoOrder'][:]
    d = get_dict_xml()
    if d is not None:
        for et in d.iter('Étymon'):
            l = (et.findtext('Langue') or '').strip()
            if l and l not in seen:
                seen.append(l)
    return seen

@app.route('/api/dictionary/display')
def dictionary_display():
    return jsonify(dict(_display_current(), glossLegend=_gloss_legend()))

def _pos_unlisted():
    """The parts of speech written in the dictionary that are not in the author's list: [{value, count}], most frequent first."""
    listed = {x['abbr'] for x in _display_current()['posList']}
    d, counts = get_dict_xml(), {}
    if d is not None:
        for el in d.iter('ClasseGrammaticale'):
            v = (el.text or '').strip()
            if v and v not in listed:
                counts[v] = counts.get(v, 0) + 1
    return [{'value': v, 'count': c} for v, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]

@app.route('/api/dictionary/settings', methods=['GET', 'POST'])
def dictionary_settings():
    """The orthography <-> IPA correspondence table of the dictionary (author only)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    if request.method == 'GET':
        cfg, custom = _cfg_current()
        return jsonify({'correspondences': cfg, 'defaults': _DEFAULT_CORR, 'custom': custom, 'display': _display_current(), 'protos': _proto_order(),
                        'colors': _colors_current(), 'default_colors': _DEFAULT_COLORS, 'color_names': _COLOR_NAMES,
                        'posUnlisted': _pos_unlisted(), 'posDefault': _default_pos()})
    data = request.get_json(silent=True) or {}
    cfg, err = _clean_corr(data.get('correspondences'))
    if err:
        return jsonify({'error': err}), 400
    cols, err = _clean_colors(data.get('colors') if 'colors' in data else _colors_current())
    if err:
        return jsonify({'error': err}), 400
    try:
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        tmp = _SETTINGS_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'correspondences': cfg, 'colors': cols,
                       'display': _merge_display(data.get('display'))},
                      f, ensure_ascii=False, indent=2)
        os.replace(tmp, _SETTINGS_PATH)
        _corr_cache['compiled'] = None
        rederived = 0
        if data.get('rederive') and os.path.exists(_dict_path()):
            tree = _read_dict()
            rederived = _rederive_auto(tree)
            if rederived:
                _backup_dictionary('-settings')
                _write_dict(tree)
        return jsonify({'ok': True, 'rederived': rederived})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/dictionary/settings/test', methods=['POST'])
def dictionary_settings_test():
    """Try a (not yet saved) table on a word: {correspondences, orth, ipa} -> {ipa, orth}."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    corr = data.get('correspondences') if isinstance(data.get('correspondences'), dict) else {}
    # while the author is still typing, a half-filled row is simply ignored (saving does refuse it)
    corr = dict(corr, rows=[r for r in (corr.get('rows') or []) if isinstance(r, dict)
                            and str(r.get('orth') or '').strip() and str(r.get('ipa') or '').strip()])
    cfg, err = _clean_corr(corr)
    if err:
        return jsonify({'error': err}), 400
    c = _compile_corr(cfg)
    return jsonify({'ipa': _orth_to_ipa(data.get('orth', ''), c), 'orth': _ipa_to_orth(data.get('ipa', ''), c)})

@app.route('/api/ipa/convert', methods=['POST'])
def ipa_convert():
    """The site-wide Orthography / IPA switch: {texts: [orthographic text, …]} -> {ipa: [the same texts in IPA, …]}, by the table of the Settings.
    Open to every visitor (it only converts what the visitor sends, and keeps nothing)."""
    data = request.get_json(silent=True) or {}
    texts = data.get('texts')
    if not isinstance(texts, list) or len(texts) > 3000 or any(not isinstance(t, str) or len(t) > 2000 for t in texts):
        return jsonify({'error': 'Send up to 3000 texts of at most 2000 characters.'}), 400
    c = _corr()
    return jsonify({'ipa': [_orth_to_ipa(t, c) for t in texts]})

def _ortho_collect(tree, strict=False):
    """The Lemme forms of the dictionary that are written in IPA: (changes, already-fine, entries)."""
    changes, kept, total = [], 0, 0
    for el in tree.getroot().findall('.//EntréeLexicale'):
        total += 1
        for node in el.findall('Lemme/ReprésentationDeForme'):
            code, text = node.get('langue', ''), (node.text or '').strip()
            if code not in LANG_CODES or not text or text == '\u2014':
                continue
            new = _ipa_to_orth(text) if _looks_ipa(text, strict) else text
            if new != text:
                changes.append({'id': el.get('identifiant', ''), 'lang': code, 'from': text, 'to': new, '_n': node})
            else:
                kept += 1
    return changes, kept, total

def _ortho_apply(tree, changes):
    """Back the dictionary file up, then write the converted forms. Returns the backup's path."""
    import shutil, datetime
    bdir = os.path.join(UPLOAD_FOLDER, 'backups')
    os.makedirs(bdir, exist_ok=True)
    backup = os.path.join(bdir, 'dictionary-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S') + '.xml')
    shutil.copyfile(_dict_path(), backup)
    for c in changes:
        c['_n'].text = c['to']
    _write_dict(tree)
    return backup

@app.route('/api/dictionary/orthography', methods=['GET', 'POST'])
def dictionary_orthography():
    """GET: preview which forms of the ACTIVE dictionary would be converted from IPA to
    orthography. POST: do it (the file is backed up first)."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    try:
        tree = _read_dict()
        changes, kept, total = _ortho_collect(tree)
        if request.method == 'GET':
            return jsonify({'entries': total, 'unchanged': kept,
                            'changes': [{k: v for k, v in c.items() if k != '_n'} for c in changes]})
        if not changes:
            return jsonify({'ok': True, 'converted': 0, 'backup': None})
        return jsonify({'ok': True, 'converted': len(changes), 'backup': _ortho_apply(tree, changes)})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

def _auto_orthography():
    """On start-up, write any form that is plainly IPA in the orthography, so the dictionary is
    orthographic without anyone having to remember a button. The file is backed up first, and
    only forms with unmistakable IPA symbols are touched (the button previews the rest)."""
    lock = os.path.join(UPLOAD_FOLDER, '.ortho.lock')
    try:
        if not os.path.exists(_dict_path()):
            return
        try:                                   # several workers may start together: one converts
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            if os.path.getmtime(lock) > __import__('time').time() - 60:
                return
        try:
            tree = _read_dict()
            changes, _kept, _total = _ortho_collect(tree, strict=True)
            if changes:
                backup = _ortho_apply(tree, changes)
                print(f"[dictionary] {len(changes)} form(s) written in IPA were converted to the "
                      f"orthography. Backup: {backup}")
        finally:
            try: os.remove(lock)
            except OSError: pass
    except Exception as e:                     # never stop the site from starting
        print(f"[dictionary] automatic orthography conversion skipped: {e}")

# ── Dictionary CRUD ───────────────────────────────────────────

@app.route('/api/dictionary/xml')
def dictionary_xml():
    """Serve the ACTIVE dictionary XML - the very file the add/edit/delete routes write to
    (an uploaded dictionary if there is one, otherwise dbt_dictionary.xml). The pages load
    the dictionary from here instead of guessing which file is current."""
    from flask import Response
    p = _dict_path()
    if not os.path.exists(p):
        return jsonify({'error': 'Dictionary XML not found'}), 404
    with open(p, 'rb') as f:
        data = f.read()
    return Response(data, mimetype='application/xml',
                    headers={'Cache-Control': 'no-store'})

def _has_own_data(r):
    """A 'see …' entry the author has worked on: a cognate in another language, or an etymology."""
    vd = _redirect_of(r)
    others = [n for n in r.findall('Lemme/ReprésentationDeForme') if n.get('langue') != (vd[0] if vd else '') and _text_of(n) not in ('', '\u2014')]
    return bool(others or r.findall('Étymologie/Étymon'))

def _sync_variants(root, el):
    """Each variant written for an entry has an entry of its own that only says 'see …': made here, renamed when the variant is rewritten,
    removed when the variant is (kept as an ordinary entry if the author has given it cognates or an etymology)."""
    eid = el.get('identifiant', '')
    lemme = el.find('Lemme')
    dictionnaire = root.find('Dictionnaire')
    if lemme is None or dictionnaire is None or _redirect_of(el):
        return
    mine = [r for r in root.findall('.//EntréeLexicale') if (_redirect_of(r) or ('', ''))[1] == eid and r is not el]
    taken = {e.get('identifiant', '') for e in root.findall('.//EntréeLexicale')}
    for code in LANG_CODES:
        want = [_text_of(n) for n in lemme.findall(f'VarianteDeForme[@langue="{code}"]') if _text_of(n)]
        have = [r for r in mine if _redirect_of(r)[0] == code]
        def form_of(r):
            n = r.find(f'Lemme/ReprésentationDeForme[@langue="{code}"]')
            return _clean_form(_text_of(n)) if n is not None else ''
        have_forms = {form_of(r) for r in have}
        stale = [r for r in have if form_of(r) not in {_clean_form(w) for w in want}]
        for w in want:
            if _clean_form(w) in have_forms:
                continue
            if stale:                                          # the variant was rewritten: its entry follows, with what the author gave it
                r = stale.pop(0)
                _set_text(r.find(f'Lemme/ReprésentationDeForme[@langue="{code}"]'), w)
                for ph in r.findall(f'Lemme/FormePhonétique[@langue="{code}"]'):
                    r.find('Lemme').remove(ph)
                _ensure_ipa(r)
                continue
            base = _slug_id(w) or 'variant'
            rid, n = base, 2
            while rid in taken:
                rid = f'{base}_{n}'; n += 1
            taken.add(rid)
            r = etree.Element('EntréeLexicale', identifiant=rid)
            lm = etree.SubElement(r, 'Lemme')
            etree.SubElement(lm, 'ReprésentationDeForme', langue=code).text = w
            etree.SubElement(r, 'VarianteDe', langue=code).text = eid
            _ensure_ipa(r)
            dictionnaire.append(r)
        for r in stale:
            if _has_own_data(r):
                r.remove(r.find('VarianteDe'))                 # the author's work on it is not thrown away
            else:
                r.getparent().remove(r)

@app.route('/api/dictionary/entry', methods=['POST'])
def add_dict_entry():
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    try:
        tree = _read_dict()
        root = tree.getroot()
        existing = {el.get('identifiant','') for el in root.findall('.//EntréeLexicale')}
        dictionnaire = root.find('Dictionnaire')
        if dictionnaire is None:
            return jsonify({'error': 'No <Dictionnaire> element'}), 500
        _prepare_relations(root, data)
        el, eid = _build_entry_el(data, existing_ids=existing)
        dictionnaire.append(el)
        _number_homonyms(root, el)
        _sync_variants(root, el)
        _write_dict(tree)
        return jsonify({'ok': True, 'id': eid})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/dictionary/entry/<entry_id>', methods=['PUT'])
def update_dict_entry(entry_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    try:
        tree = _read_dict()
        root = tree.getroot()
        old  = root.find(f'.//EntréeLexicale[@identifiant="{entry_id}"]')
        if old is None:
            return jsonify({'error': 'Entry not found'}), 404
        _prepare_relations(root, data, old)
        before = {s.get('identifiant') for s in old.findall('Sens')}
        _apply_entry_data(old, entry_id, data)      # in place: nothing else in the entry is lost
        _drop_relations_to(root, before - {s.get('identifiant') for s in old.findall('Sens')})     # a sense the author removed: no relation points to it any more
        _number_homonyms(root, old)
        _sync_variants(root, old)
        _write_dict(tree)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/dictionary/entry/<entry_id>', methods=['DELETE'])
def delete_dict_entry(entry_id):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    try:
        tree = _read_dict()
        root = tree.getroot()
        el   = root.find(f'.//EntréeLexicale[@identifiant="{entry_id}"]')
        if el is None:
            return jsonify({'error': 'Entry not found'}), 404
        gone = {s.get('identifiant') for s in el.findall('Sens')} | {entry_id}
        redirect = _redirect_of(el)
        if redirect:                                           # deleting a 'see …' entry takes the variant off its main entry
            main = root.find(f'.//EntréeLexicale[@identifiant="{redirect[1]}"]')
            mine = _clean_form(_text_of(el.find(f'Lemme/ReprésentationDeForme[@langue="{redirect[0]}"]')))
            if main is not None:
                for n in main.findall(f'Lemme/VarianteDeForme[@langue="{redirect[0]}"]'):
                    if _clean_form(_text_of(n)) == mine:
                        n.getparent().remove(n)
        else:                                                  # deleting an entry deletes its 'see …' entries
            for r in [r for r in root.findall('.//EntréeLexicale') if (_redirect_of(r) or ('', ''))[1] == entry_id]:
                gone.add(r.get('identifiant', '')); r.getparent().remove(r)
        el.getparent().remove(el)
        _drop_relations_to(root, gone)
        _write_dict(tree)
        return jsonify({'ok': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# ── Text examples for dictionary entries ─────────────────────────────────────
# An entry's examples are the sentences, in texts whose glosses the author has
# CONFIRMED, that contain one of its forms. Computed on the fly, so they stay in
# sync with confirmations and also work for entries added earlier.

# Language code used in a transcription XML (xml:lang) -> the project's language code (_TX_LANG_TO_CODE,
# from the languages' "aliases" in project.json). A text in a language the project does not describe is simply absent.

# a number typed at the start of a heading ("§1 Pronouns", "2.1 Person"): the sections are numbered by the page and by LaTeX
_TYPED_NUMBER = re.compile(r'^(?:§\s*\d+(?:\.\d+)*\.?|\d+(?:\.\d+)+\.?|\d+\.)\s+')

def _lc_first(s):
    """Headwords of the dictionary begin with a lower-case letter (a name, a word that began a sentence in the text: all alike).
    Only the first letter changes, and a boundary mark before it (-ra, =ra, *) is skipped."""
    s = unicodedata.normalize('NFC', (s or '').strip())
    if s.upper() == s and sum(c.isalpha() for c in s) > 1:       # an all-capital label (LOC, PRF-) is not a word with a capital
        return s
    m = re.match(r'^([^\w]*)(\w)(.*)$', s, re.S)
    return (m.group(1) + m.group(2).lower() + m.group(3)) if m else s

def _clean_form(s):
    """Lower-case a form and strip the punctuation after it. The morpheme-boundary marks (- and =) stay: a suffix -kma, a prefix
    kma- and a clitic =kma are bound morphemes, never the same entry as the free word kma."""
    s = unicodedata.normalize('NFC', (s or '').strip())     # ō typed as o + macron == ō
    return re.sub(r'[.,;!?]+$', '', s).lower()

def _entry_forms_clean(el):
    forms = {}
    for node in el.findall('Lemme/ReprésentationDeForme'):
        code, c = node.get('langue', ''), _clean_form(node.text)
        if code in LANG_CODES and c and c != '\u2014':
            forms[code] = c
    return forms

def _cited_example(key, ef):
    """{{cite: key}} -> the example object the dictionary page draws (as in /api/dictionary/examples), or None if it does not exist.
    `ef` = the entry's cleaned forms {code: form}: the columns that hold the entry's word are marked."""
    def parallel(typ, idx, title, sid, tokens, glosses, transl):
        n_cols = max((len(tokens.get(c, [])) for c in LANG_CODES), default=0)
        cols = []
        for ci in range(n_cols):
            col = {c: _clean_form(tokens.get(c, [])[ci] if ci < len(tokens.get(c, [])) else '') for c in LANG_CODES}
            if ef and sum(1 for c, v in ef.items() if col.get(c) == v) >= min(2, len(ef)):
                cols.append(ci)
        return {'type': typ, 'index': idx, 'title': title, 'sentence_id': sid, 'tokens': tokens,
                'glosses': glosses, 'translation': transl, 'match_cols': cols}
    if key.startswith('papers#'):
        sid = key.split('#', 1)[1].strip()
        ex = _paper_example(sid)
        if ex is None:
            return None
        tokens, glosses, _n, transl = _paper_state(ex)
        return parallel('papers', 0, PAPERS_TITLE, sid, tokens, glosses, transl)
    if key.startswith('fieldnotes#'):
        parts = key.split('#', 2)
        xml = get_fieldnotes_xml()
        if xml is None or len(parts) < 3 or not parts[1].isdigit():
            return None
        tgs = xml.findall('.//tiGroup')
        idx, sid = int(parts[1]), parts[2].strip()
        if idx >= len(tgs):
            return None
        rfg = next((r for r in tgs[idx].findall('rfGroup') if (r.findtext('rf') or '').strip() == sid), None)
        if rfg is None:
            return None
        grp = rfg.find('bslGroup') if rfg.find('bslGroup') is not None else rfg.find('frGroup')
        prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip() if grp is not None else ''
        stored = _load_stored_glosses(f'fieldnotes_{idx}').get(sid)
        if isinstance(stored, dict) and isinstance(stored.get('tokens'), dict) and stored.get('tokens'):
            tokens, glosses = stored['tokens'], stored.get('glosses', [])
        else:
            tokens = {}
            for code in LANG_CODES:
                vals = [nd.text.strip() for nd in (grp.findall(code) if grp is not None else []) if nd.text and nd.text.strip()]
                tokens[code] = _tokenize_form(' '.join(vals)) if vals else []
            glosses = []
        transl = stored.get('translation') if isinstance(stored, dict) and stored.get('translation') is not None else prompt
        return parallel('fieldnotes', idx, (tgs[idx].findtext('ti') or '').strip(), sid, tokens, glosses, transl)
    if '#' in key:
        fn, sid = (x.strip() for x in key.split('#', 1))
        path = os.path.join(TRANSCRIPTIONS_FOLDER, os.path.basename(fn))
        if not os.path.isfile(path):
            return None
        try:
            data = _parse_tx(path)
        except Exception:
            return None
        sent = next((s for s in data['sentences'] if s['id'] == sid), None)
        code = _TX_LANG_TO_CODE.get((data.get('lang') or '').strip())
        if sent is None or not code:
            return None
        stored = _load_stored_glosses(os.path.basename(fn)).get(sid)
        if isinstance(stored, dict) and stored.get('tokens'):
            toks, glosses = _stored_tokens(stored, code), stored.get('glosses', [])
            transl = stored.get('translation') if stored.get('translation') is not None else sent['transl']
        else:
            toks, glosses, transl = _tokenize_form(sent['form']), [], sent['transl']
        cols = [i for i, t in enumerate(map(_clean_form, toks)) if code in ef and t == ef[code]]
        return {'type': 'narrative', 'file': os.path.basename(fn), 'title': data['title'], 'lang': code, 'sentence_id': sid,
                'tokens': toks, 'glosses': glosses, 'translation': transl, 'match_cols': cols}
    return None

@app.route('/api/dictionary/cited-examples')
def dictionary_cited_examples():
    """The examples the author chose for senses: {"entry id|sense position": {examples: [...], missing: [keys that do not exist]}}."""
    d = get_dict_xml()
    out = {}
    if d is None:
        return jsonify(out)
    for el in d.findall('.//EntréeLexicale'):
        ef = None
        for ref, sn in enumerate(el.findall('Sens')):
            keys = _example_keys(_text_of(sn.find('Exemples')))
            if not keys:
                continue
            ef = _entry_forms_clean(el) if ef is None else ef
            found, missing = [], []
            for k in keys:
                obj = _cited_example(k, ef)
                (found if obj else missing).append(obj if obj else k)
            out[f"{el.get('identifiant', '')}|{ref}"] = {'examples': found, 'missing': missing}
    return jsonify(out)

@app.route('/api/dictionary/examples')
def dictionary_examples():
    try:
        d = get_dict_xml()
        if d is None:
            return jsonify({})
        entry_forms = {}
        for el in d.findall('.//EntréeLexicale'):
            forms = {}
            for node in el.findall('Lemme/ReprésentationDeForme'):
                code = node.get('langue', '')
                c = _clean_form(node.text)
                if code in LANG_CODES and c and c != '\u2014':
                    forms[code] = c
            if forms:
                entry_forms[el.get('identifiant', '')] = forms
        result = {eid: [] for eid in entry_forms}
        # the glosses of each entry's senses: they decide WHICH homonym an attestation belongs to
        entry_glosses = {}
        for el in d.findall('.//EntréeLexicale'):
            entry_glosses[el.get('identifiant', '')] = {
                _clean_form(_text_of(sn.find('gloss')) or _text_of(sn.find('Glose[@langue="eng"]')))
                for sn in el.findall('Sens')} - {''}

        def narrow(cands, gloss):
            """Several entries match one word: keep those that have a sense glossed like the word
            was glossed in the text. If none does (or it is unglossed) the word stays ambiguous."""
            g = _clean_form(gloss)
            if len(cands) > 1 and g:
                keep = [c for c in cands if g in entry_glosses.get(c, set())]
                if keep:
                    return keep
            return cands

        # ---- fieldwork-style texts (fieldnotes + examples from papers): parallel languages ----
        fx = get_fieldnotes_xml()
        groups = fx.findall('.//tiGroup') if fx is not None else []
        sources = []   # (type, index, gloss-store key, title, {sentence id: default translation})
        for fname in sorted(os.listdir(GLOSSES_FOLDER)):
            m = re.fullmatch(r'fieldnotes_(\d+)\.json', fname)
            if not m:
                continue
            idx = int(m.group(1))
            title, prompts = '', {}
            if idx < len(groups):
                title = (groups[idx].findtext('ti') or '').strip()
                for rfg in groups[idx].findall('rfGroup'):
                    grp = rfg.find('bslGroup')
                    if grp is None:
                        grp = rfg.find('frGroup')
                    if grp is not None:
                        prompts[(rfg.findtext('rf') or '').strip()] = (
                            grp.findtext('bsl') or grp.findtext('fr') or '').strip()
            sources.append(('fieldnotes', idx, f'fieldnotes_{idx}', title, prompts))
        sources.append(('papers', 0, 'papers_0', PAPERS_TITLE,
                        {x.get('id'): (x.findtext('Translation[@lang="eng"]') or '').strip()
                         for x in _paper_examples()}))
        for typ, idx, key, title, prompts in sources:
            stored = _load_stored_glosses(key)
            for sid, g in stored.items():
                if not (isinstance(g, dict) and g.get('confirmed') is True
                        and isinstance(g.get('tokens'), dict)):
                    continue
                tokens = g['tokens']
                n_cols = max((len(tokens.get(c, [])) for c in LANG_CODES), default=0)
                matched = {}   # entry id -> [column indexes]
                for ci in range(n_cols):
                    col = {c: _clean_form(tokens.get(c, [])[ci]
                                          if ci < len(tokens.get(c, [])) else '')
                           for c in LANG_CODES}
                    cands = [eid for eid, ef in entry_forms.items()
                             if sum(1 for c, v in ef.items() if col.get(c) == v) >= min(2, len(ef))]
                    col_gloss = g.get('glosses', [])[ci] if ci < len(g.get('glosses', [])) else ''
                    for eid in narrow(cands, col_gloss):
                        matched.setdefault(eid, []).append(ci)
                for eid, cols in matched.items():
                    transl = (g.get('translation') if g.get('translation') is not None
                              else prompts.get(sid, ''))
                    result[eid].append({
                        'type': typ, 'index': idx, 'title': title,
                        'sentence_id': sid, 'tokens': tokens,
                        'glosses': g.get('glosses', []),
                        'translation': transl, 'match_cols': cols})

        # ---- transcribed narratives: a single language per sentence ----
        for fn in sorted(os.listdir(TRANSCRIPTIONS_FOLDER)):
            if not fn.endswith('.xml'):
                continue
            stored = _load_stored_glosses(fn)
            confirmed = {sid: g for sid, g in stored.items()
                         if isinstance(g, dict) and g.get('confirmed') is True
                         and isinstance(g.get('tokens'), (list, dict))}
            if not confirmed:
                continue
            try:
                data = _parse_tx(os.path.join(TRANSCRIPTIONS_FOLDER, fn))
            except Exception:
                continue
            code = _TX_LANG_TO_CODE.get((data.get('lang') or '').strip())
            if not code:
                continue
            sent_transl = {s['id']: s['transl'] for s in data['sentences']}
            for sid, g in confirmed.items():
                raw_toks = _stored_tokens(g, code)
                toks = [_clean_form(t) for t in raw_toks]
                col_glosses = g.get('glosses', [])
                hit_cols = {eid: [i for i, t in enumerate(toks) if t == ef[code]]
                            for eid, ef in entry_forms.items() if code in ef}
                for i in sorted({i for v in hit_cols.values() for i in v}):
                    owners = narrow([eid for eid, v in hit_cols.items() if i in v],
                                    col_glosses[i] if i < len(col_glosses) else '')
                    for eid in hit_cols:
                        if eid not in owners and i in hit_cols[eid]:
                            hit_cols[eid].remove(i)
                for eid, cols in hit_cols.items():
                    if cols:
                        transl = (g.get('translation') if g.get('translation') is not None
                                  else sent_transl.get(sid, ''))
                        result[eid].append({
                            'type': 'narrative', 'file': fn, 'title': data['title'],
                            'lang': code, 'sentence_id': sid,
                            'tokens': raw_toks, 'glosses': g.get('glosses', []),
                            'translation': transl, 'match_cols': cols})
        for r in d.findall('.//EntréeLexicale'):                  # a sentence with a variant is an example of the main entry
            rd, rid = _redirect_of(r), r.get('identifiant', '')
            if rd and rd[1] in result and rid in result and rid != rd[1]:
                seen = {(x.get('file') or x.get('type'), x.get('sentence_id')) for x in result[rd[1]]}
                result[rd[1]] += [x for x in result[rid] if (x.get('file') or x.get('type'), x.get('sentence_id')) not in seen]
                result[rid] = []
        return jsonify({k: v for k, v in result.items() if v})
    except Exception as e:
        import traceback
        return jsonify({'error': str(e), 'traceback': traceback.format_exc()}), 500

@app.route('/api/dictionary/entries')
def dictionary_entries():
    """Return all entries with their 5-language forms and the glosses of ALL their senses.
    Used by the viewer and the grammar page to suggest glosses, show previews and link words."""
    d = get_dict_xml()
    if d is None:
        return jsonify({'entries': []})
    entries = []
    for el in d.findall('.//EntréeLexicale'):
        senses = []
        for i, sn in enumerate(el.findall('Sens'), 1):
            cur = _sense_current(sn)
            # <gloss> (short interlinear label) is preferred over the full definition
            short = _text_of(sn.find('gloss')) or _text_of(sn.find('Glose[@langue="eng"]'))
            if short:
                s = {'n': i, 'gloss': short, 'definition': cur['definition']}
                if _langs_attr(sn):
                    s['langs'] = _langs_attr(sn)
                senses.append(s)
        if not senses:
            continue
        forms = {}
        for node in el.findall('Lemme/ReprésentationDeForme'):
            lang = node.get('langue', '')
            if lang and node.text:
                forms[lang] = _lc_first(node.text)
        hom = (el.findtext('NuméroDHomonyme') or '').strip()
        entries.append({
            'id':       el.get('identifiant', ''),
            'gloss':    senses[0]['gloss'],                  # first sense (kept for older callers)
            'glosses':  [s['gloss'] for s in senses],        # every sense
            'senses':   senses,
            'homonym':  hom if hom.isdigit() else '',
            'forms':    forms,
        })
    return jsonify({'entries': entries})

# ══════════════════════════════════════════════════════════════
#  LATEX EXPORT
# ══════════════════════════════════════════════════════════════

# Characters that must be escaped in LaTeX prose (not in math/verbatim)
_LATEX_ESC = str.maketrans({
    '&': r'\&', '%': r'\%', '$': r'\$', '#': r'\#',
    '_': r'\_', '{': r'\{', '}': r'\}',
    '~': r'\textasciitilde{}', '^': r'\textasciicircum{}',
    '\\': r'\textbackslash{}',
})

def _le(s):
    """Escape a plain-text string for LaTeX."""
    return str(s).translate(_LATEX_ESC)

# ── Shortcode → LaTeX ─────────────────────────────────────────

def _example_latex(ex_id, n):
    ex = _paper_example(ex_id)
    if ex is None:
        return f'\\textit{{[Example {_le(ex_id)} not found]}}'
    glosses_raw = (ex.findtext('Glosses') or '').split()
    translation = (ex.findtext('Translation[@lang="eng"]') or '').strip()
    label = (ex.findtext('Label') or '').strip()
    cols = [_gloss_latex(g) for g in glosses_raw]
    rows = []
    for code in LANG_CODES:
        lang = LANG_MAP[code]
        abbr = LANG_ABBR[lang]
        tier = ex.find(f'Tier[@lang="{code}"]')
        if tier is None or not tier.text:
            continue
        forms = [_le(f) for f in tier.text.strip().split()]
        rows.append(f'\\textit{{{_le(abbr)}}} & ' + ' & '.join(forms) + r' \\')
    sep = 'l' * (len(cols) + 1)
    gloss_row = ' & '.join([''] + cols) + r' \\'
    tabular = (
        f'\\begin{{tabular}}[t]{{@{{}}{sep}@{{}}}}\n'
        + '\n'.join(rows) + '\n'
        + r'\midrule' + '\n'
        + gloss_row + '\n'
        + r'\end{tabular}'
    )
    transl = _le(translation)
    label_tex = f'\\textit{{{_le(label)}}}\\\\\n' if label else ''
    return (f'\\begin{{exe}}\n\\ex\\label{{ex:{_le(ex_id)}}}\n'
            f'{label_tex}{tabular}\\\\\n'
            f'\\trans `{transl}\'\n'
            f'\\end{{exe}}')

def _entry_latex(entry_id):
    d = get_dict_xml()
    if d is None:
        return f'\\textit{{{_le(entry_id)}}}'
    el = d.find(f'.//EntréeLexicale[@identifiant="{entry_id}"]')
    if el is None:
        return f'\\textit{{{_le(entry_id)}}}'
    gloss = (el.findtext('Sens/Glose[@langue="eng"]') or entry_id).strip()
    parts = []
    shown = _chip_forms(el)                            # the same forms as the chip in the grammar page
    for code in LANG_CODES:
        lang = LANG_MAP[code]
        abbr = LANG_ABBR[lang]
        form = shown.get(code, '')
        if form:
            parts.append(f'{_le(abbr)}.~\\textit{{{_le(form)}}}')
    forms_str = ', '.join(parts)
    return f'\\textit{{{_le(gloss)}}} [{forms_str}]'

def _cite_fieldnotes_latex(group_index, sent_id, n, opts=None):
    xml = get_fieldnotes_xml()
    if xml is None:
        return f'\\textit{{[Fieldnotes not loaded]}}'
    tgs = xml.findall('.//tiGroup')
    if group_index >= len(tgs):
        return f'\\textit{{[Group {group_index} not found]}}'
    tg  = tgs[group_index]
    rfg = next((r for r in tg.findall('rfGroup')
                if (r.findtext('rf') or '').strip() == sent_id), None)
    if rfg is None:
        return f'\\textit{{[{_le(sent_id)} not found]}}'
    grp    = rfg.find('bslGroup') or rfg.find('frGroup')
    prompt = (grp.findtext('bsl') or grp.findtext('fr') or '').strip() if grp else ''
    stored = _load_stored_glosses(f'fieldnotes_{group_index}').get(sent_id)
    display_transl = (stored.get('translation') if stored and isinstance(stored, dict)
                      and stored.get('translation') is not None else prompt)
    if stored and isinstance(stored, dict) and stored.get('tokens'):
        tokens     = stored['tokens']
        col_glosses = stored.get('glosses', [])
        n_cols = max((len(tokens.get(c, [])) for c, _, _ in _FN_LANGS), default=0)
    else:
        tokens = {}; n_cols = 0
        for code, _, _ in _FN_LANGS:
            toks = _tokenize_form((grp.findall(code)[0].text or '') if grp and grp.findall(code) else '')
            tokens[code] = toks; n_cols = max(n_cols, len(toks))
        col_glosses = [''] * n_cols
        for code, _, _ in _FN_LANGS:
            while len(tokens[code]) < n_cols: tokens[code].append('')
    tokens, col_glosses, n_cols, display_transl = _crop_example(tokens, col_glosses, n_cols, display_transl, opts)
    rows = []
    for code, abbr, _ in _FN_LANGS:
        cells = [_le(tokens[code][i] if i < len(tokens[code]) else '---') for i in range(n_cols)]
        rows.append(f'\\textit{{{_le(abbr)}}} & ' + ' & '.join(cells) + r' \\')
    gloss_cells = [_gloss_latex(col_glosses[i] if i < len(col_glosses) else '') for i in range(n_cols)]
    sep      = 'l' * (n_cols + 1)
    gloss_row = ' & '.join([''] + gloss_cells) + r' \\'
    tabular = (f'\\begin{{tabular}}[t]{{@{{}}{sep}@{{}}}}\n'
               + '\n'.join(rows) + '\n'
               + r'\midrule' + '\n'
               + gloss_row + '\n'
               + r'\end{tabular}')
    return (f'\\begin{{exe}}\n\\ex\\label{{ex:{n}}}\n'
            f'{tabular}\\\\\n'
            f'\\trans `{_le(display_transl)}\'\n'
            f'\\end{{exe}}')

def _cite_narrative_latex(filename, sent_id, n, opts=None):
    path = os.path.join(TRANSCRIPTIONS_FOLDER, filename)
    if not os.path.exists(path):
        return f'\\textit{{[{_le(filename)} not found]}}'
    try:
        data = _parse_tx(path)
    except Exception:
        return f'\\textit{{[Parse error in {_le(filename)}]}}'
    sent = next((s for s in data['sentences'] if s['id'] == sent_id), None)
    if not sent:
        return f'\\textit{{[{_le(sent_id)} not found]}}'
    stored = _load_stored_glosses(filename).get(sent_id)
    transl = (stored.get('translation') if stored and isinstance(stored, dict)
              and stored.get('translation') is not None else sent['transl'])
    lang_code = data.get('lang', '')
    opts = opts or {}
    if opts.get('translation') is not None:
        transl = opts['translation']
    if isinstance(stored, dict) and stored.get('tokens'):
        toks = _stored_tokens(stored, _TX_LANG_TO_CODE.get(lang_code) or lang_code)
        gl = stored.get('glosses', [])
        if opts.get('crop'):
            toks, gl = _crop_list(toks, opts['crop']), _crop_list(gl, opts['crop'])
        form_cells  = ' & '.join(_le(t) for t in toks)
        gloss_cells = ' & '.join(_gloss_latex(gl[i] if i < len(gl) else '') for i in range(len(toks)))
        body = (f'\\begin{{tabular}}[t]{{@{{}}{"l" * len(toks)}@{{}}}}\n'
                f'{form_cells}\\\\\n{gloss_cells}\\\\\n\\end{{tabular}}')
    elif sent['has_gloss'] and sent['words']:
        words = _crop_list(sent['words'], opts.get('crop'))
        form_cells  = ' & '.join(_le(w['form'])  for w in words)
        gloss_cells = ' & '.join(_gloss_latex(w['gloss'] or '') for w in words)
        sep = 'l' * len(words)
        body = (f'\\begin{{tabular}}[t]{{@{{}}{sep}@{{}}}}\n'
                f'{form_cells}\\\\\n{gloss_cells}\\\\\n\\end{{tabular}}')
    else:
        manual = (stored if isinstance(stored, str) else '')
        body = f'\\gll {_le(sent["form"])} \\\\\n     {_gloss_latex(manual)} \\\\'
    return (f'\\begin{{exe}}\n\\ex\\label{{ex:{n}}}\n'
            f'{body}\\\\\n'
            f'\\trans `{_le(transl)}\'\n'
            f'\\end{{exe}}')

# ── Markdown → LaTeX ──────────────────────────────────────────

def _cite_papers_latex(example_id, n, opts=None):
    ex = _paper_example(example_id)
    if ex is None:
        return f'\\textit{{[{_le(example_id)} not found]}}'
    tokens, col_glosses, n_cols, transl = _paper_state(ex)
    tokens, col_glosses, n_cols, transl = _crop_example(tokens, col_glosses, n_cols, transl, opts)
    rows = []
    for code, abbr, _ in _FN_LANGS:
        cells = [_le((tokens.get(code, [])[i] if i < len(tokens.get(code, [])) else '') or '---')
                 for i in range(n_cols)]
        rows.append(f'\\textit{{{_le(abbr)}}} & ' + ' & '.join(cells) + r' \\')
    gloss_row = ' & '.join([''] + [_le(col_glosses[i] if i < len(col_glosses) else '') for i in range(n_cols)]) + r' \\'
    label = (ex.findtext('Label') or '').strip()
    label_tex = f'\\textit{{{_le(label)}}}\\\\\n' if label else ''
    tabular = (f'\\begin{{tabular}}[t]{{@{{}}{"l" * (n_cols + 1)}@{{}}}}\n'
               + '\n'.join(rows) + '\n' + r'\midrule' + '\n' + gloss_row + '\n' + r'\end{tabular}')
    return (f'\\begin{{exe}}\n\\ex\\label{{ex:{n}}}\n{label_tex}{tabular}\\\\\n'
            f'\\trans `{_le(transl)}\'\n\\end{{exe}}')

def _md_to_latex_body(source, cited=None):
    """Convert grammar Markdown (with shortcodes) to a LaTeX body string. `cited` collects the keys of the
    references cited with {{source: …}} (they make the References section)."""
    cited = cited if cited is not None else set()
    counter = [0]
    source, phono_blocks = phono.extract(source)

    def resolve_cite(m):
        counter[0] += 1; n = counter[0]
        spec, opts = _parse_cite_spec(m.group(1).strip())
        try:
            if spec.startswith('papers#'):
                return _cite_papers_latex(spec.split('#', 1)[1].strip(), n, opts)
            if spec.startswith('fieldnotes#'):
                parts = spec.split('#', 2)
                return _cite_fieldnotes_latex(int(parts[1]), parts[2].strip(), n, opts)
            elif '#' in spec:
                fn, sid = spec.split('#', 1)
                return _cite_narrative_latex(fn.strip(), sid.strip(), n, opts)
        except Exception as e:
            return f'\\textit{{[cite error: {_le(str(e))}]}}'
        return f'\\textit{{[invalid cite]}}'

    def resolve_example(m):
        counter[0] += 1
        return _example_latex(m.group(1).strip(), counter[0])

    # 1. Resolve shortcodes
    src = re.sub(r'\{\{\s*cite\s*:\s*([^\}]+)\}\}',    resolve_cite,    source)
    src = re.sub(r'\{\{\s*example\s*:\s*([^\}]+)\}\}', resolve_example, src)
    src = re.sub(r'\{\{\s*entry\s*:\s*([^\}]+)\}\}',
                 lambda m: _entry_latex(m.group(1).strip()), src)
    src = _SOURCE_RE.sub(lambda m: _source_latex(_html.unescape(m.group(1)).strip(), cited), src)
    gloss_by_id = glossary_lib.entry_index(GLOSSARY_FOLDER)[1]
    by_label = _caption_index()[1]                      # {{ref: label}}: the word of the project and LaTeX's own number (not inside a code block)
    fenced, kept = False, []
    for ln in src.split('\n'):
        if ln.strip().startswith('```'):
            fenced = not fenced
        kept.append(ln if fenced or captions_lib.image_line(ln) else ''.join(                 # nor inside `inline code`
            p if p.startswith('`') and p.endswith('`') and len(p) > 1 else glossary_lib.latex_text(captions_lib._REF.sub(lambda m: captions_lib.ref_latex(m.group(1), by_label), p), gloss_by_id, _le)
            for p in re.split(r'(`[^`\n]*`)', ln)))
    src = '\n'.join(kept)

    lines = src.split('\n')
    out   = []
    in_table = False
    table_rows = []

    def flush_table():
        nonlocal in_table, table_rows
        if not table_rows:
            in_table = False; return
        # Find separator row (--|--|--)
        header = table_rows[0] if table_rows else []
        data   = [r for r in table_rows[1:] if not all(c.strip().replace('-','') == '' for c in r)]
        ncols  = max(len(header), max((len(r) for r in data), default=0))
        sep    = 'l' * ncols
        hcells = ' & '.join(_le(c) for c in header) + r' \\'
        rows   = '\n'.join(' & '.join(_le(c) for c in row) + r' \\' for row in data)
        out.append(f'\\begin{{tabular}}{{@{{}}{sep}@{{}}}}\n\\toprule\n{hcells}\n\\midrule\n{rows}\n\\bottomrule\n\\end{{tabular}}\n')
        in_table = False; table_rows.clear()

    in_fence = False                                   # inside a code block (```): an image there is text, as on the page
    for line in lines:
        if line.strip().startswith('```'):
            in_fence = not in_fence
        # Table row
        if line.strip().startswith('|'):
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            # Skip separator rows
            if not all(c.replace('-','').replace(':','').strip() == '' for c in cells):
                if not in_table: in_table = True
                table_rows.append(cells)
            continue
        else:
            if in_table: flush_table()

        # ATX headings
        m = re.match(r'^(#{1,4})\s+(.*)', line)
        if m:
            depth = len(m.group(1))
            title = _apply_inline(_TYPED_NUMBER.sub('', m.group(2), count=1))     # LaTeX numbers the sections itself
            cmd   = {1:'section',2:'section',3:'subsection',4:'subsubsection'}[depth]
            out.append(f'\\{cmd}{{{title}}}'); continue

        # Horizontal rule
        if re.match(r'^---+$', line.strip()):
            out.append(r'\medskip\noindent\rule{\linewidth}{0.4pt}\medskip'); continue

        # Blank line
        if not line.strip():
            out.append(''); continue

        # An image alone on a line: a figure, its caption below (LaTeX numbers it)
        img = None if in_fence else captions_lib.image_line(line)
        if img:
            out.append(captions_lib.figure_latex(img[0], img[1], lambda t: captions_lib.latex_text(t, by_label, _le), img[2])); continue

        # Already a LaTeX block (shortcode output)
        if line.strip().startswith('\\begin{') or line.strip().startswith('\\end{'):
            out.append(line); continue

        # Normal prose line
        out.append(_apply_inline(line))

    if in_table: flush_table()

    # Merge consecutive prose lines into paragraphs
    result = '\n'.join(out)
    result = re.sub(r'\n{3,}', '\n\n', result)
    return phono.put_back(result, phono_blocks, PROJECT['languages'], 'latex', render_text=lambda t: captions_lib.latex_text(t, by_label, _le))

def _apply_inline(text):
    """Apply inline Markdown formatting and escape for LaTeX. A {{note: …}} is a footnote."""
    notes, out, i = [], '', 0
    for m in re.finditer(r'\{\{\s*note\s*:', text):
        if m.start() < i:
            continue
        depth, j = 2, m.end()                                  # the note ends at the }} that closes its {{ (braces of LaTeX commands inside it balance)
        while j < len(text) and depth:
            depth += {'{': 1, '}': -1}.get(text[j], 0)
            j += 1
        if depth:
            continue
        notes.append(_apply_inline(text[m.end():j - 2].strip()))
        out += text[i:m.start()] + f'\x00{len(notes) - 1}\x00'
        i = j
    text = out + text[i:]
    return re.sub('\x00(\\d+)\x00', lambda m: '\\footnote{' + notes[int(m.group(1))] + '}', _apply_inline_plain(text))

def _apply_inline_plain(text):
    # Bold before italic to handle **...**
    text = re.sub(r'\*\*(.+?)\*\*', lambda m: f'\\textbf{{{_le(m.group(1))}}}', text)
    text = re.sub(r'\*(.+?)\*',     lambda m: f'\\textit{{{_le(m.group(1))}}}', text)
    text = re.sub(r'`(.+?)`',       lambda m: f'\\texttt{{{_le(m.group(1))}}}', text)
    # Escape remaining plain text (not already inside \command{})
    # Simple heuristic: escape & % $ # _ outside braces — already done by _le above
    # for the portions not inside LaTeX commands. For inline-converted text we just
    # escape the literal parts between commands.
    return text

_LATEX_DOC = r"""% !TEX program = xelatex
% Compile with XeLaTeX (or LuaLaTeX): the IPA and the fonts need it. Overleaf: Menu > Compiler. Command line: xelatex grammar.tex (twice).
\documentclass[12pt, a4paper]{{article}}
\usepackage{{iftex}}
\ifPDFTeX\PackageError{{grammar}}{{This file must be compiled with XeLaTeX or LuaLaTeX, not with pdfLaTeX}}{{Choose XeLaTeX as the engine (Overleaf: Menu > Compiler; TeXstudio: Options > Configure > Build) or run: xelatex grammar.tex}}\fi
\usepackage{{fontspec}}
{latex_fonts}
\usepackage{{newunicodechar}}
{latex_ipachars}
\usepackage{{gb4e}}\noautomath
\usepackage{{booktabs}}
\usepackage{{hyperref}}
\usepackage{{xcolor}}
\usepackage{{graphicx}}
\usepackage[export]{{adjustbox}}
{latex_captions}
{latex_captionfont}
{latex_colors}
\title{{{latex_title}\\
\large {latex_subtitle}}}
\author{{{latex_author}}}
\date{{\today}}
\begin{{document}}
\maketitle
\tableofcontents
{latex_lists}\newpage

{body}

\end{{document}}
"""

# The fonts of the export, by role. A project can choose them in project.json ("latex": {"fonts": {"body": "...", "headings": "...", "captions": "...",
# "ipa": "..."}}); a font that is not installed on the machine that compiles falls back to Latin Modern, so that the document always compiles.
_LATEX_FONT_ROLES = {'body': 'Latin Modern Roman', 'headings': None, 'captions': None, 'ipa': 'Charis SIL'}
_LATEX_FONT_FALLBACK = 'Latin Modern Roman'

def _font_name(v):
    v = str(v or '').strip()
    return v if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}", v) else ''             # a font name, nothing that could carry LaTeX

def _latex_fonts(settings):
    """The preamble lines that set the fonts of the roles: main text, headings, captions and IPA (\\ipafont, also used in the charts)."""
    f = (settings or {}).get('fonts') if isinstance(settings, dict) else None
    f = f if isinstance(f, dict) else {}
    pick = {role: _font_name(f.get(role)) or default for role, default in _LATEX_FONT_ROLES.items()}
    fb = _LATEX_FONT_FALLBACK
    ex = lambda name, then: '\\IfFontExistsTF{%s}{%s}{%s}' % (name, then % name, then % fb)
    # the IPA font: the one asked for, then the usual ones that have the IPA, then Latin Modern (which has not: the compilation says so)
    chain = [n for n in dict.fromkeys([pick['ipa'], 'Charis SIL', 'Gentium Plus', 'Doulos SIL', 'DejaVu Serif']) if n]
    ipa = ('\\PackageWarningNoLine{grammar}{No font with the IPA was found (Charis SIL is recommended): the IPA letters will be missing}'
           '\\newfontfamily\\ipafont{%s}' % fb)
    for n in reversed(chain):
        ipa = '\\IfFontExistsTF{%s}{\\newfontfamily\\ipafont{%s}}{%s}' % (n, n, ipa)
    lines = [ex(pick['body'], '\\setmainfont{%s}'), ipa]
    if pick['headings']:
        lines += [ex(pick['headings'], '\\newfontfamily\\headingfont{%s}'), '\\usepackage{titlesec}',
                  '\\titleformat{\\section}{\\headingfont\\Large\\bfseries}{\\thesection}{1em}{}',
                  '\\titleformat{\\subsection}{\\headingfont\\large\\bfseries}{\\thesubsection}{1em}{}',
                  '\\titleformat{\\subsubsection}{\\headingfont\\normalsize\\bfseries}{\\thesubsubsection}{1em}{}']
    if pick['captions']:
        lines += [ex(pick['captions'], '\\newfontfamily\\dbtcaptionfont{%s}')]
    return '\n'.join(lines)

def _latex_caption_font(settings):
    """Once the caption package is loaded: the captions in their font, if the project chose one."""
    f = (settings or {}).get('fonts') if isinstance(settings, dict) else None
    return '\\DeclareCaptionFont{dbtcap}{\\dbtcaptionfont}\\captionsetup{font={small,dbtcap}}' if isinstance(f, dict) and _font_name(f.get('captions')) else ''

_IPA_CHARS = re.compile('[\u0250-\u02FF\u1D00-\u1DBF\u207F\u00E6\u00F0\u00F8\u0153\u014B\u03B2\u03B8\u03C7]')

def _latex_ipa_chars(text):
    """For each IPA letter that occurs in the document, a line that sets it in the IPA font wherever it appears (the same letters as on the site;
    the combining marks and the ordinary letters are left to the text font)."""
    return '\n'.join('\\newunicodechar{%s}{{\\ipafont\\char"%04X }}' % (ch, ord(ch)) for ch in sorted(set(_IPA_CHARS.findall(text))))

@app.route('/api/grammar/export/latex')
def export_grammar_latex():
    """Render all grammar sections as a single downloadable .tex file."""
    sections_latex, cited = [], set()
    for fname in sorted(os.listdir(GRAMMAR_FOLDER)):
        if not fname.endswith('.md'):
            continue
        path = os.path.join(GRAMMAR_FOLDER, fname)
        with open(path, encoding='utf-8') as f:
            source = f.read()
        try:
            sections_latex.append(_md_to_latex_body(source, cited))
        except Exception as e:
            sections_latex.append(f'% ERROR in {fname}: {e}')

    body = '\n\n'.join(sections_latex)
    used = [r for r in _refs_load() if r['id'] in cited]                      # the works cited in the grammar
    if used:
        body += ('\n\n\\section*{References}\\addcontentsline{toc}{section}{References}\n'
                 + refs_lib.latex_list(used, _le, refs_lib.Context(_refs_load())))
    lx   = PROJECT['latex']
    latex_lists = ('\\listoftables\n' if '\\begin{table}' in body else '') + ('\\listoffigures\n' if '\\begin{figure}' in body else '')
    tex  = _LATEX_DOC.format(body=body, latex_lists=latex_lists, latex_title=lx.get('title', 'Comparative Grammar'),
                             latex_fonts=_latex_fonts(lx), latex_captionfont=_latex_caption_font(lx), latex_ipachars=_latex_ipa_chars(body),
                             latex_subtitle=lx.get('subtitle', ''), latex_author=lx.get('author', ''),
                             latex_captions=captions_lib.latex_setup(PROJECT['captions']),
                             latex_colors='\n'.join(
                                 '\\definecolor{%sColor}{HTML}{%s}' % (re.sub('[^A-Za-z]', '', l['name']) or l['code'].upper(),
                                                                       _colors_current()[l['code']].lstrip('#'))
                                 for l in _LANGS))

    from flask import Response
    return Response(
        tex,
        mimetype='text/plain; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="grammar.tex"'}
    )

# ── List available sections ───────────────────────────────────

@app.route('/api/grammar')
def list_sections():
    sections = []
    for fname in sorted(os.listdir(GRAMMAR_FOLDER)):
        if fname.endswith('.md'):
            sections.append({'id': fname[:-3]})
    return jsonify({'sections': sections})


# ── Transcription helpers ─────────────────────────────────────

# xml:lang="en" uses the XML namespace
_XMLLANG = '{http://www.w3.org/XML/1998/namespace}lang'
# Parse without downloading DTD (Pangloss DTD referenced in files)
_XML_PARSER = etree.XMLParser(load_dtd=False, no_network=True, resolve_entities=False)

def _tx_index():
    if os.path.exists(TRANSCRIPTIONS_INDEX):
        with open(TRANSCRIPTIONS_INDEX, encoding='utf-8') as f:
            return json.load(f)
    return {}

def _tx_path(text_key):
    idx = _tx_index()
    fn  = idx.get(text_key)
    if not fn:
        return None
    p = os.path.join(TRANSCRIPTIONS_FOLDER, fn)
    return p if os.path.exists(p) else None

def _gloss_path(text_key):
    safe = re.sub(r'[^a-zA-Z0-9_-]', '_', text_key)
    return os.path.join(GLOSSES_FOLDER, f'{safe}.json')

_TRANSL_PREFS = ('en', 'fr', 'it', 'de', 'es', 'nl')

def _best_transl(el):
    """Return (text, lang_code) of the most preferred translation on an element."""
    found = {}
    for t in el.findall('TRANSL'):
        lv  = t.get(_XMLLANG, '') or t.get('xml:lang', '')
        txt = (t.text or '').strip()
        if txt:
            found[lv] = txt
    for pref in _TRANSL_PREFS:
        if pref in found:
            return found[pref], pref
    # Fallback: any available
    for lv, txt in found.items():
        return txt, lv
    return '', ''

def _extract_words(s_el):
    """
    Extract word-aligned gloss from <W><M> elements.
    Returns a list of {'form': str, 'gloss': str} — one entry per <W>.
    Returns [] if no W elements or none have M children with content.
    """
    words = []
    for w in s_el.findall('W'):
        morphs_form  = []
        morphs_gloss = []
        for m in w.findall('M'):
            mf = (m.findtext('FORM')  or '').strip()
            mg = (m.findtext('TRANSL') or '').strip()
            if mf:
                morphs_form.append(mf)
            if mg:
                morphs_gloss.append(mg)
        if morphs_form:
            words.append({
                'form':  '-'.join(morphs_form),
                'gloss': '-'.join(morphs_gloss) if morphs_gloss else '',
            })
    return words

def _parse_tx(path):
    xml  = etree.parse(path, _XML_PARSER)
    root = xml.getroot()
    lang_code = (root.get(_XMLLANG) or root.get('xml:lang', '')).strip()
    text_id   = root.get('id', '')

    # Titles — prefer English, fall back to French or first available
    titles = {}
    for t in root.findall('HEADER/TITLE'):
        lv = (t.get(_XMLLANG) or t.get('xml:lang', '')).strip()
        if t.text: titles[lv] = t.text.strip()
    title = titles.get('en') or titles.get('fr') or next(iter(titles.values()), '')

    # Sentences
    sentences = []
    for s in root.findall('S'):
        sid  = s.get('id', '')
        form = (s.findtext('FORM') or '').strip()
        if not form:
            continue
        transl, transl_lang = _best_transl(s)
        audio_el = s.find('AUDIO')
        audio    = {'start': audio_el.get('start', ''),
                    'end':   audio_el.get('end', '')} if audio_el is not None else None
        words     = _extract_words(s)
        has_gloss = bool(words and any(w['gloss'] for w in words))
        sentences.append({
            'id': sid, 'form': form,
            'transl': transl, 'transl_lang': transl_lang,
            'audio': audio,
            'words': words,          # word-aligned gloss from W/M
            'has_gloss': has_gloss,  # True = gloss already in XML
        })

    return {
        'id': text_id, 'lang': lang_code,
        'title': title,
        'sentences': sentences,
    }

# ── Transcription API routes ──────────────────────────────────

@app.route('/api/transcriptions/list')
def tx_list():
    """Return metadata for every XML in transcribed_narratives/ — drives the recordings tab."""
    items = []
    for fn in sorted(os.listdir(TRANSCRIPTIONS_FOLDER)):
        if not fn.endswith('.xml'):
            continue
        path = os.path.join(TRANSCRIPTIONS_FOLDER, fn)
        if _is_examples_file(path):          # examples from papers, not a recording
            continue
        try:
            xml  = etree.parse(path, _XML_PARSER)
            root = xml.getroot()
            lang = (root.get(_XMLLANG) or root.get('xml:lang', '')).strip()
            tx_id = root.get('id', fn[:-4])
            titles = {}
            for t in root.findall('HEADER/TITLE'):
                lv = (t.get(_XMLLANG) or t.get('xml:lang', '')).strip()
                if t.text: titles[lv] = t.text.strip()
            title = (titles.get('en') or titles.get('fr')
                     or next(iter(titles.values()), fn[:-4]))
            items.append({
                'filename': fn,
                'id': tx_id,
                'lang': lang,
                'title': title,
                'n_sentences': len(root.findall('S')),
            })
        except Exception:
            continue
    return jsonify({'transcriptions': items})

@app.route('/api/transcription/<string:text_key>')
def get_transcription(text_key):
    # text_key is the XML filename (e.g. crdo-WWO_FARFADETS.xml)
    path = os.path.join(TRANSCRIPTIONS_FOLDER, text_key)
    if not os.path.exists(path):
        return jsonify({'error': 'Transcription not found'}), 404
    try:
        data = _parse_tx(path)
    except Exception as e:
        return jsonify({'error': str(e)}), 500
    return jsonify(data)

@app.route('/api/transcription/<string:text_key>/glosses', methods=['GET'])
def get_glosses(text_key):
    # text_key is the XML filename; gloss stored by sanitised filename key
    return jsonify(_load_stored_glosses(text_key))

@app.route('/api/transcription/<string:text_key>/glosses', methods=['POST'])
def save_gloss(text_key):
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    data    = request.get_json(silent=True) or {}
    sent_id = data.get('sentence_id', '')
    gloss   = data.get('gloss', '')
    if not sent_id:
        return jsonify({'error': 'No sentence_id'}), 400
    _store_gloss(text_key, sent_id, gloss)
    return jsonify({'ok': True})

@app.route('/api/upload/transcription', methods=['POST'])
def upload_transcription():
    """Save a transcription XML to transcribed_narratives/.
    The title and language are read from the XML itself — no manual linking needed."""
    if not session.get('author'):
        return jsonify({'error': 'Unauthorized'}), 401
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'No file provided'}), 400
    try:
        etree.parse(f, _XML_PARSER)
    except etree.XMLSyntaxError as e:
        return jsonify({'error': f'Invalid XML: {e}'}), 400
    f.seek(0)
    safe_fn = re.sub(r'[^a-zA-Z0-9._-]', '_', f.filename or 'transcription.xml')
    f.save(os.path.join(TRANSCRIPTIONS_FOLDER, safe_fn))
    return jsonify({'ok': True, 'filename': safe_fn})

# ── Static file serving ───────────────────────────────────────

# ── Home page and "about" page: the layout is code, the content is the project's ──────────────
# project/pages/home.json and about.json hold the prose, as lists of paragraphs written in inline HTML
# (<strong>, <em>, links). {languages.count} and {languages.list} stand for the number of the project's languages
# in words and for the list of their names. A page whose file is missing is simply left out.
def _load_page(name):
    try:
        with open(os.path.join(PROJECT['files']['pagesDir'], name + '.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None

HOME, ABOUT = _load_page('home'), _load_page('about')

_NUMBER_WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
                 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen', 'twenty']

def _prose(s):
    names = [_esc(l['name']) for l in _LANGS]
    n = len(names)
    if n == 1:
        lst = f'<strong>{names[0]}</strong>'
    elif n == 2:
        lst = f'<strong>{names[0]}</strong> and <strong>{names[1]}</strong>'
    else:
        lst = f"<strong>{', '.join(names[:-1])}</strong>, and <strong>{names[-1]}</strong>"
    return (str(s).replace('{languages.count}', _NUMBER_WORDS[n] if n < len(_NUMBER_WORDS) else str(n))
                  .replace('{languages.list}', lst).replace('{n}', str(n)))

def _anchor(l):
    from urllib.parse import quote
    return re.sub(r'[^a-z0-9]+', '-', l['name'].lower()).strip('-') or l['code']

_DEFAULT_CARDS = {
    'grammar': 'A systematic comparative description of grammatical structures. Every claim is illustrated with interlinear glossed examples; every morpheme links to the dictionary.',
    'texts': 'A curated index of natural language texts, each linking to its archived item.',
    'dictionary': 'A comparative lexicon giving each form in every language, with part of speech, semantic gloss, usage notes, and bidirectional links to the glossed grammatical examples.',
}

_MORE_LINK_STYLE = """
        display:inline-block; margin-top:1.2rem;
        font-family:'DejaVu Serif',serif; font-size:0.9rem; font-weight:600;
        letter-spacing:0.02em; color:#7fb2e0; text-decoration:none;
        border:1px solid rgba(127,178,224,0.5); border-radius:3px;
        padding:5px 18px 6px; transition:background 0.15s, color 0.15s;
      """

def _block_home_langstrip():
    from urllib.parse import quote
    cells = []
    for l in _LANGS:
        href = f"#{_anchor(l)}" if ABOUT else f"dictionary.html?lang={quote(l['name'])}"
        cells.append(f'  <a class="lang-cell" href="{_esc(href)}" style="text-decoration:none;">\n'
                     f'    <span class="ldot" style="background:var(--c-{l["code"]});"></span>\n'
                     f'    <span class="lname">{_esc(l["name"])}</span>\n  </a>')
    return '\n'.join(cells)

def _block_home_map():
    m = (HOME or {}).get('map')
    if not m:
        return ''
    paras = ''.join(f'      <p class="map-desc">\n        {_prose(p)}\n      </p>\n' for p in m.get('text', []))
    credit = f'      <p class="map-credit">{m["credit"]}</p>\n' if m.get('credit') else ''
    more = (f'      <a href="about.html" style="{_MORE_LINK_STYLE}" onmouseover="this.style.background=\'rgba(201,164,88,0.12)\'"\n'
            f'         onmouseout="this.style.background=\'\'"\n      >{m.get("moreLabel", "More →")}</a>\n') if ABOUT else ''
    img = (f'    <div class="map-img-wrap">\n      <img src="{_esc(m["image"])}" alt="{_esc(m.get("imageAlt", ""))}" class="map-img">\n    </div>\n'
           ) if m.get('image') else ''
    return ('<section class="map-section">\n  <div class="map-inner">\n    <div class="map-text">\n'
            f'      <h2 class="map-title">{m.get("title", "")}</h2>\n{paras}{credit}{more}    </div>\n{img}  </div>\n</section>')

def _lang_section_html(l):
    from urllib.parse import quote
    c = (ABOUT or {}).get('languages', {}).get(l['code'], {})
    badge = f' <span class="speaker-badge">{c["badge"]}</span>' if c.get('badge') else ''
    meta = ''.join(f'        <span>{x}</span>\n' for x in c.get('meta', []))
    meta = f'      <div class="lang-meta">\n{meta}      </div>\n' if meta else ''
    paras = ''.join(f'      <p>{_prose(p)}</p>\n' for p in c.get('text', []))
    st = f'style="color:var(--c-{l["code"]});"'
    return (f'    <div class="lang-section" id="{_anchor(l)}">\n'
            f'      <h3 style="color:var(--c-{l["code"]});">{_esc(l["name"])}{badge}</h3>\n{meta}{paras}'
            f'      <div class="lang-links">\n        <a class="lang-link" href="grammar.html" {st}>Grammar</a>\n'
            f'        <a class="lang-link" href="dictionary.html?lang={quote(l["name"])}" {st}>Dictionary</a>\n'
            f'        <a class="lang-link" href="texts.html" {st}>Texts</a>\n      </div>\n    </div>\n')

def _block_about_sections():
    out = []
    for s in (ABOUT or {}).get('sections', []):
        out.append(f'    <h2 id="{_esc(s["id"])}">{s["title"]}</h2>\n\n')
        ib = ABOUT.get('infobox')
        if s.get('infobox') and ib:
            rows = ''.join(f'        <tr><td>{a}</td><td>{b}</td></tr>\n' for a, b in ib.get('rows', []))
            out.append(f'    <div class="infobox">\n      <table>\n        <caption>{ib.get("caption", "")}</caption>\n{rows}      </table>\n    </div>\n\n')
        for p in s.get('text', []):
            out.append(f'    <p>{_prose(p)}</p>\n\n')
        if s.get('languageSections'):
            out.extend(_lang_section_html(l) + '\n' for l in _LANGS)
    return ''.join(out)

def _block_about_toc():
    out = []
    for s in (ABOUT or {}).get('sections', []):
        out.append(f'      <li><a href="#{_esc(s["id"])}">{s.get("tocLabel", s["title"])}</a></li>\n')
        if s.get('languageSections'):
            out.extend(f'      <li class="sub"><a href="#{_anchor(l)}">{_esc(l["name"])}</a></li>\n' for l in _LANGS)
    return ''.join(out)

def _block_about_shell():
    """The second part of the home page: the whole about page (contents on the left, the text with a section for each language on the right).
    A project without an about page shows its map section instead (if it has one)."""
    if not ABOUT:
        return _block_home_map()
    ab = ABOUT
    side = (f'<div class="sidebar-map">\n      <img src="{_esc(ab["sidebarImage"])}" alt="{_esc(ab.get("sidebarImageAlt", ""))}">\n    </div>'
            if ab.get('sidebarImage') else '')
    return ('<div class="about-shell" id="about">\n  <aside class="about-sidebar">\n    <span class="sidebar-label">On this page</span>\n'
            f'    <ul class="about-toc" id="about-toc">\n{_block_about_toc()}    </ul>\n    {side}\n  </aside>\n  <main class="about-main">\n'
            f'    <div class="page-title">{ab.get("title", "")}</div>\n    <div class="page-subtitle">{ab.get("subtitle", "")}</div>\n\n'
            f'{_block_about_sections()}  </main>\n</div>')

def _page_blocks():
    """{{block:name}} in a page: HTML generated from the project's languages and page content."""
    h, ab = HOME or {}, ABOUT or {}
    cards = dict(_DEFAULT_CARDS, **(h.get('cards') or {}))
    intro = h.get('intro') or ['The {languages.count} languages documented here: {languages.list}.']
    footer = PROJECT['footer']
    return {
        'home.byline': h.get('byline', ''),
        'home.intro': '\n'.join(f'<p style="margin-top:1rem;">{_prose(p)}</p>' for p in intro),
        'home.card.grammar': _prose(cards['grammar']), 'home.card.texts': _prose(cards['texts']),
        'home.card.dictionary': _prose(cards['dictionary']),
        'home.langstrip': _block_home_langstrip(), 'home.map': _block_home_map(), 'about.shell': _block_about_shell(),
        'about.toc': _block_about_toc(), 'about.sections': _block_about_sections(),
        'about.sidebarmap': (f'<div class="sidebar-map">\n      <img src="{_esc(ab["sidebarImage"])}" alt="{_esc(ab.get("sidebarImageAlt", ""))}">\n    </div>'
                             if ab.get('sidebarImage') else ''),
        'footer': f'<footer>\n  {footer}\n</footer>' if footer else '',
    }

# ── The project's wording, and what the pages are told about it ──────────────
def _page_tokens():
    """{{project.name}} and the like, filled in when an HTML page is served."""
    n = len(PROJECT['languages'])
    t = {'project.name': PROJECT['name'], 'project.titleSuffix': PROJECT['titleSuffix'],
         'project.homeTitle': PROJECT['homeTitle'], 'project.orthographyName': _DEFAULT_CORR['name']}
    for k, v in PROJECT['nav'].items():
        t[f'project.nav.{k}'] = str(v).replace('{languages}', f"{n} Language{'s' if n != 1 else ''}").replace('{n}', str(n))
    t.setdefault('project.nav.references', 'References')
    t.setdefault('project.nav.glossary', 'Glossary')
    ab = ABOUT or {}
    t['project.about.tabTitle'] = ab.get('tabTitle', 'About')
    return t

def _serve_page(filename):
    with open(filename, encoding='utf-8') as f:
        text = f.read()
    for k, v in _page_blocks().items():
        text = text.replace('{{block:' + k + '}}', v)
    for k, v in _page_tokens().items():
        text = text.replace('{{' + k + '}}', _esc(v, quote=False))
    for k in ('title', 'subtitle'):                       # the about page's heading (HTML allowed)
        text = text.replace('{{project.about.' + k + '}}', (ABOUT or {}).get(k, ''))
    return Response(text, mimetype='text/html')

@app.route('/project.js')
def project_js():
    """What every page needs to know about the project: its name and its languages (with the colours currently in
    force). Loaded first, like /colors.js. The pages build their language lists from it."""
    colors = _colors_current()
    pub = {'id': PROJECT.get('id', ''), 'name': PROJECT['name'], 'headwordLanguage': PROJECT['headwordLanguage'],
           'recordings': PROJECT['recordings'], 'orthographyName': _DEFAULT_CORR['name'],
           'languages': [{'code': l['code'], 'name': l['name'], 'abbr': l['abbr'], 'color': colors[l['code']],
                          'aliases': l['aliases']} for l in _LANGS]}
    js = ('window.DBT_PROJECT=' + json.dumps(pub, ensure_ascii=False) + ';\n'
          '(function(P){var L=P.languages;window.DBT={project:P,langs:L,codes:L.map(function(l){return l.code}),'
          'names:L.map(function(l){return l.name}),byCode:{},byName:{},nameByCode:{},codeByName:{},abbrByName:{},abbrByCode:{},'
          'colorByName:{},colorByCode:{},nameFromFileCode:{},codeFromFileCode:{}};'
          'L.forEach(function(l){var D=window.DBT;D.byCode[l.code]=l;D.byName[l.name]=l;D.nameByCode[l.code]=l.name;D.codeByName[l.name]=l.code;'
          'D.abbrByName[l.name]=l.abbr;D.abbrByCode[l.code]=l.abbr;D.colorByName[l.name]=l.color;D.colorByCode[l.code]=l.color;'
          '[l.code].concat(l.aliases).forEach(function(c){D.nameFromFileCode[c]=l.name;D.codeFromFileCode[c]=l.code;});});'
          'if(L.length===1)document.documentElement.classList.add("one-language");})(window.DBT_PROJECT);\n')
    return Response(js, mimetype='application/javascript', headers={'Cache-Control': 'no-cache'})

# ── Static files: only the site's own pages and images, never code or data ────
_SITE_DIRS = ('pages', 'logos')                         # where the pages (with their CSS and JS) and the images live, served flat
_PUBLIC_EXT = {'.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.webp', '.woff', '.woff2', '.ttf'}
_FONT_FILE = re.compile(r'fonts/(?:[A-Za-z0-9][A-Za-z0-9._-]*\.woff2|OFL\.txt|DEJAVU-LICENSE\.txt)')   # no sub-folder, no other type

@app.route('/')
def index():
    return _serve_page(os.path.join(_SITE_DIRS[0], 'index.html'))


@app.route('/<path:filename>')
def static_files(filename):
    target = PROJECT['redirects'].get(filename)          # an old page name that now lives under another one
    if target:
        return redirect('/' + target, code=301)
    if filename == 'about.html':                        # the about page is now the second part of the home page
        if ABOUT is None:
            abort(404)
        return redirect('/index.html', code=301)       # (a link with a #language keeps its #language)
    if filename == 'setup.html':                        # reached only through /setup, and only before the setup
        abort(404)
    if filename.startswith('fonts/'):                    # the one folder that is served: the web fonts, and their license
        if not _FONT_FILE.fullmatch(filename):
            abort(404)
        return send_from_directory('fonts', filename[len('fonts/'):])
    # The site's own files: the pages with their stylesheets and scripts (pages/) and the images (logos/), asked for by their name alone,
    # as they have always been (/grammar.html, /style.css, /etymograph_icon.png). Only a public extension, and only from those two
    # folders: never source code (.py), data (.xml, .json, .md), the data folders (uploads, project, ...), hidden files.
    if '/' in filename or filename.startswith('.') or os.path.splitext(filename)[1].lower() not in _PUBLIC_EXT:
        abort(404)
    folder = next((d for d in _SITE_DIRS if os.path.isfile(os.path.join(d, filename))), None)
    if folder is None:
        abort(404)
    if filename.endswith('.html'):
        return _serve_page(os.path.join(folder, filename))
    return send_from_directory(folder, filename)


# ── First-run setup ────────────────────────────────────────────────────────────
# A new linguist starts here: no code to edit. The page asks for the project's name, its languages (or the small
# starter example) and the author's password, then writes project/project.json and restarts the server.
# It is protected by a one-time code printed in the server's console, so that nobody who reaches the site
# before its owner can take it over.
SETUP_CODE = None
if SETUP_MODE:
    import secrets as _secrets
    SETUP_CODE = _secrets.token_urlsafe(9)
    print("\n  ┌─────────────────────────────────────────────────────────────────────┐\n"
          "  │  This DBT has not been set up yet.                                  │\n"
          "  │  Open the site in your browser and fill in the setup page.          │\n"
          f"  │  Setup code (asked there):  {SETUP_CODE:<39}│\n"
          "  └─────────────────────────────────────────────────────────────────────┘\n", flush=True)

STARTER_DIR = 'starter'
_PALETTE = ['#2e5c8a', '#c07820', '#922810', '#267040', '#5c2878', '#0e7c86', '#a0407a', '#6b6b1a', '#b04a2a', '#3a5f3a']

@app.before_request
def _setup_gate():
    if not SETUP_MODE or request.path in ('/setup', '/api/setup'):
        return None
    if request.path.startswith('/api/'):
        return jsonify({'setup': True, 'error': 'This DBT has not been set up yet.'}), 503
    return redirect('/setup')

@app.route('/setup')
def setup_page():
    if not SETUP_MODE:
        abort(404)
    return send_from_directory('.', 'setup.html')

def _clean_setup(data):
    """Validate what the setup page sent. Returns (name, languages, mode, error)."""
    name = str(data.get('name') or '').strip()
    if not name or len(name) > 80:
        return None, None, None, 'Give the project a name (up to 80 characters).'
    mode = 'starter' if data.get('mode') == 'starter' else 'own'
    langs = []
    if mode == 'own':
        raw = data.get('languages')
        if not isinstance(raw, list) or not 1 <= len(raw) <= 40:
            return None, None, None, 'Add at least one language.'
        seen = set()
        for i, l in enumerate(raw, 1):
            lname = str(l.get('name') or '').strip()
            code = str(l.get('code') or '').strip().lower()
            abbr = str(l.get('abbr') or '').strip() or lname[:3]
            color = str(l.get('color') or '').strip().lower()
            if not lname:
                return None, None, None, f'Language {i} needs a name.'
            if not re.fullmatch(r'[a-z][a-z0-9_-]{0,11}', code):
                return None, None, None, f'The code of "{lname}" must be lower case letters and digits, starting with a letter (e.g. "mwo").'
            if code in seen:
                return None, None, None, f'The code "{code}" is used for two languages.'
            seen.add(code)
            if not re.fullmatch(r'#[0-9a-f]{6}', color):
                color = _PALETTE[(i - 1) % len(_PALETTE)]
            langs.append({'code': code, 'name': lname, 'abbr': abbr[:8], 'color': color, 'aliases': []})
    problem = security.validate_new_password(data.get('password'))
    if problem:
        return None, None, None, problem
    return name, langs, mode, None

def _restart_soon():
    """Restart the server so that it starts with the new project. Returns 'auto', or 'manual' when this
    server was not started with `python app.py` (a WSGI server: the owner restarts it)."""
    if __name__ != '__main__':
        return 'manual'
    import threading, time
    def go():
        time.sleep(1.2)
        if os.environ.get('WERKZEUG_RUN_MAIN') == 'true':      # the debug reloader restarts when a source file changes
            os.utime(os.path.abspath(sys.argv[0]), None)
        else:
            for fd in range(3, 256):                          # the listening socket must not survive the restart
                try:
                    os.set_inheritable(fd, False)
                except OSError:
                    pass
            os.execv(sys.executable, [sys.executable] + sys.argv)
    threading.Thread(target=go, daemon=True).start()
    return 'auto'

@app.route('/api/setup', methods=['POST'])
def api_setup():
    if not SETUP_MODE:
        abort(404)
    import hmac, shutil
    data = request.get_json(silent=True) or {}
    key = 'setup:' + (request.remote_addr or '?')
    refused = _too_many(key)
    if refused:
        return refused
    if not hmac.compare_digest(str(data.get('setupCode') or '').strip().encode(), SETUP_CODE.encode()):
        _LOGIN_LIMITER.fail(key)
        return jsonify({'ok': False, 'error': 'The setup code is not right. It is printed in the console of the server when it starts.'}), 403
    name, langs, mode, error = _clean_setup(data)
    if error:
        return jsonify({'ok': False, 'error': error}), 400
    try:
        slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-') or 'project'
        if mode == 'starter':
            with open(os.path.join(STARTER_DIR, 'project.json'), encoding='utf-8') as f:
                proj = json.load(f)
        else:
            proj = {'schema': 1, 'languages': langs, 'headwordLanguage': langs[0]['code'], 'recordings': {},
                    'nav': {'home': '', 'about': '', 'dictionary': 'Dictionary · {languages}', 'grammar': 'Grammar · {languages}', 'texts': 'Texts'},
                    'latex': {'title': f'Grammar of {name}', 'subtitle': '', 'author': ''}, 'footer': '', 'redirects': {}}
        proj.update({'id': slug, 'name': name, 'titleSuffix': name, 'homeTitle': f'Digital Boasian Trilogy: {name}'})
        if mode == 'starter':
            proj['latex']['title'] = f'Grammar of {name}'
        for d in ('grammar', 'texts', 'images', 'pages'):
            os.makedirs(os.path.join('project', d), exist_ok=True)
        with open(os.path.join('project', 'orthography.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '', 'longVowelDoubling': True, 'rows': [], 'previousDefaults': []}, f, indent=1)
        if mode == 'own':                                          # an empty dictionary, ready for the first entry
            src = ''.join(f'      <Langue rôle="source" code="{l["code"]}">{_esc(l["name"])}</Langue>\n' for l in langs)
            with open(os.path.join('project', 'dictionary.xml'), 'w', encoding='utf-8') as f:
                f.write('<?xml version="1.0" encoding="UTF-8"?>\n<RessourceLexicale>\n  <InformationsGlobales>\n'
                        f'    <Titre>{_esc(name)}</Titre>\n    <Auteurs></Auteurs>\n    <Langues>\n{src}'
                        '      <Langue rôle="cible" code="eng">English</Langue>\n    </Langues>\n  </InformationsGlobales>\n'
                        '  <Dictionnaire>\n  </Dictionnaire>\n</RessourceLexicale>\n')
        if mode == 'starter':
            shutil.copyfile(os.path.join(STARTER_DIR, 'dictionary.xml'), os.path.join('project', 'dictionary.xml'))
            for sub_dir in ('grammar', 'texts', 'pages'):
                for fn in os.listdir(os.path.join(STARTER_DIR, sub_dir)):
                    shutil.copyfile(os.path.join(STARTER_DIR, sub_dir, fn), os.path.join('project', sub_dir, fn))
            shutil.copyfile(os.path.join(STARTER_DIR, 'references.json'), os.path.join('project', 'references.json'))
        else:                                                      # an empty list of references, ready for the first one
            with open(os.path.join('project', 'references.json'), 'w', encoding='utf-8') as f:
                json.dump({'references': []}, f, indent=1)
        security.set_password(data['password'])
        with open(PROJECT_PATH, 'w', encoding='utf-8') as f:       # written last: it is what ends the setup
            json.dump(proj, f, ensure_ascii=False, indent=2)
    except Exception as e:
        return jsonify({'ok': False, 'error': f'Could not write the project: {e}'}), 500
    return jsonify({'ok': True, 'restart': _restart_soon()})

_auto_orthography()
_auto_ipa()
_propose_from_all_tables()                                  # the words of the comparative tables of the grammar that the dictionary lacks

if not SETUP_MODE and not security.password_configured():
    print("\n  !! No author password is set, so nobody can log in as the author.\n"
          "     Set one (it is stored hashed in instance/, never in the code):   python app.py --set-password\n")
elif security.password_source() == 'environment':
    print("  Author password: read from the AUTHOR_PASSWORD environment variable.")

# ── Dev entry point ───────────────────────────────────────────

if __name__ == '__main__':
    # PORT and DBT_DEBUG=0 let the test harness (tests/run_tests.py) start the site on a free port without the reloader
    port  = int(os.environ.get('PORT', 5000))
    debug = os.environ.get('DBT_DEBUG', '1') != '0'
    print(f"{PROJECT['name']} — starting on http://localhost:{port}")
    app.run(debug=debug, port=port, host='0.0.0.0')
