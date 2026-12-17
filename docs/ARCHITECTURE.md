# How the DBT is built

The DBT (Digital Boasian Trilogy) is a small website for one language, or a group of related languages: a comparative dictionary, a grammar, a corpus of texts with word-by-word glosses, a bibliography and a glossary. It is a Flask application with plain HTML pages and JavaScript. There is no database, no front-end framework and no build step.

The rule behind everything: **the code knows no language.** What belongs to one project lives in the `project/` folder and in its data files. To make a DBT for another language you change that folder, not the code.

## The pieces

```
app.py            the server: routes, the data files, the grammar renderer, the LaTeX export (the only file that starts the site)
dbt/              the engines, written without the web framework
  security.py       the author's password (stored as a hash), the key that signs login cookies, throttling of wrong guesses
  backup.py         the backup archive and the daily snapshots
  references.py     the bibliography: validation, APA 7 formatting, BibTeX / EndNote export, a / b letters
  glossary.py       the glossary entries (one Markdown file each) and {{glossary: …}} links
  captions.py       "Table 3 – …" and "Figure 2 – …" numbered through the whole grammar, and {{ref: label}}
  phonotable.py     phonological charts written in a grammar section (inventories, colours by language)
  soundcorr.py      tables of sound correspondences, and the derivation of a proto-form into a language
  cognates.py       suggestions: which dictionary entries could this word of a text be, by those correspondences
  concordance.py    searching the corpus, with the word in its context
  minpairs.py       minimal pairs among the words of the texts
  xmlimport.py      importing a dictionary from another XML format (LIFT and others), with a preview
  fnsplit.py        splitting one fieldnotes sentence into several
  glosses.py        the glosses of all the texts by form and by gloss, and changing one everywhere
web/              what the browser receives
  pages/            the HTML pages and the first-run setup page
  js/, css/         the scripts and the stylesheets
  fonts/, logos/    the fonts and the images
project/          everything specific to the project (see below)
starter/          the example a new project can start from
data/             what the server writes, never in git: uploads/ (settings saved from the browser, backups) and instance/ (the password hash and signing key)
docs/             this overview
tests/            the automatic tests
update.sh         brings the server up to date from GitHub without losing the author's edits
```

Every module in `dbt/` is written without the web framework: it is given plain data (dicts, lists, strings) and returns plain data. That is what lets each of them be tested on its own.

## The data

All of it is plain text in `project/`, easy to read and to keep in git:

| file or folder | holds |
|---|---|
| `project.json` | the project's name, its languages (code, name, abbreviation, colour, order), titles, LaTeX settings |
| `dictionary.xml` | the dictionary: entries, forms by language, senses, etymologies, examples |
| `fieldnotes.xml` and the texts folder | the corpus: sentences in each language, with words and glosses |
| `grammar/*.md` | the grammar, one Markdown file per section |
| `glossary/*.md` | the glossary, one file per concept |
| `references.json` | the bibliography |
| `orthography.json`, `seed-phonetic-forms.json` | how spelling maps to IPA |
| `abbreviations.json`, `parts-of-speech.json` | the project's own gloss abbreviations and its list of parts of speech |
| `images/`, `pages/` | pictures; the text of the home and about pages |

The author edits through the browser and the server writes these files. Settings that are about display (relation labels, the order of proto-languages, the parts-of-speech list) are saved in `data/uploads/dictionary_settings.json`. The password hash is in `data/instance/author.json`.

## The pages

`web/pages/` holds one HTML file per page (home, dictionary, grammar, texts and the transcription viewer, glossary, references, concordance, minimal pairs) with a shared `style.css` (in `web/css/`), and a few scripts they share (in `web/js/`): `editor.js` (the grammar's Markdown editor and its toolbar), `settings.js` (the Settings dialog), `leipzig.js` (gloss abbreviations and their tooltips), `phonotable.js` (the chart editor), `alignment.js` and `ttr.js`. A page loads, asks the server for JSON (`/api/...`), and builds its content in the browser. A visitor only reads; the author, once logged in, sees the editing tools.

## How the grammar becomes a page

1. A section is a Markdown file in `project/grammar/`.
2. The server converts it to HTML (`render_grammar`), then replaces the **shortcodes** the author wrote:
   - `{{cite: key | words=2-4 | translation=…}}` and `{{example: …}}` build interlinear examples from the corpus. A portion of a sentence gets a "!" beside its source.
   - `{{ref: label}}` links to a table or figure, `{{glossary: id}}` to a glossary entry, `{{source: key}}` to a reference, `{{note: …}}` makes a numbered margin note.
   - A `phonotable` block becomes a phonological chart, and a correspondences block becomes the table of sound changes.
3. The sections are numbered in order (tables, figures, examples) by passing each section how many came before it.
4. The **LaTeX export** follows the same route with its own converter (`_md_to_latex_body`), so what is in the page is in the PDF.

## How the dictionary works

Entries are elements of `dictionary.xml`; the page reads them, and the author's edits are written back to the same file. Entries are linked to the texts by form (a word of a text knows its entry) and to the grammar (a chip shows an entry's forms: every language for grammatical material, the cognates for lexical material, decided by the lexeme / grammeme kind of its part of speech). Etymologies carry proto-forms, which `soundcorr.py` and `cognates.py` use to suggest which entry a new word could be.

## Security in short

Visitors can read; only the author can write. The password is stored as a hash, login cookies are signed with a key that is not in the code, wrong guesses lock the author out for a while, and source and data files are not served. `security.py` holds all of this.

## The tests

`tests/run_tests.py` starts the site on a **private copy** of the repository with clean data, so your real data is never touched. Its suites cover: pixel-by-pixel screenshots of every page (`visual`), what the server answers (`api`), that the code knows no language and runs other projects with one, five or eight languages (`generality`), passwords and login (`security`), the first-run setup (`setup`), and each feature in a real browser (concordance, references, phonological charts, glossing, dictionary, captions and so on). The modules also have direct tests (`tests/test_*.py`) that run without a browser. Run a single suite with `python tests/run_tests.py --only phonotable`. After a change that is meant to alter how a page looks, the visual baselines are recorded again.

## Where to start reading

- To see **how a request is served**: the routes in `app.py` (search for `@app.route`).
- To see **how the grammar is built**: `render_grammar` in `app.py`, then `dbt/phonotable.py`, `dbt/soundcorr.py`, `dbt/captions.py`.
- To see **how the data is stored**: `project/README.md`, which describes each file.
- To see **how something is checked**: `tests/README.md`.
