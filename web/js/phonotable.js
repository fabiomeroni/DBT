// The Tables tab of the grammar editor (phonological charts and comparative tables)
const PhonoEditor = (() => {
  let DEFAULTS = null;
  const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const BLOCK = /^[ \t]*```[ \t]*phonotable[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*```[ \t]*\r?$/gm;
  const KIND_NAME = { consonants: 'consonant', vowels: 'vowel', lexical: 'comparative', correspondences: 'sound correspondences' };
  const CONTEXTS = [['', 'Always'], ['#_', 'Word-initially (#_)'], ['_#', 'Word-finally (_#)'], ['medial', 'Word-medially'], ['V_V', 'Between vowels (V_V)'], ['C_C', 'Between consonants (C_C)'], ['!_#', 'Not word-finally (!_#)'], ['!#_', 'Not word-initially (!#_)']];
  const EFFECTS = [['', 'No effect'], ['prev-long', 'Vowel before: long'], ['next-long', 'Vowel after: long'], ['other', 'Other…']];

  async function defaults() {
    if (!DEFAULTS) {
      const r = await fetch('/api/phonotable/defaults');
      if (!r.ok) throw new Error('HTTP ' + r.status);
      DEFAULTS = await r.json();
    }
    return DEFAULTS;
  }
  const OLD_SERVER = 'The page is newer than the application running on the server: update the files there (git pull), restart the application (python app.py, or the service that runs it), and reload this page.';
  // the charts that are in a text: [{start, end, raw, spec or null}]
  function blocksOf(text) {
    const out = [];
    for (const m of text.matchAll(BLOCK)) {
      let spec = null;
      try { spec = JSON.parse(m[1]); } catch (e) { /* shown as unreadable */ }
      out.push({ start: m.index, end: m.index + m[0].length, raw: m[1], spec });
    }
    return out;
  }
  const lowerSet = list => new Set(list.map(x => x.trim().toLowerCase()));

  async function mount(id) {
    const root = document.getElementById('pt-' + id), ta = document.getElementById('textarea-' + id);
    if (!root || !ta) return;
    let D;
    try { D = await defaults(); }
    catch (e) {                                           // never an empty pane: say what is wrong
      root.innerHTML = `<div class="pt-msg error" style="font-size:1rem;"><b>The phonological table tool could not start.</b> The server did not give the suggested rows and columns (${esc(e.message)}). ${OLD_SERVER}</div>
        <div class="pt-bar" style="margin-top:0.5rem;"><button type="button" class="pt-btn" data-retry>Try again</button></div>`;
      root.querySelector('[data-retry]').addEventListener('click', () => { DEFAULTS = null; mount(id); }, { once: true });
      return;
    }
    const langs = D.languages, several = langs.length > 1;
    const st = { index: null, spec: null, lang: langs[0].code, timer: null, run: 0 };

    // ── the list of the charts of this section ──
    function showList(message) {
      st.spec = null; st.index = null;
      const blocks = blocksOf(ta.value);
      root.innerHTML = `<p class="pt-help">Make a chart of the consonants or of the vowels, or a comparative table of words, without writing any markup: choose the rows and the columns, type the sounds or the words of ${several ? 'each language' : 'the language'}, and insert it into the text.</p>
        <h4>Charts in this section</h4>
        <div class="pt-bar" id="pt-list-${id}">${blocks.length ? blocks.map((b, i) => `<button type="button" class="pt-chip" data-act="edit" data-i="${i}">${b.spec && KIND_NAME[b.spec.kind] ? esc(b.spec.caption ?? b.spec.title ?? '') + ' <small>(' + KIND_NAME[b.spec.kind] + (b.spec.caption || b.spec.title ? '' : ', no caption') + (b.spec.label ? ' · ' + esc(b.spec.label) : '') + ')</small>' : 'unreadable chart (see the Text tab)'}</button>`).join('') : '<span class="pt-help" style="margin:0;">None yet.</span>'}</div>
        <h4>Make a new one</h4>
        <div class="pt-bar"><button type="button" class="pt-btn primary" data-act="new" data-kind="consonants">＋ Consonant chart</button><button type="button" class="pt-btn primary" data-act="new" data-kind="vowels">＋ Vowel chart</button><button type="button" class="pt-btn primary" data-act="new" data-kind="lexical" title="A table of words (the pronouns, the numerals…): the word of each language in each cell">＋ Comparative table of words</button><button type="button" class="pt-btn primary" data-act="new" data-kind="correspondences" title="What the sounds of a proto-language became in each language, and where">＋ Sound correspondences</button></div>
        <div class="pt-msg" id="pt-msg-${id}">${message ? esc(message) : ''}</div>`;
    }

    // ── the builder ──
    function openBuilder(spec, index) {
      st.spec = spec; st.index = index; st.lang = langs[0].code;
      if (spec.kind === 'correspondences') return openCorr(spec, index);
      const k = KIND_NAME[spec.kind], lex = spec.kind === 'lexical';
      root.innerHTML = `<div class="pt-bar" style="justify-content:space-between;"><strong>${index === null ? 'New' : 'Edit the'} ${k} chart</strong><button type="button" class="pt-btn" data-act="back">← Charts of this section</button></div>
        <h4>Caption</h4>
        <p class="pt-help">Shown above the chart as “${esc(D.captions.table)} 3${esc(D.captions.separator)}…”: you write only the text, the number is automatic and goes on through the whole grammar. Leave it empty for the number alone. Write <code>{language}</code> where the name of the language belongs: the site shows the names of the languages of the chart, and the PDF, Word and LaTeX exports print one table for each language (Table 1a, 1b…), each with its own name (without <code>{language}</code>, the name is added in parentheses).</p>
        <div class="pt-field"><input type="text" id="pt-caption-${id}" value="${esc(spec.caption)}" maxlength="400" aria-label="Caption of the chart"></div>
        <h4>Label</h4>
        <p class="pt-help">Optional. A short name (letters, digits, - and _) that lets the text refer to this table: <code>{{ref: name}}</code> becomes a link reading “${esc(D.captions.table)} 3”, always with the right number, in the grammar and in the dictionary.</p>
        <div class="pt-field"><input type="text" id="pt-label-${id}" value="${esc(spec.label || '')}" maxlength="40" aria-label="Label of the chart" autocomplete="off" spellcheck="false"></div>
        ${lex ? `<h4>Part of speech</h4>
        <p class="pt-help">Optional. The part of speech of the dictionary entries that the words are links to, as the dictionary writes it (<code>pro.</code> for pronouns): it tells <code>na</code>, the pronoun, from <code>na</code>, the article. The new entries proposed for the words that are not in the dictionary get it too.</p>
        <div class="pt-field"><input type="text" id="pt-pos-${id}" value="${esc(spec.pos || '')}" maxlength="30" aria-label="Part of speech of the entries" autocomplete="off" spellcheck="false" style="max-width:12rem;"></div>
        <h4>Etymologies</h4>
        <label class="pt-check"><input type="checkbox" id="pt-etym-${id}"${spec.etymology ? ' checked' : ''}> Show, first in each cell, the etymology (the proto-forms) that the dictionary gives for the entries the words are links to. The reader can hide it with a tick under the table; nothing is shown for words that have no entry or no etymology.</label>` : ''}
        <h4>Columns and rows</h4>
        <p class="pt-help">${lex ? 'Add the rows and the columns you need, with any names (for the personal pronouns: the rows 1 inclusive, 1 exclusive, 2, 3 and the columns singular, dual, trial, plural); rename, move (↑ ↓) or remove (✕) them as needed.' : 'Start from the suggested order and change what you need: rename, move (↑ ↓), remove (✕), or add rows and columns of your own, with any names.'}</p>
        <div class="pt-axes"><div class="pt-axis" data-axis="columns"></div><div class="pt-axis" data-axis="rows"></div></div>
        ${lex ? '' : '<div class="pt-bar" style="margin-top:0.4rem;"><button type="button" class="pt-btn" data-act="reset">↺ Suggested columns and rows</button></div>'}
        <h4>${lex ? (several ? 'Words of each language' : 'Words') : (several ? 'Inventory of each language' : 'Inventory')}</h4>
        <p class="pt-help">${lex ? `Choose a language and type its word in each cell, as it is written in the dictionary. A tilde separates a word from its variant (<code>ni ~ nē</code>); several different words in one cell are separated by a semicolon. Each word is a link to its entry of the dictionary, as <code>{{entry: ID}}</code> is: if the entry is not found from the word alone, add its identifier (<code>na@ID</code>). The table shows a word found in all the languages in black, and gives the others the tag of the language${several ? 's' : ''} that ha${several ? 've' : 's'} ${several ? 'them' : 'it'}. A word that the dictionary does not have is proposed to you in the dictionary page (“Proposed entries”) when you save the section.` : several ? 'Choose a language and type its sounds in the cells, separated by spaces (p b). The chart merges the languages: a sound found in only some of them is followed by a coloured <b>tag</b> with their abbreviations, and the background of each cell takes the colours of the languages involved; a sound found in all of them has no tag.' : 'Type the sounds in the cells, separated by spaces (p b).'}</p>
        ${several ? `<div class="pt-langs" id="pt-langs-${id}">${langs.map(l => `<button type="button" class="pt-lang${l.code === st.lang ? ' active' : ''}" data-lang="${esc(l.code)}"><i style="background:${esc(l.color)}"></i>${esc(l.name)}</button>`).join('')}</div>` : ''}
        <div class="pt-grid-wrap"><table class="pt-grid" id="pt-grid-${id}"></table></div>
        ${lex ? '' : `<h4>Sounds</h4>
        <p class="pt-help">For each sound of the chart: its <b>description</b> as the reader will see it when hovering over it, place and manner of articulation (for example <code>voiced bilabial plosive</code>); the <b>audio</b>, the name of a file in the audio folder of the project (<code>p.mp3</code>) or an address; and the <b>PHOIBLE</b> link. Any of them may stay empty.</p>
        <div class="pt-segs-wrap"><table class="pt-segtable" id="pt-segs-${id}"></table></div>
        <div class="pt-segmsg" id="pt-segmsg-${id}"></div>`}
        ${spec.kind === 'vowels' ? `<h4>Formants</h4>
        <p class="pt-help">The F1 and F2 of each vowel, in Hz${several ? ', language by language' : ''}: the plot is drawn under the table. Inspired by <a href="https://adamb924.github.io/formant-plot/" target="_blank" rel="noopener noreferrer">https://adamb924.github.io/formant-plot/</a></p>
        ${several ? `<div class="pt-langs" id="pt-fmlangs-${id}">${langs.map(l => `<button type="button" class="pt-lang${l.code === st.lang ? ' active' : ''}" data-lang="${esc(l.code)}"><i style="background:${esc(l.color)}"></i>${esc(l.name)}</button>`).join('')}</div>` : ''}
        <div class="pt-segs-wrap pt-fm"><table class="pt-segtable" id="pt-fm-${id}"></table></div>` : ''}
        <h4>Preview</h4><div class="pt-preview" id="pt-preview-${id}"></div>
        <div class="pt-bar" style="margin-top:0.6rem;">
          <button type="button" class="pt-btn primary" data-act="write" id="pt-write-${id}"></button>
          <button type="button" class="pt-btn danger" data-act="remove" id="pt-remove-${id}">Remove this chart from the text</button>
        </div>
        <div class="pt-msg" id="pt-msg-${id}"></div>`;
      renderAxes(); renderGrid(); renderSegs(); renderFormants(); renderWrite(); preview();
    }

    // ── the builder of a table of sound correspondences: a proto-language, its sounds and what each became, and where ──
    const stageKey = s => 'stage:' + s;
    const colsOf = () => [...st.spec.stages.map(s => ({ key: stageKey(s), name: s, color: '#555' })), ...langs.map(l => ({ key: l.code, name: l.abbr.toUpperCase(), full: l.name, color: l.color }))];
    function ctxSelect(r, i) {
      const std = CONTEXTS.some(c => c[0] === r.context) && !r._custom;
      return `<select data-rule="${i}" data-f="ctxsel" aria-label="Where the change happens">${CONTEXTS.map(c => `<option value="${esc(c[0])}"${std && c[0] === r.context ? ' selected' : ''}>${esc(c[1])}</option>`).join('')}<option value="__custom"${std ? '' : ' selected'}>Other context…</option></select>` +
        (std ? '' : `<input type="text" data-rule="${i}" data-f="context" value="${esc(r.context)}" placeholder="e.g. N_a or _#" maxlength="30" autocomplete="off" spellcheck="false" aria-label="The context" style="width:7rem">`);
    }
    function renderRules() {
      const box = $('#pc-rules-' + id); if (!box) return;
      const cols = colsOf();
      box.innerHTML = st.spec.rules.length ? st.spec.rules.map((r, i) => `<div class="pc-rule" data-i="${i}">
        <div class="pc-head"><span class="pc-n">${i + 1}</span>
          <input type="text" data-rule="${i}" data-f="proto" value="${esc(r.proto)}" placeholder="${esc(st.spec.proto || 'proto')} sound" maxlength="16" autocomplete="off" spellcheck="false" aria-label="Proto-sound" style="width:6rem">
          ${ctxSelect(r, i)}
          <select data-rule="${i}" data-f="status" aria-label="Regular or tendency"><option value="regular"${r.status !== 'tendency' ? ' selected' : ''}>Regular</option><option value="tendency"${r.status === 'tendency' ? ' selected' : ''}>Tendency</option></select>
          <span class="pc-tools"><button type="button" class="mini" data-act="r-up" data-i="${i}" title="Move up" ${i === 0 ? 'disabled' : ''}>↑</button><button type="button" class="mini" data-act="r-down" data-i="${i}" title="Move down" ${i === st.spec.rules.length - 1 ? 'disabled' : ''}>↓</button><button type="button" class="mini" data-act="r-del" data-i="${i}" title="Remove this rule">✕</button></span></div>
        <div class="pc-refl">${cols.map(c => {
          const v = r.reflex[c.key] || '', fx = r.effect[c.key] || '', known = EFFECTS.some(x => x[0] === fx && x[0] !== 'other' && x[0] !== ''), other = fx && !known;
          return `<div class="pc-cell"><label style="color:${esc(c.color)}" title="${esc(c.full || c.name)}">${esc(c.name)}</label>
            <input type="text" data-rule="${i}" data-f="reflex" data-key="${esc(c.key)}" value="${esc(v)}" placeholder="same" maxlength="16" autocomplete="off" spellcheck="false" aria-label="Reflex in ${esc(c.full || c.name)}">
            ${v ? `<select data-rule="${i}" data-f="effsel" data-key="${esc(c.key)}" aria-label="Effect on the neighbours in ${esc(c.full || c.name)}">${EFFECTS.map(x => `<option value="${x[0]}"${(x[0] === fx || (x[0] === 'other' && other)) ? ' selected' : ''}>${esc(x[1])}</option>`).join('')}</select>${other || r._fx === c.key ? `<input type="text" data-rule="${i}" data-f="efftext" data-key="${esc(c.key)}" value="${esc(other ? fx : '')}" placeholder="what happens to the neighbours" maxlength="80" aria-label="Effect in words">` : ''}` : ''}</div>`;
        }).join('')}</div>
        <input type="text" class="pc-note" data-rule="${i}" data-f="exceptions" value="${esc((r.exceptions || []).join(' '))}" placeholder="Exceptions: ids of dictionary entries that do not follow this rule, separated by spaces (the preview shows each id)" maxlength="600" autocomplete="off" spellcheck="false" aria-label="Exceptions to this rule">
        <input type="text" class="pc-note" data-rule="${i}" data-f="note" value="${esc(r.note)}" placeholder="Note (optional)" maxlength="300" autocomplete="off" aria-label="Note on this rule"></div>`).join('')
        : '<div class="pt-help">No rule yet: add the first one.</div>';
    }
    function renderClasses() {
      const box = $('#pc-classes-' + id); if (!box) return;
      const names = Object.keys(st.spec.classes);
      box.innerHTML = names.map(n => `<div class="pc-class"><input type="text" data-cls="${esc(n)}" data-f="cname" value="${esc(n)}" maxlength="3" style="width:3.2rem" aria-label="Name of the class"> = <input type="text" data-cls="${esc(n)}" data-f="cmembers" value="${esc(st.spec.classes[n])}" placeholder="m n ŋ" maxlength="200" aria-label="Sounds of the class ${esc(n)}"><button type="button" class="mini" data-act="c-del" data-n="${esc(n)}" title="Remove">✕</button></div>`).join('') || '<span class="pt-help" style="margin:0;">No class of your own (C and V are always understood).</span>';
    }
    function openCorr(spec, index) {
      st.spec.stages = st.spec.stages || []; st.spec.classes = st.spec.classes || {}; st.spec.rules = st.spec.rules || [];
      root.innerHTML = `<div class="pt-bar" style="justify-content:space-between;"><strong>${index === null ? 'New' : 'Edit the'} table of sound correspondences</strong><button type="button" class="pt-btn" data-act="back">← Charts of this section</button></div>
        <h4>Caption</h4>
        <p class="pt-help">Shown above the table as “${esc(D.captions.table)} 3${esc(D.captions.separator)}…”. The number is automatic.</p>
        <div class="pt-field"><input type="text" id="pt-caption-${id}" value="${esc(spec.caption)}" maxlength="400" aria-label="Caption of the table"></div>
        <h4>Label</h4>
        <p class="pt-help">Optional. A short name that lets the text refer to this table: <code>{{ref: name}}</code>.</p>
        <div class="pt-field"><input type="text" id="pt-label-${id}" value="${esc(spec.label || '')}" maxlength="40" aria-label="Label of the table" autocomplete="off" spellcheck="false"></div>
        <h4>Proto-language</h4>
        <p class="pt-help">The language the sounds on the left belong to. The dictionary entries that have an etymon in this language are used as examples of each rule. You can make several tables, one for each proto-language.</p>
        <div class="pt-field"><input type="text" id="pc-proto-${id}" value="${esc(spec.proto || '')}" maxlength="30" aria-label="Name of the proto-language" autocomplete="off" spellcheck="false" style="max-width:12rem"></div>
        <h4>Intermediate stages</h4>
        <p class="pt-help">Optional: proto-languages between this one and the languages of the project, separated by commas. Each gets its own column.</p>
        <div class="pt-field"><input type="text" id="pc-stages-${id}" value="${esc(spec.stages.join(', '))}" maxlength="120" aria-label="Intermediate stages" autocomplete="off" spellcheck="false" style="max-width:20rem"></div>
        <h4>Classes of sounds</h4>
        <p class="pt-help">For the contexts: <code>C</code> (consonant) and <code>V</code> (vowel) are always understood; add your own, for example <code>N</code> = <code>m n ŋ</code>. Then <code>N_</code> means “after a nasal”.</p>
        <div id="pc-classes-${id}"></div>
        <div class="pt-field"><input type="text" id="pc-newclass-${id}" placeholder="Name (N)" maxlength="3" style="width:6rem"><button type="button" class="pt-btn" data-act="c-add">＋ Add a class</button></div>
        <h4>Rules</h4>
        <p class="pt-help">One rule for each sound and context. Type what the sound became in each language; leave the box empty where it did not change; write <code>∅</code> where it was lost. Where a change also affects a neighbouring sound (a final r is lost and the vowel before it lengthened), choose its effect under the reflex. For other contexts use <code>_</code> for the sound: <code>V_V</code>, <code>N_</code>, <code>_a</code>, <code>_#</code>.</p>
        <div id="pc-rules-${id}"></div>
        <div class="pt-bar"><button type="button" class="pt-btn" data-act="r-add">＋ Add a rule</button></div>
        <h4>Preview</h4><div class="pt-preview" id="pt-preview-${id}"></div>
        <div class="pt-bar" style="margin-top:0.6rem;">
          <button type="button" class="pt-btn primary" data-act="write" id="pt-write-${id}"></button>
          <button type="button" class="pt-btn danger" data-act="remove" id="pt-remove-${id}">Remove this chart from the text</button>
        </div>
        <div class="pt-msg" id="pt-msg-${id}"></div>`;
      renderClasses(); renderRules(); renderWrite(); preview();
    }
    function corrInput(t) {                              // typing in the builder of correspondences
      const s = st.spec;
      if (t.id === 'pc-proto-' + id) { s.proto = t.value; schedule(); return true; }
      if (t.id === 'pc-stages-' + id) {
        const next = [...new Set(t.value.split(',').map(x => x.trim()).filter(Boolean))].filter(x => x !== s.proto).slice(0, 4), gone = s.stages.filter(x => !next.includes(x));
        for (const r of s.rules) for (const g of gone) { delete r.reflex[stageKey(g)]; delete r.effect[stageKey(g)]; }
        s.stages = next; schedule(); return true;
      }
      if (t.dataset.cls !== undefined) {
        const n = t.dataset.cls;
        if (t.dataset.f === 'cmembers') s.classes[n] = t.value;
        else if (t.dataset.f === 'cname') { const v = t.value.trim(); if (/^[A-Z][A-Za-z]{0,2}$/.test(v) && !(v in s.classes)) { const m = {}; for (const [k, x] of Object.entries(s.classes)) m[k === n ? v : k] = x; s.classes = m; t.dataset.cls = v; } }
        schedule(); return true;
      }
      if (t.dataset.rule !== undefined) {
        const r = s.rules[+t.dataset.rule], f = t.dataset.f, k = t.dataset.key;
        if (f === 'proto') r.proto = t.value;
        else if (f === 'context') r.context = t.value;
        else if (f === 'note') r.note = t.value;
        else if (f === 'exceptions') r.exceptions = t.value.split(/[\s,;]+/).filter(Boolean);
        else if (f === 'reflex') { const had = !!r.reflex[k]; if (t.value.trim()) r.reflex[k] = t.value; else { delete r.reflex[k]; delete r.effect[k]; } if (had !== !!t.value.trim()) { const pos = t.selectionStart; renderRules(); const nx = root.querySelector(`input[data-rule="${t.dataset.rule}"][data-f="reflex"][data-key="${CSS.escape(k)}"]`); if (nx) { nx.focus(); nx.setSelectionRange(pos, pos); } } }
        else if (f === 'efftext') r.effect[k] = t.value;
        schedule(); return true;
      }
      return false;
    }
    function corrChange(t) {
      const s = st.spec; if (t.dataset.rule === undefined) return false;
      const r = s.rules[+t.dataset.rule], f = t.dataset.f, k = t.dataset.key;
      if (f === 'ctxsel') { if (t.value === '__custom') { r._custom = true; r.context = ''; } else { r._custom = false; r.context = t.value; } renderRules(); schedule(); }
      else if (f === 'status') { r.status = t.value; schedule(); }
      else if (f === 'effsel') { if (t.value === 'other') { r._fx = k; r.effect[k] = r.effect[k] && !['prev-long', 'next-long'].includes(r.effect[k]) ? r.effect[k] : ''; } else { r._fx = null; if (t.value) r.effect[k] = t.value; else delete r.effect[k]; } renderRules(); schedule(); }
      else return false;
      return true;
    }
    function corrClick(t) {
      const s = st.spec, act = t.dataset.act, i = +t.dataset.i;
      if (act === 'r-add') { s.rules.push({ proto: '', context: '', reflex: {}, effect: {}, status: 'regular', exceptions: [], note: '' }); renderRules(); const last = root.querySelector('.pc-rule:last-child input[data-f="proto"]'); if (last) last.focus(); }
      else if (act === 'r-del') { s.rules.splice(i, 1); renderRules(); schedule(); }
      else if (act === 'r-up' || act === 'r-down') { const j = act === 'r-up' ? i - 1 : i + 1; if (j >= 0 && j < s.rules.length) { [s.rules[i], s.rules[j]] = [s.rules[j], s.rules[i]]; renderRules(); schedule(); } }
      else if (act === 'c-add') { const inp = $('#pc-newclass-' + id), v = inp.value.trim(); if (/^[A-Z][A-Za-z]{0,2}$/.test(v) && !(v in s.classes)) { s.classes[v] = ''; inp.value = ''; renderClasses(); } else inp.classList.add('dup'); }
      else if (act === 'c-del') { delete s.classes[t.dataset.n]; renderClasses(); schedule(); }
      else return false;
      return true;
    }
    const $ = sel => root.querySelector(sel);
    function renderWrite() {
      $('#pt-write-' + id).textContent = st.index === null ? 'Insert into the text' : 'Update in the text';
      $('#pt-remove-' + id).style.display = st.index === null ? 'none' : '';
    }
    function renderAxes() {
      for (const axis of ['columns', 'rows']) {
        const items = st.spec[axis], low = items.map(x => x.trim().toLowerCase());
        root.querySelector(`.pt-axis[data-axis="${axis}"]`).innerHTML = `<h4 style="margin-top:0;">${axis === 'columns' ? 'Columns' : 'Rows'}</h4><ul>` +
          items.map((x, i) => `<li><input type="text" value="${esc(x)}" data-axis="${axis}" data-i="${i}" maxlength="60" aria-label="${axis === 'columns' ? 'Column' : 'Row'} ${i + 1}">
            <button type="button" class="mini" data-act="up" data-axis="${axis}" data-i="${i}" title="Move up" ${i === 0 ? 'disabled' : ''}>↑</button>
            <button type="button" class="mini" data-act="down" data-axis="${axis}" data-i="${i}" title="Move down" ${i === items.length - 1 ? 'disabled' : ''}>↓</button>
            <button type="button" class="mini" data-act="del" data-axis="${axis}" data-i="${i}" title="Remove">✕</button></li>`).join('') +
          `</ul><div class="pt-field"><input type="text" placeholder="${axis === 'columns' ? 'Add a column' : 'Add a row'}" data-add="${axis}" maxlength="60"><button type="button" class="pt-btn" data-act="add" data-axis="${axis}">＋ Add</button></div>`;
      }
    }
    function cell(code, r, c) { return ((st.spec.inventory[code] || {})[r] || {})[c] || ''; }
    function renderGrid() {
      const s = st.spec;
      $('#pt-grid-' + id).innerHTML = '<thead><tr><th></th>' + s.columns.map(c => `<th>${esc(c)}</th>`).join('') + '</tr></thead><tbody>' +
        s.rows.map((r, ri) => `<tr><th class="r">${esc(r)}</th>` + s.columns.map((c, ci) => `<td><input type="text" class="pt-cell" data-r="${ri}" data-c="${ci}" value="${esc(cell(st.lang, r, c))}" aria-label="${esc(r)}, ${esc(c)}" autocomplete="off" spellcheck="false"></td>`).join('') + '</tr>').join('') + '</tbody>';
      $('#pt-grid-' + id).classList.toggle('lex', st.spec.kind === 'lexical');
    }
    function soundsOf(code) {                              // the sounds typed in the inventories (in that of one language), once each, in the order of the chart
      const out = [], s = st.spec; if (!s) return out;
      for (const l of langs.filter(x => !code || x.code === code)) for (const r of s.rows) for (const c of s.columns)
        for (const p of cell(l.code, r, c).split(/[\s,;]+/)) if (p && !out.includes(p)) out.push(p);
      return out;
    }
    function renderSegs() {
      if (!st.spec || st.spec.kind === 'lexical' || !$('#pt-segs-' + id)) return;                // the builder was closed meanwhile
      const sounds = soundsOf(), seg = st.spec.segments || {};
      const f = (p, k, ph) => `<input type="text" data-seg="${esc(p)}" data-field="${k}" value="${esc((seg[p] || {})[k] || '')}" placeholder="${ph}" maxlength="${k === 'description' ? 200 : 400}" autocomplete="off" spellcheck="false" aria-label="${k} of ${esc(p)}">`;
      $('#pt-segs-' + id).innerHTML = sounds.length
        ? '<thead><tr><th>Sound</th><th>Description (place and manner)</th><th>Audio file or address</th><th>PHOIBLE link</th></tr></thead><tbody>' +
          sounds.map(p => `<tr><th class="r pt-sound">${esc(p)}</th><td>${f(p, 'description', 'voiced bilabial plosive')}</td><td>${f(p, 'audio', 'p.mp3')}</td><td>${f(p, 'phoible', 'https://phoible.org/…')}</td></tr>`).join('') + '</tbody>'
        : '<tbody><tr><td class="pt-help" style="padding:0.5rem;">Type some sounds in the inventory above and they will be listed here.</td></tr></tbody>';
    }
    // the F1 and F2 of each vowel of the language chosen; the plot is drawn by the server (dbt/phonotable.py), inspired by https://adamb924.github.io/formant-plot/
    function renderFormants() {
      const table = $('#pt-fm-' + id);
      if (!st.spec || st.spec.kind !== 'vowels' || !table) return;
      const sounds = soundsOf(st.lang), mine = (st.spec.formants || {})[st.lang] || {};
      const f = (p, k) => `<input type="number" data-fm="${esc(p)}" data-field="${k}" value="${esc((mine[p] || {})[k] ?? '')}" min="50" max="6000" step="1" inputmode="numeric" aria-label="${k.toUpperCase()} of ${esc(p)} in Hz">`;
      table.innerHTML = sounds.length
        ? '<thead><tr><th>Vowel</th><th>F1 (Hz)</th><th>F2 (Hz)</th></tr></thead><tbody>' + sounds.map(p => `<tr><th class="r pt-sound">${esc(p)}</th><td>${f(p, 'f1')}</td><td>${f(p, 'f2')}</td></tr>`).join('') + '</tbody>'
        : '<tbody><tr><td class="pt-help" style="padding:0.5rem;">Type some vowels in the inventory above and they will be listed here.</td></tr></tbody>';
    }
    function setCell(code, r, c, text) {
      const inv = st.spec.inventory;
      if (!text.trim()) { if (inv[code] && inv[code][r]) { delete inv[code][r][c]; if (!Object.keys(inv[code][r]).length) delete inv[code][r]; if (!Object.keys(inv[code]).length) delete inv[code]; } return; }
      ((inv[code] = inv[code] || {})[r] = inv[code][r] || {})[c] = text;
    }
    function renameKey(axis, from, to) {                  // a row or column was renamed: its sounds follow
      for (const code of Object.keys(st.spec.inventory)) {
        const byRow = st.spec.inventory[code];
        if (axis === 'rows') { if (from in byRow) { byRow[to] = byRow[from]; delete byRow[from]; } }
        else for (const r of Object.keys(byRow)) if (from in byRow[r]) { byRow[r][to] = byRow[r][from]; delete byRow[r][from]; }
      }
    }
    function dropKey(axis, name) {
      for (const code of Object.keys(st.spec.inventory)) {
        const byRow = st.spec.inventory[code];
        if (axis === 'rows') delete byRow[name]; else for (const r of Object.keys(byRow)) delete byRow[r][name];
      }
    }
    // what is written into the text
    function cleanSpec() {
      const s = st.spec, inv = {};
      if (s.kind === 'correspondences') {
        const rules = s.rules.filter(r => r.proto.trim()).map(r => ({ proto: r.proto.trim(), context: r.context.trim(), reflex: Object.fromEntries(Object.entries(r.reflex).filter(([, v]) => v.trim())), effect: Object.fromEntries(Object.entries(r.effect).filter(([k, v]) => v && r.reflex[k] && r.reflex[k].trim())), status: r.status === 'tendency' ? 'tendency' : 'regular', exceptions: r.exceptions || [], note: (r.note || '').trim() }));
        const classes = Object.fromEntries(Object.entries(s.classes).filter(([, v]) => v.trim()));
        return { kind: 'correspondences', caption: s.caption.trim(), label: (s.label || '').trim(), proto: (s.proto || '').trim(), stages: s.stages, classes, rules };
      }
      for (const [code, byRow] of Object.entries(s.inventory)) for (const [r, byCol] of Object.entries(byRow)) for (const [c, t] of Object.entries(byCol))
        if (t.trim() && s.rows.includes(r) && s.columns.includes(c)) ((inv[code] = inv[code] || {})[r] = inv[code][r] || {})[c] = t.trim();
      const used = new Set(soundsOf()), segments = {};
      if (s.kind !== 'lexical') for (const [p, d] of Object.entries(s.segments || {})) if (used.has(p)) {
        const item = {}; for (const k of ['description', 'audio', 'phoible']) if (typeof d[k] === 'string' && d[k].trim()) item[k] = d[k].trim();
        if (Object.keys(item).length) segments[p] = item;
      }
      const out = { kind: s.kind, caption: s.caption.trim(), label: (s.label || '').trim(), columns: s.columns, rows: s.rows, inventory: inv, segments };
      if (s.kind === 'vowels') {                           // a vowel needs both values; those of a vowel no longer in the inventory are dropped
        const formants = {};
        for (const l of langs) for (const p of soundsOf(l.code)) {
          const d = ((s.formants || {})[l.code] || {})[p] || {}, f1 = parseFloat(d.f1), f2 = parseFloat(d.f2);
          if (Number.isFinite(f1) && Number.isFinite(f2)) (formants[l.code] = formants[l.code] || {})[p] = { f1, f2 };
        }
        if (Object.keys(formants).length) out.formants = formants;
      }
      if (s.kind === 'lexical') { out.pos = (s.pos || '').trim(); if (s.etymology) out.etymology = true; }
      return out;
    }
    function position() {                                // how many charts come before this one in the section (its number follows from that)
      if (st.index !== null) return st.index;
      return blocksOf(ta.value.slice(0, ta.selectionStart ?? ta.value.length)).length;
    }
    async function preview() {
      const my = ++st.run, box = $('#pt-preview-' + id), msg = $('#pt-msg-' + id);
      if (!box) return;
      if (st.spec.kind === 'correspondences') {
        if (!(st.spec.proto || '').trim() || !st.spec.rules.some(r => r.proto.trim())) { box.innerHTML = ''; $('#pt-write-' + id).disabled = true; msg.className = 'pt-msg'; msg.dataset.hint = '1'; msg.textContent = 'Name the proto-language and add a rule to see the table.'; return; }
      } else if (!st.spec.rows.length || !st.spec.columns.length) {       // nothing to show yet (a comparative table starts empty): no request, a word of help
        box.innerHTML = ''; $('#pt-write-' + id).disabled = true;
        msg.className = 'pt-msg'; msg.dataset.hint = '1'; msg.textContent = 'Add at least one row and one column to see the table.'; return;
      }
      try {
        const r = await fetch('/api/phonotable/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ spec: cleanSpec(), section: id, position: position(), editing: st.index !== null }) });
        let j = null; try { j = await r.json(); } catch (e) { /* not JSON: an old server answers with a page */ }
        if (my !== st.run) return;
        if (!j || !r.ok || !j.ok) { box.innerHTML = ''; msg.className = 'pt-msg error'; msg.textContent = (j && j.error) || `The server could not make the preview (HTTP ${r.status}). ${OLD_SERVER}`; return; }
        box.innerHTML = j.html;
        const sm = $('#pt-segmsg-' + id); if (sm) sm.innerHTML = (j.problems || []).map(x => `<div>${esc(x)}</div>`).join('');
        const write = $('#pt-write-' + id);
        if (j.labelTaken) {                                  // a label belongs to one table or figure: the reference would be ambiguous
          msg.className = 'pt-msg error'; msg.textContent = `The label “${st.spec.label}” is already used by ${j.labelTaken.name}: choose another one.`; write.disabled = true;
        } else { write.disabled = false; if (msg.className.includes('error') || msg.dataset.hint) { msg.className = 'pt-msg'; msg.textContent = ''; delete msg.dataset.hint; } }
      } catch (e) { /* offline: keep what is there */ }
    }
    const schedule = () => { clearTimeout(st.timer); st.timer = setTimeout(() => { if (!st.spec) return; const a = document.activeElement; if (!(a && a.dataset && a.dataset.seg)) renderSegs(); if (!(a && a.dataset && a.dataset.fm)) renderFormants(); preview(); }, 250); };

    // ── writing into the text ──
    function blockText() { return '```phonotable\n' + JSON.stringify(cleanSpec()) + '\n```'; }
    function write() {
      const text = ta.value, block = blockText();
      if (st.index !== null && blocksOf(text)[st.index]) {
        const b = blocksOf(text)[st.index];
        ta.value = text.slice(0, b.start) + block + text.slice(b.end);
      } else {
        const s = ta.selectionStart ?? text.length, e = ta.selectionEnd ?? s, before = text.slice(0, s), after = text.slice(e);
        const pre = !before ? '' : before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
        const post = !after ? '\n' : after.startsWith('\n\n') ? '' : after.startsWith('\n') ? '\n' : '\n\n';
        ta.value = before + pre + block + post + after;
        st.index = blocksOf(before).length;
        renderWrite();
      }
      const msg = $('#pt-msg-' + id); msg.className = 'pt-msg'; msg.textContent = 'Written into the text. Press “Save & render” to see it on the page.';
    }
    function removeBlock() {
      const b = blocksOf(ta.value)[st.index];
      if (b) ta.value = (ta.value.slice(0, b.start) + ta.value.slice(b.end)).replace(/\n{3,}/g, '\n\n');
      showList('The chart was removed from the text. Press “Save & render” to save.');
    }
    function fromBlock(i) {
      const b = blocksOf(ta.value)[i];
      if (!b || !b.spec || !KIND_NAME[b.spec.kind]) return null;
      if (b.spec.kind === 'correspondences') {
        const o = b.spec, str = x => (typeof x === 'string' ? x : ''), dict = x => (x && typeof x === 'object' && !Array.isArray(x) ? x : {});
        return { kind: 'correspondences', caption: str(o.caption ?? o.title), label: str(o.label), proto: str(o.proto), stages: (Array.isArray(o.stages) ? o.stages : []).filter(v => typeof v === 'string' && v.trim()), classes: Object.fromEntries(Object.entries(dict(o.classes)).filter(([, v]) => typeof v === 'string')),
          rules: (Array.isArray(o.rules) ? o.rules : []).filter(r => r && typeof r === 'object').map(r => ({ proto: str(r.proto), context: str(r.context), reflex: Object.fromEntries(Object.entries(dict(r.reflex)).filter(([, v]) => typeof v === 'string')), effect: Object.fromEntries(Object.entries(dict(r.effect)).filter(([, v]) => typeof v === 'string')), status: r.status === 'tendency' ? 'tendency' : 'regular', exceptions: (Array.isArray(r.exceptions) ? r.exceptions : []).filter(v => typeof v === 'string'), note: str(r.note) })) };
      }
      const arr = x => (Array.isArray(x) ? x : []).filter(v => typeof v === 'string' && v.trim()).map(v => v.trim());
      const inv = {};
      for (const [code, byRow] of Object.entries(b.spec.inventory || {})) if (langs.some(l => l.code === code) && byRow && typeof byRow === 'object')
        for (const [r, byCol] of Object.entries(byRow)) if (byCol && typeof byCol === 'object') for (const [c, t] of Object.entries(byCol)) if (typeof t === 'string' && t.trim()) ((inv[code] = inv[code] || {})[r] = inv[code][r] || {})[c] = t;
      const segments = {};
      if (b.spec.segments && typeof b.spec.segments === 'object') for (const [p, d] of Object.entries(b.spec.segments)) if (d && typeof d === 'object') {
        const item = {}; for (const k of ['description', 'audio', 'phoible']) if (typeof d[k] === 'string') item[k] = d[k];
        segments[p] = item;
      }
      const formants = {};
      for (const [code, bySound] of Object.entries(b.spec.formants || {})) if (langs.some(l => l.code === code) && bySound && typeof bySound === 'object')
        for (const [p, d] of Object.entries(bySound)) if (d && typeof d === 'object') (formants[code] = formants[code] || {})[p] = { f1: d.f1 ?? '', f2: d.f2 ?? '' };
      return { kind: b.spec.kind, caption: String(b.spec.caption ?? b.spec.title ?? ''), label: String(b.spec.label || ''), pos: String(b.spec.pos || ''), columns: arr(b.spec.columns), rows: arr(b.spec.rows), inventory: inv, segments, formants };
    }

    // ── what the author does ──
    root.addEventListener('click', ev => {
      const t = ev.target.closest('[data-act], [data-lang]'); if (!t) return;
      if (t.dataset.lang) { st.lang = t.dataset.lang; root.querySelectorAll('.pt-lang').forEach(b => b.classList.toggle('active', b.dataset.lang === st.lang)); renderGrid(); renderFormants(); return; }
      const act = t.dataset.act, axis = t.dataset.axis, i = +t.dataset.i;
      if (st.spec && st.spec.kind === 'correspondences' && corrClick(t)) return;
      if (act === 'new' && t.dataset.kind === 'correspondences') openBuilder({ kind: 'correspondences', caption: '', label: '', proto: '', stages: [], classes: {}, rules: [{ proto: '', context: '', reflex: {}, effect: {}, status: 'regular', note: '' }] }, null);
      else if (act === 'new') { const k = t.dataset.kind; openBuilder({ kind: k, caption: '', label: '', columns: [...D.axes[k].columns], rows: [...D.axes[k].rows], inventory: {}, segments: {}, formants: {}, pos: '' }, null); }
      else if (act === 'edit') { const s = fromBlock(i); if (s) openBuilder(s, i); }
      else if (act === 'back') showList();
      else if (act === 'write') write();
      else if (act === 'remove') removeBlock();
      else if (act === 'reset') { const k = st.spec.kind; st.spec.columns = [...D.axes[k].columns]; st.spec.rows = [...D.axes[k].rows]; renderAxes(); renderGrid(); schedule(); }
      else if (act === 'up' || act === 'down') {
        const a = st.spec[axis], j = act === 'up' ? i - 1 : i + 1;
        if (j >= 0 && j < a.length) { [a[i], a[j]] = [a[j], a[i]]; renderAxes(); renderGrid(); schedule(); }
      } else if (act === 'del') { dropKey(axis, st.spec[axis][i]); st.spec[axis].splice(i, 1); renderAxes(); renderGrid(); schedule(); }
      else if (act === 'add') {
        const inp = root.querySelector(`input[data-add="${axis}"]`), v = inp.value.trim();
        if (v && !lowerSet(st.spec[axis]).has(v.toLowerCase())) { st.spec[axis].push(v); inp.value = ''; renderAxes(); renderGrid(); schedule(); }
        else if (v) inp.classList.add('dup');
      }
    });
    root.addEventListener('keydown', ev => { if (ev.key === 'Enter' && ev.target.dataset.add) { ev.preventDefault(); root.querySelector(`[data-act="add"][data-axis="${ev.target.dataset.add}"]`).click(); } });
    root.addEventListener('change', ev => { if (st.spec && st.spec.kind === 'correspondences') corrChange(ev.target); });
    root.addEventListener('input', ev => {
      const t = ev.target;
      if (st.spec && st.spec.kind === 'correspondences' && t.id !== 'pt-caption-' + id && t.id !== 'pt-label-' + id && corrInput(t)) return;
      if (t.id === 'pt-caption-' + id) { st.spec.caption = t.value; schedule(); }
      else if (t.id === 'pt-pos-' + id) { st.spec.pos = t.value; schedule(); }
      else if (t.id === 'pt-etym-' + id) { st.spec.etymology = t.checked; schedule(); }
      else if (t.id === 'pt-label-' + id) {                 // letters, digits, - and _ only: anything else becomes -
        const v = t.value.replace(/[^A-Za-z0-9_-]+/g, '-'); if (v !== t.value) t.value = v;
        st.spec.label = v.replace(/^[-_]+|[-_]+$/g, ''); schedule();
      }
      else if (t.dataset.fm !== undefined) {
        const mine = ((st.spec.formants = st.spec.formants || {})[st.lang] = st.spec.formants[st.lang] || {});
        (mine[t.dataset.fm] = mine[t.dataset.fm] || {})[t.dataset.field] = t.value; schedule();
      }
      else if (t.dataset.seg !== undefined && t.dataset.field) {
        const seg = (st.spec.segments = st.spec.segments || {}); (seg[t.dataset.seg] = seg[t.dataset.seg] || {})[t.dataset.field] = t.value; schedule();
      }
      else if (t.classList.contains('pt-cell')) { setCell(st.lang, st.spec.rows[+t.dataset.r], st.spec.columns[+t.dataset.c], t.value); schedule(); }
      else if (t.dataset.axis && t.dataset.i !== undefined && t.tagName === 'INPUT') {
        const axis = t.dataset.axis, i = +t.dataset.i, v = t.value.trim(), others = st.spec[axis].filter((_, j) => j !== i);
        const bad = !v || lowerSet(others).has(v.toLowerCase());
        t.classList.toggle('dup', bad);
        if (!bad && v !== st.spec[axis][i]) { renameKey(axis, st.spec[axis][i], v); st.spec[axis][i] = v; renderGrid(); schedule(); }
      } else if (t.dataset.add) t.classList.remove('dup');
    });
    root.addEventListener('focusout', ev => {            // an invalid name goes back to the last valid one
      const t = ev.target;
      if (t.dataset && t.dataset.axis && t.dataset.i !== undefined && t.tagName === 'INPUT' && t.classList.contains('dup')) { t.value = st.spec[t.dataset.axis][+t.dataset.i]; t.classList.remove('dup'); }
    });
    root._pt = { show: showList, state: st };
    showList();
  }

  function refresh(id) { const r = document.getElementById('pt-' + id); if (r && r._pt && !r._pt.state.spec) r._pt.show(); }

  // the tabs of the editor of a section: Text | Phonological table
  function tabs(id) {
    const wrap = document.getElementById('editor-' + id);
    wrap.querySelectorAll('.ed-tab').forEach(b => b.addEventListener('click', () => {
      wrap.querySelectorAll('.ed-tab').forEach(x => x.classList.toggle('active', x === b));
      wrap.querySelectorAll('.ed-pane').forEach(p => { p.hidden = p.dataset.pane !== b.dataset.tab; });
      if (b.dataset.tab === 'phono') refresh(id);
    }));
  }
  function showText(id) { const wrap = document.getElementById('editor-' + id); if (wrap) wrap.querySelector('.ed-tab[data-tab="text"]').click(); }

  return { mount, tabs, showText, blocksOf };
})();


/*
 * The legend under a chart is a set of check boxes, one for each language: the reader chooses the languages to show. A sound that none of
 * the ticked languages has is left out; the tags and the background of each cell are worked out again for the ticked ones: a sound that all of
 * them have shows no tag, any other shows the tags of the ticked languages that have it, and a cell is tinted with the colours of the ticked
 * languages that have a sound in it that not all of them have (no tint where everything is shared, or if only one language is ticked). It works for any chart in the page, as soon as it is there.
 */
(() => {
  const stripes = cols => 'linear-gradient(90deg,' + cols.map((c, i) => `${c}2e ${+(100 * i / cols.length).toFixed(2)}% ${+(100 * (i + 1) / cols.length).toFixed(2)}%`).join(',') + ')';
  function apply(fig) {
    const boxes = [...fig.querySelectorAll('.phono-legend input[data-lang]')];
    const on = boxes.filter(b => b.checked).map(b => b.dataset.lang);
    const color = Object.fromEntries(boxes.map(b => [b.dataset.lang, b.dataset.color]));
    fig.querySelectorAll('.fm-point').forEach(g => { g.style.display = on.includes(g.dataset.lang) ? '' : 'none'; });
    fig.querySelectorAll('.ph[data-langs]').forEach(el => {
      const langs = el.dataset.langs.split(' ').filter(l => on.includes(l));
      el.classList.toggle('ph-off', !langs.length);
      el.querySelectorAll('.ph-tag').forEach(t => { t.hidden = !(langs.length && langs.length < on.length && langs.includes(t.dataset.lang)); });
    });
    fig.querySelectorAll('td.ph-cell').forEach(td => {            // a cell is tinted only with the languages of the sounds that not all the ticked languages have
      const used = new Set();
      td.querySelectorAll('.ph:not(.ph-off)').forEach(el => {
        const l = el.dataset.langs.split(' ').filter(x => on.includes(x));
        if (l.length < on.length) l.forEach(x => used.add(x));
      });
      const order = on.filter(l => used.has(l));
      td.dataset.langs = order.join(' ');
      if (on.length > 1 && order.length) td.style.setProperty('--cell-bg', stripes(order.map(l => color[l]))); else td.style.removeProperty('--cell-bg');
    });
  }
  document.addEventListener('change', ev => {
    const box = ev.target;
    if (box && box.matches && box.matches('.phono-legend input[data-lang]')) apply(box.closest('figure.phonotable'));
    if (box && box.matches && box.matches('.phono-legend input[data-etym]')) {       // the etymologies of a table of words: one tick for each proto-language
      const fig = box.closest('figure.phonotable');
      const on = new Set([...fig.querySelectorAll('.phono-legend input[data-etym]')].filter(b => b.checked).map(b => b.dataset.etym));
      fig.querySelectorAll('.lx-etym').forEach(x => { x.hidden = !on.has(x.dataset.proto); });
      fig.querySelectorAll('.lx-etyms').forEach(x => { x.hidden = ![...x.querySelectorAll('.lx-etym')].some(y => !y.hidden); });
    }
  });
})();
