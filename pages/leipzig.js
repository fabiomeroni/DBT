/* The standard abbreviations of the Leipzig Glossing Rules (Appendix: List of Standard Abbreviations, pp. 8-10 of the Rules by
   Comrie, Haspelmath & Bickel; https://www.eva.mpg.de/lingua/resources/glossing-rules.php).
   Used by the glossing interface of the texts: type the beginning of an abbreviation (b) and it is offered (BEN Benefactive).
   [abbreviation, name]. Add a project's own abbreviations in the page's own legend, not here. */
window.DBT_LEIPZIG = [
  ["1", "First person"],
  ["2", "Second person"],
  ["3", "Third person"],
  ["A", "Agent-like argument of canonical transitive verb"],
  ["ABL", "Ablative"],
  ["ABS", "Absolutive"],
  ["ACC", "Accusative"],
  ["ADJ", "Adjective"],
  ["ADV", "Adverb(ial)"],
  ["AGR", "Agreement"],
  ["ALL", "Allative"],
  ["ANTIP", "Antipassive"],
  ["APPL", "Applicative"],
  ["ART", "Article"],
  ["AUX", "Auxiliary"],
  ["BEN", "Benefactive"],
  ["CAUS", "Causative"],
  ["CLF", "Classifier"],
  ["COM", "Comitative"],
  ["COMP", "Complementizer"],
  ["COMPL", "Completive"],
  ["COND", "Conditional"],
  ["COP", "Copula"],
  ["CVB", "Converb"],
  ["DAT", "Dative"],
  ["DECL", "Declarative"],
  ["DEF", "Definite"],
  ["DEM", "Demonstrative"],
  ["DET", "Determiner"],
  ["DIST", "Distal"],
  ["DISTR", "Distributive"],
  ["DU", "Dual"],
  ["DUR", "Durative"],
  ["ERG", "Ergative"],
  ["EXCL", "Exclusive"],
  ["F", "Feminine"],
  ["FOC", "Focus"],
  ["FUT", "Future"],
  ["GEN", "Genitive"],
  ["IMP", "Imperative"],
  ["INCL", "Inclusive"],
  ["IND", "Indicative"],
  ["INDF", "Indefinite"],
  ["INF", "Infinitive"],
  ["INS", "Instrumental"],
  ["INTR", "Intransitive"],
  ["IPFV", "Imperfective"],
  ["IRR", "Irrealis"],
  ["LOC", "Locative"],
  ["M", "Masculine"],
  ["N", "Neuter"],
  ["N-", "Non- (e.g. NSG nonsingular, NPST nonpast)"],
  ["NEG", "Negation, negative"],
  ["NMLZ", "Nominalizer/nominalization"],
  ["NOM", "Nominative"],
  ["OBJ", "Object"],
  ["OBL", "Oblique"],
  ["P", "Patient-like argument of canonical transitive verb"],
  ["PASS", "Passive"],
  ["PFV", "Perfective"],
  ["PL", "Plural"],
  ["POSS", "Possessive"],
  ["PRED", "Predicative"],
  ["PRF", "Perfect"],
  ["PRS", "Present"],
  ["PROG", "Progressive"],
  ["PROH", "Prohibitive"],
  ["PROX", "Proximal/proximate"],
  ["PST", "Past"],
  ["PTCP", "Participle"],
  ["PURP", "Purposive"],
  ["Q", "Question particle/marker"],
  ["QUOT", "Quotative"],
  ["RECP", "Reciprocal"],
  ["REFL", "Reflexive"],
  ["REL", "Relative"],
  ["RES", "Resultative"],
  ["S", "Single argument of canonical intransitive verb"],
  ["SBJ", "Subject"],
  ["SBJV", "Subjunctive"],
  ["SG", "Singular"],
  ["TOP", "Topic"],
  ["TR", "Transitive"],
  ["VOC", "Vocative"]
];
// The abbreviations to offer for what is typed in a gloss, at the caret: the segment between separators (. - = ~ : ; , ( ) < > or a space)
// that ends at the caret. Returns {start, end, items: [{abbr, name, value}]}: `value` is the whole gloss with the abbreviation put in place of the
// segment. A person with its number (1s -> 1SG, 3p -> 3PL) is offered too.
window.dbtLeipzigSuggest = function (value, caret, max) {
  const SEP = /[.\-=~:;,()<>\s\/]/;
  max = max || 10;
  value = String(value || ''); caret = caret == null ? value.length : caret;
  let s = caret; while (s > 0 && !SEP.test(value[s - 1])) s--;
  const q = value.slice(s, caret).toLowerCase();
  const out = { start: s, end: caret, items: [] };
  if (!q) return out;
  const L = window.DBT_LEIPZIG || [], seen = new Set();
  const put = (abbr, name) => { if (!seen.has(abbr)) { seen.add(abbr); out.items.push({ abbr, name, value: value.slice(0, s) + abbr + value.slice(caret) }); } };
  const m = /^([123])(.+)$/.exec(q);                                   // 1s, 2p, 3d, 1incl ...
  if (m) {
    const who = { 1: 'first', 2: 'second', 3: 'third' }[m[1]];
    for (const [a, n] of L) if (['SG', 'PL', 'DU', 'INCL', 'EXCL'].includes(a) && a.toLowerCase().startsWith(m[2])) put(m[1] + a, who + ' person ' + n.toLowerCase());
  }
  const exact = L.find(([a]) => a.toLowerCase() === q);
  if (exact) put(exact[0], exact[1]);
  for (const [a, n] of L) if (a.toLowerCase().startsWith(q)) put(a, n);
  for (const [a, n] of L) if (q.length > 1 && n.toLowerCase().split(/[\s\/(),-]+/).some(w => w.startsWith(q))) put(a, n);
  out.items = out.items.slice(0, max);
  return out;
};
window.dbtLeipzigInfo = function (abbr) {
  const hit = (window.DBT_LEIPZIG || []).find(([a]) => a === abbr);
  return hit ? { full: hit[1], desc: 'Standard abbreviation of the Leipzig Glossing Rules.' } : null;
};

// A gloss as HTML, with the conventions of the Leipzig Glossing Rules in small caps: every segment (between . - = ~ : ; , ( ) < > / or a space) written
// in capitals (3SG, PFV, NONDUM) is a grammatical label and is set in small caps; a word of the language's own meaning (know, go.down) is left as it is.
window.dbtGlossHTML = function (text) {
  const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  return String(text == null ? '' : text).split(/([.\-=~:;,()<>\/\s]+)/).map(seg =>
    /^[A-Z0-9\u2080-\u2089]+$/.test(seg) && /[A-Z]/.test(seg) ? '<span class="sc">' + esc(seg) + '</span>' : esc(seg)).join('');
};
