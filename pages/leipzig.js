/* The standard abbreviations of the Leipzig Glossing Rules (Appendix: List of Standard Abbreviations, pp. 8-10 of the Rules by
   Comrie, Haspelmath & Bickel; https://www.eva.mpg.de/lingua/resources/glossing-rules.php).
   Used by the glossing interface of the texts: type the beginning of an abbreviation (b) and it is offered (BEN Benefactive).
   [abbreviation, name]. Add a project's own abbreviations in the page's own legend, not here. */
window.DBT_LEIPZIG_ALL = [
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
// What is offered is the author's choice (Settings > Glossing abbreviations): the standard abbreviations he has not unticked, then his own.
window.DBT_LEIPZIG = window.DBT_LEIPZIG_ALL.slice();
window.DBT_LEIPZIG_CUSTOM = [];
window.dbtLeipzigApply = function (display) {
  const off = new Set((display && display.glossOff) || []);
  const own = ((display && display.glossCustom) || []).filter(c => c && c.abbr).map(c => [c.abbr, c.name || '']);
  window.DBT_LEIPZIG_CUSTOM = own;
  const ownSet = new Set(own.map(c => c[0]));
  window.DBT_LEIPZIG = window.DBT_LEIPZIG_ALL.filter(([a]) => !off.has(a) && !ownSet.has(a)).concat(own);
};
window.dbtLeipzigLoad = function () {
  return fetch('/api/dictionary/display').then(r => r.ok ? r.json() : null).then(d => { if (d) window.dbtLeipzigApply(d); }).catch(() => {});
};
window.dbtLeipzigLoad();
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
// The abbreviations with the wording this project gives them (and more besides the standard ones: DBT-specific).
window.DBT_ABBR_LEGEND = {
  // Person
  '1SG':  {full:'1st person singular',      desc:'The speaker alone.'},
  '2SG':  {full:'2nd person singular',      desc:'The addressee alone.'},
  '3SG':  {full:'3rd person singular',      desc:'A third individual.'},
  '1PL':  {full:'1st person plural',        desc:'Speaker and others (inclusive or exclusive depending on the language).'},
  '2PL':  {full:'2nd person plural',        desc:'Multiple addressees.'},
  '3PL':  {full:'3rd person plural',        desc:'Third person, multiple referents.'},
  'INCL': {full:'Inclusive',                desc:'Includes the addressee in the reference group.'},
  'EXCL': {full:'Exclusive',                desc:'Excludes the addressee from the reference group.'},
  '1INCL':{full:'1st person inclusive',     desc:'Speaker + addressee (+ others).'},
  '1EXCL':{full:'1st person exclusive',     desc:'Speaker + others, not the addressee.'},
  // Number
  'SG':   {full:'Singular',                 desc:'Denotes a single entity.'},
  'PL':   {full:'Plural',                   desc:'Denotes more than one entity.'},
  'DU':   {full:'Dual',                     desc:'Denotes exactly two entities.'},
  'TRI':  {full:'Trial',                    desc:'Denotes exactly three entities (rare).'},
  // Tense/Aspect/Mood
  'IPFV': {full:'Imperfective',             desc:'Ongoing, repeated, or incomplete event.'},
  'PFV':  {full:'Perfective',               desc:'Completed, bounded event.'},
  'PRF':  {full:'Perfect',                  desc:'Resulting state relevant to the present.'},
  'IPRF': {full:'Imperfect',                desc:'Ongoing past situation.'},
  'STA':  {full:'Stative',                  desc:'Marks a state or property rather than an event or action.'},
  'STAT': {full:'Stative',                  desc:'Marks a state or property rather than an event or action.'},
  'IRR':  {full:'Irrealis',                 desc:'Non-actual, hypothetical, or future event.'},
  'REAL': {full:'Realis',                   desc:'Actual, observed event.'},
  'SBJV': {full:'Subjunctive',              desc:'Expresses wishes, hypotheticals, or subordinate moods.'},
  // Voice / valency
  'CAUS': {full:'Causative',                desc:'The subject causes another entity to perform the action.'},
  'PASS': {full:'Passive',                  desc:'The subject is the patient of the action.'},
  'REFL': {full:'Reflexive',                desc:'The subject acts on itself.'},
  'RECIP':{full:'Reciprocal',               desc:'Two subjects act on each other simultaneously.'},
  'APPL': {full:'Applicative',              desc:'Adds an extra argument to the verb.'},
  // Grammatical categories
  'NEG':  {full:'Negation',                 desc:'Marks negation of the predicate.'},
  'ART':  {full:'Article',                  desc:'Nominal article or determiner.'},
  'DET':  {full:'Determiner',               desc:'Nominal determiner.'},
  'POSS': {full:'Possessive',               desc:'Marks a possessive relationship.'},
  'GEN':  {full:'Genitive',                 desc:'Marks a genitive or possessive relation.'},
  'ACC':  {full:'Accusative',               desc:'Marks the direct object.'},
  'DAT':  {full:'Dative',                   desc:'Marks the indirect object or recipient.'},
  'LOC':  {full:'Locative',                 desc:'Marks location or place.'},
  'DIR':  {full:'Directional',              desc:'Marks direction of movement.'},
  'COM':  {full:'Comitative',               desc:'Marks accompaniment.'},
  'INS':  {full:'Instrumental',             desc:'Marks instrument or means.'},
  'ABL':  {full:'Ablative',                 desc:'Marks source or origin.'},
  'TOP':  {full:'Topic',                    desc:'Marks the topic of the sentence.'},
  'FOC':  {full:'Focus',                    desc:'Marks the focused constituent.'},
  'EMPH': {full:'Emphatic',                 desc:'Emphatic or contrastive marker.'},
  'Q':    {full:'Question marker',           desc:'Marks an interrogative sentence.'},
  'COP':  {full:'Copula',                   desc:'Links subject and predicate.'},
  'PREP': {full:'Preposition',              desc:'Spatial or relational preposition.'},
  'COMP': {full:'Complementizer',           desc:'Introduces a complement clause.'},
  'REL':  {full:'Relativizer',             desc:'Introduces a relative clause.'},
  'CONJ': {full:'Conjunction',              desc:'Coordinates clauses or phrases.'},
  'DEM':  {full:'Demonstrative',            desc:'Deictic pronoun or determiner.'},
  'PROX': {full:'Proximal',                 desc:'Refers to something near the speaker.'},
  'DIST': {full:'Distal',                   desc:'Refers to something far from the speaker.'},
  'PRO':  {full:'Pronoun',                  desc:'Personal pronoun.'},
  // DBT / Oceanic specific
  'NONDUM\u2081': {full:'Pre-verbal negator (NONDUM)', desc:'First element of the discontinuous negation construction. Occupies pre-verbal position.'},
  'NONDUM\u2082': {full:'Post-verbal negator (NONDUM)',desc:'Second element of the discontinuous negation construction. Follows the verbal complex.'},
  'NONDUM':{full:'Negator (nondum-type)',    desc:'Element of the discontinuous negation construction. Semantically related to Latin nondum "not yet".'},
  'POSS:1INCL.PL': {full:'1st person inclusive plural possessive', desc:'Possessive clitic or suffix marking the 1st person inclusive plural possessor.'},
};
window.dbtLeipzigInfo = function (abbr) {
  if (window.DBT_ABBR_LEGEND && window.DBT_ABBR_LEGEND[abbr] && !(window.DBT_LEIPZIG_CUSTOM || []).some(([a]) => a === abbr)) return window.DBT_ABBR_LEGEND[abbr];
  const own = (window.DBT_LEIPZIG_CUSTOM || []).find(([a]) => a === abbr);
  if (own) return { full: own[1] || abbr, desc: "Abbreviation added by the project's author." };
  const hit = window.DBT_LEIPZIG_ALL.find(([a]) => a === abbr);        // a standard abbreviation keeps its explanation even when unticked
  return hit ? { full: hit[1], desc: 'Standard abbreviation of the Leipzig Glossing Rules.' } : null;
};

// A gloss as HTML, with the conventions of the Leipzig Glossing Rules in small caps: every segment (between . - = ~ : ; , ( ) < > / or a space) written
// in capitals (3SG, PFV, NONDUM) is a grammatical label and is set in small caps; a word of the language's own meaning (know, go.down) is left as it is.
window.dbtGlossHTML = function (text) {
  const esc = t => String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  return String(text == null ? '' : text).split(/([.\-=~:;,()<>\/\s]+)/).map(seg =>
    /^[A-Z0-9\u2080-\u2089]+$/.test(seg) && /[A-Z]/.test(seg) ? '<span class="sc">' + esc(seg) + '</span>' : esc(seg)).join('');
};

// What every grammatical label of a gloss stands for. Each segment written in capitals (3SG, PFV, REDUP) gets {seg, full, desc}; `full` is null when
// the label is not defined anywhere yet. `extra(seg)` lets a page give its own definitions first. Person + number (1SG, 3PL, 1INCL) are understood
// even when not listed. Segments in lower case (the language's own meanings) are not labels and are left out.
window.dbtAbbrExplain = function (gloss, extra) {
  const out = [], seen = new Set();
  const PERSON = { 1: 'first person', 2: 'second person', 3: 'third person' };
  for (const seg of String(gloss || '').split(/[.\-=~:;,()<>\/\s]+/)) {
    if (!/^[A-Z0-9\u2080-\u2089]+$/.test(seg) || !/[A-Z0-9]/.test(seg) || seen.has(seg)) continue;
    seen.add(seg);
    const base = seg.replace(/[\u2080-\u2089]+$/, '');                 // NONDUM₁, NONDUM₂: the label is NONDUM
    let info = (extra && (extra(seg) || extra(base))) || window.dbtLeipzigInfo(seg) || window.dbtLeipzigInfo(base);
    if (!info) {
      const m = /^([123])([A-Z]+)$/.exec(seg), rest = m && window.dbtLeipzigInfo(m[2]);
      if (rest) info = { full: PERSON[m[1]] + ' ' + rest.full.toLowerCase(), desc: '' };
    }
    out.push({ seg, full: info ? info.full : null, desc: info ? info.desc : '' });
  }
  return out;
};

// ── Hovering a gloss, on the pages that show glossed examples (the grammar and the dictionary; the texts have their own tooltip) ──
// One listener for the whole page, so that examples drawn later are covered too. A lexical gloss shows its sense(s) first, then the
// word in each language; every label in capitals says what it stands for.
(function () {
  const SEL = 'td.cite-fn-gloss, td.cite-gloss-cell, td.ex-gloss';
  let byGloss = null, loading = null, tip = null, hideT = null;
  const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');
  function load() {
    if (loading) return loading;
    return loading = fetch('/api/dictionary/entries').then(r => r.ok ? r.json() : null).then(d => {
      byGloss = {};
      (Array.isArray(d) ? d : (d && d.entries) || []).forEach(e => {
        [e.gloss, ...(e.senses || []).map(s => s.gloss)].forEach(g => { if (g) byGloss[String(g).toLowerCase()] = e; });
      });
    }).catch(() => { byGloss = {}; });
  }
  const isLabel = s => /^[A-Z0-9\u2080-\u2089]+$/.test(s);
  function build(g) {
    const whole = byGloss[g.toLowerCase()];
    const rows = window.dbtAbbrExplain(g).filter(r => !whole || r.full);
    const lex = whole || g.split(/[.\-=~:;,()<>\/\s]+/).filter(s => s && !isLabel(s)).map(s => byGloss[s.toLowerCase()]).find(Boolean);
    if (!lex && !rows.length) return '';
    let h = '';
    const D = window.DBT || {};
    if (lex) {
      const sen = (lex.senses || []).length > 1 ? lex.senses.map(s => `${s.n}. ${s.gloss}`).join('   ') : (lex.gloss || lex.id);
      h += `<div style="font-size:1.05rem;">${esc(sen)}</div><div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;">` +
        (D.names || []).map(n => `<span style="font-family:'DejaVu Sans Mono',monospace;font-size:.7rem;background:rgba(255,255,255,.09);padding:1px 5px;">
          <b style="color:${(D.colorByName || {})[n] || '#ccc'};">${esc((D.abbrByName || {})[n] || n)}</b> ${esc((lex.forms || {})[(D.codeByName || {})[n]] || '—')}</span>`).join('') + '</div>';
    } else h += `<div style="font-size:1.05rem;">${esc(g)}</div>`;
    h += rows.map(r => `<div style="margin-top:4px;font-size:.86rem;color:#b5d2ec;"><b style="color:#e3f0fb;">${esc(r.seg)}</b> ${r.full ? esc(r.full) : '<i>not defined yet</i>'}</div>`).join('');
    return h;
  }
  document.addEventListener('mouseover', async e => {
    const el = e.target.closest && e.target.closest(SEL);
    if (!el || el.dataset.glossTip === 'off') return;
    const g = el.textContent.trim();
    if (!g || g === '\u2014' || !window.dbtAbbrExplain) return;
    clearTimeout(hideT);
    if (!byGloss) await load();
    if (!el.matches(':hover')) return;
    const h = build(g); if (!h) return;
    if (!tip) {
      tip = document.createElement('div'); tip.setAttribute('role', 'tooltip');
      tip.style.cssText = "position:absolute;z-index:99999;pointer-events:none;max-width:320px;background:#16314d;color:#e3f0fb;border-radius:5px;padding:9px 14px 10px;font-family:'DejaVu Serif',serif;font-size:.9rem;line-height:1.5;opacity:0;transition:opacity .08s;";
      document.body.appendChild(tip);
    }
    tip.innerHTML = h; tip.style.opacity = '1';
    const r = el.getBoundingClientRect(), th = tip.offsetHeight || 90, tw = tip.offsetWidth || 280;
    let left = Math.max(8, Math.min(r.left + r.width / 2 - 20, window.innerWidth - tw - 8));
    tip.style.left = (left + window.scrollX) + 'px';
    tip.style.top = ((r.top - th - 8 < 8) ? r.bottom + 8 : r.top - th - 8) + window.scrollY + 'px';
  });
  document.addEventListener('mouseout', e => {
    const el = e.target.closest && e.target.closest(SEL);
    if (el && tip) { clearTimeout(hideT); hideT = setTimeout(() => { tip.style.opacity = '0'; }, 80); }
  });
})();
