// The Markdown editor of the Grammar and Glossary pages

function insertAtCursor(textarea, text, selectLen) {
  const s = textarea.selectionStart, e = textarea.selectionEnd;
  textarea.value = textarea.value.slice(0, s) + text + textarea.value.slice(e);
  const pos = s + (selectLen !== undefined ? selectLen : text.length);
  textarea.selectionStart = textarea.selectionEnd = pos;
  textarea.focus();
}

const MARKUP = {
  bold:    (sel) => `**${sel || 'bold text'}**`,
  italic:  (sel) => `*${sel || 'italic text'}*`,
  h3:      ()    => '\n### Heading\n',
  table:   ()    => '\n| Column 1 | Column 2 | Column 3 |\n|---|---|---|\n| Cell | Cell | Cell |\n',
  example: ()    => '{{example: negation_example_01}}',
  entry:   ()    => '{{entry: speech}}',
  source:  ()    => '{{source: Author 2020, p. 12}}',
  note:    (sel) => `{{note: ${sel || 'Text of the note'}}}`,
  glossary: (sel) => `{{glossary: ${sel || 'predicate'}}}`,
};

function insertMarkup(id, type) {
  const ta  = document.getElementById('textarea-' + id);
  const sel = ta.value.slice(ta.selectionStart, ta.selectionEnd);
  const fn  = MARKUP[type];
  if (!fn) return;
  insertAtCursor(ta, fn(sel));
}

async function uploadAndInsertImage(id, input) {
  const file = input.files[0];
  if (!file) return;
  const form = new FormData(); form.append('file', file);
  try {
    const r = await fetch('/api/upload/image', { method: 'POST', body: form });
    const d = await r.json();
    if (d.ok) {
      const ta  = document.getElementById('textarea-' + id);
      const slot = 'Write the caption of the figure here';
      const label = String(d.filename || '').replace(/\.[^.]+$/, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '').slice(0, 40);
      // a figure is an image alone in its paragraph: blank lines on both sides, even when the cursor is at the end of a line of text.
      // The label lets the text refer to the figure: {{ref: label}}
      const md  = `\n\n![${slot}](${d.url})${label ? '{#' + label + '}' : ''}\n\n`;
      const at  = ta.selectionStart + 4;                // inside the brackets, after "\n\n!["
      insertAtCursor(ta, md);
      ta.setSelectionRange(at, at + slot.length);       // the caption is typed over the placeholder
    } else {
      alert('Image upload failed: ' + (d.error || 'Unknown error'));
    }
  } catch(e) { alert('Upload error: ' + e.message); }
  input.value = ''; // reset so same file can be re-selected
}

// ── Referring to a table or a figure: the menu inserts {{ref: label}} ──
async function toggleRefMenu(id, btn) {
  const old = document.getElementById('xref-menu-' + id);
  if (old) { old.remove(); return; }
  let d = { items: [], duplicates: [] };
  try { d = await (await fetch('/api/captions')).json(); } catch (e) { /* an empty menu says so */ }
  const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const menu = document.createElement('div'); menu.id = 'xref-menu-' + id; menu.className = 'xref-menu';
  const dup = new Set((d.duplicates || []).map(x => x.toLowerCase()));
  menu.innerHTML = (d.items.length ? d.items.map(it => it.label
      ? `<button type="button" data-label="${esc(it.label)}"><b>${esc(it.name)}</b> <small>${esc(it.label)}${dup.has(it.label.toLowerCase()) ? ' — used twice' : ''}</small><br>${esc(it.text) || '<small>(no caption)</small>'}</button>`
      : `<div class="xref-none"><b>${esc(it.name)}</b> has no label${esc(it.text) ? ' (' + esc(it.text) + ')' : ''}: a chart has a Label box, a figure ends with {#name}</div>`).join('')
    : '<div class="xref-none">There is no table or figure in the grammar yet.</div>');
  btn.parentElement.appendChild(menu);
  menu.addEventListener('click', ev => {
    const b = ev.target.closest('button[data-label]'); if (!b) return;
    insertAtCursor(document.getElementById('textarea-' + id), '{{ref: ' + b.dataset.label + '}}');
    menu.remove();
  });
  setTimeout(() => document.addEventListener('click', function away(ev) { if (!menu.contains(ev.target) && ev.target !== btn) { menu.remove(); document.removeEventListener('click', away); } }), 0);
}

// ── Referring to an entry of the Glossary: the menu inserts {{glossary: id}} ──
async function toggleGlossMenu(id, btn) {
  const old = document.getElementById('gloss-menu-' + id);
  if (old) { old.remove(); return; }
  let d = { entries: [] };
  try { d = await (await fetch('/api/glossary')).json(); } catch (e) { /* an empty menu says so */ }
  const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const menu = document.createElement('div'); menu.id = 'gloss-menu-' + id; menu.className = 'xref-menu';
  menu.innerHTML = d.entries.length ? d.entries.map(e => `<button type="button" data-id="${esc(e.id)}"><b>${esc(e.term)}</b> <small>${esc(e.id)}</small><br>${esc((e.snippet || '').slice(0, 90))}</button>`).join('')
                                    : '<div class="xref-none">The Glossary has no entry yet.</div>';
  btn.parentElement.appendChild(menu);
  menu.addEventListener('click', ev => {
    const b = ev.target.closest('button[data-id]'); if (!b) return;
    insertAtCursor(document.getElementById('textarea-' + id), '{{glossary: ' + b.dataset.id + '}}');
    menu.remove();
  });
  setTimeout(() => document.addEventListener('click', function away(ev) { if (!menu.contains(ev.target) && ev.target !== btn) { menu.remove(); document.removeEventListener('click', away); } }), 0);
}

// The editor of a text, as a block to put in the page: o = { onCancel: 'cancelEdit', onSave: 'saveSection', saveLabel: 'Save &amp; render' }
function mdEditorHTML(id, o) {
  return `
    <div class="md-editor-wrap" id="editor-${id}">
      <div class="ed-tabs" role="tablist">
        <button type="button" class="ed-tab active" data-tab="text" role="tab">Text</button>
        <button type="button" class="ed-tab" data-tab="phono" role="tab" title="Make a chart of the consonants or of the vowels, or a comparative table of words, without writing markup">Tables</button>
      </div>
      <div class="ed-pane" data-pane="text">
      <div class="editor-toolbar">
        <span style="font-family:'DejaVu Serif',serif;font-size:0.75rem;
                     letter-spacing:0.08em;text-transform:uppercase;
                     color:var(--ink-light);margin-right:0.3rem;">Insert</span>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','bold')"
                title="Bold"><b>B</b></button>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','italic')"
                title="Italic"><i>I</i></button>
        <div class="editor-toolbar-sep"></div>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','h3')"
                title="Subheading">H3</button>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','table')"
                title="Table skeleton">⊞ Table</button>
        <div class="editor-toolbar-sep"></div>
        <span style="position:relative;display:inline-block;"><button class="editor-toolbar-btn" onclick="toggleRefMenu('${id}', this)"
                title="Refer to a table or a figure of the grammar: inserts {{ref: label}}">Reference</button></span>
        <span style="position:relative;display:inline-block;"><button class="editor-toolbar-btn" onclick="toggleGlossMenu('${id}', this)"
                title="Refer to an entry of the Glossary: inserts {{glossary: id}}">Glossary</button></span>
        <div class="editor-toolbar-sep"></div>
        <label class="editor-toolbar-btn" title="Upload and insert image" style="cursor:pointer;">
          Image
          <input type="file" accept="image/*" style="display:none;"
                 onchange="uploadAndInsertImage('${id}', this)">
        </label>
        <div class="editor-toolbar-sep"></div>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','example')"
                title="Example shortcode">{{example}}</button>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','entry')"
                title="Entry shortcode">{{entry}}</button>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','source')"
                title="Cite a reference (see the References page)">{{source}}</button>
        <button class="editor-toolbar-btn" onclick="openCiteDialog('${id}')"
                title="Find a sentence of the texts and cite it, whole or a portion of it">{{cite}}</button>
        <button class="editor-toolbar-btn" onclick="insertMarkup('${id}','note')"
                title="A note in the margin, numbered automatically">{{note}}</button>
      </div>
      <textarea id="textarea-${id}" spellcheck="false"
                style="border-radius:0 0 4px 4px;"></textarea>
      <div class="shortcode-ref">
        <strong>Shortcodes:</strong>
        <ul>
          <li><code>{{example: ID}}</code> — numbered example from "Examples from papers"</li>
          <li><code>{{entry: ID}}</code> — inline word chip from dictionary XML</li>
          <li><code>{{cite: key | words=2-4 | translation=…}}</code> — the <b>{{cite}}</b> button finds the sentence; click the words to keep and edit the translation. A portion shows a “!” beside its source</li>
          <li><code>{{note: text}}</code> — a note in the margin, beside the line where you write it; the numbers are automatic</li>
          <li><code>{{source: Author 2020}}</code> — cite a reference: (Author, 2020). Add <code>, p. 12</code> for a page, <code>, narrative</code> for Author (2020), or cite several with <code>;</code>. The reference's key works too</li>
          <li><code>![the caption](images/file.jpg)</code> — uploaded image. On a line of its own it is a <b>figure</b>: the caption you write between the brackets goes below it as “Figure 3 – …”, the number being automatic through the whole grammar (an image in the middle of a line of text has no caption). Charts made in the Phonological table tab are numbered as tables, above. To be able to refer to a figure, give it a label after the image: <code>![the caption](images/map.png){#map}</code> (a chart has a Label box).</li>
        <li><code>{{glossary: id}}</code> — a link to an entry of the <b>Glossary</b>, reading as its term, with its definition as a tooltip; <code>{{glossary: id | the text shown}}</code> shows your own words. The Glossary button lists the entries.</li>
        <li><code>{{ref: label}}</code> — a link that reads “Table 2” or “Figure 3”, with the number it has now (<code>{{ref: a, b}}</code> for several). The Reference button lists what can be referred to. It works in the dictionary too.</li>
        </ul>
        <li><code>{{cite: file.xml#sentId}}</code> — numbered example from a transcribed narrative</li>
          <li><code>{{cite: fieldnotes#0#d01.Road:01}}</code> — numbered example from fieldnotes</li>
          <li><code>{{cite: papers#negation_example_01}}</code> — numbered example from "Examples from papers"</li>
        </ul>
        Markdown: <code>**bold**</code>, <code>*italic*</code>,
        <code>### heading</code>, <code>| col | col |</code> tables.<br>
        Charts of the consonants and of the vowels, and comparative tables of words (the pronouns…), are made in the <b>Tables</b> tab (they appear here as a <code>&#96;&#96;&#96;phonotable</code> block: leave it to the tab).
      </div>
      </div>
      <div class="ed-pane" data-pane="phono" hidden><div class="pt-root" id="pt-${id}"></div></div>
      <div style="display:flex;gap:0.5rem;justify-content:flex-end;">
        <button class="modal-btn" onclick="${o.onCancel}('${id}')">Cancel</button>
        <button class="modal-btn primary" onclick="${o.onSave}('${id}')">${o.saveLabel}</button>
      </div>
    </div>`;
}


// ── Citing a sentence of the texts: search, then choose the words to keep and the translation ──
async function openCiteDialog(id) {
  const ta = document.getElementById('textarea-' + id);
  const at = [ta.selectionStart, ta.selectionEnd];
  const esc = t => String(t ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const ov = document.createElement('div'); ov.className = 'dbt-modal-backdrop visible cite-dlg-overlay';
  ov.innerHTML = `<div class="dbt-modal cite-dlg">
      <input type="search" class="cite-dlg-q" autocomplete="off">
      <div class="cite-dlg-results"></div>
      <div class="cite-dlg-pick" hidden>
        <div class="cite-dlg-view"></div>
        <label class="cite-dlg-tr">Translation <input type="text" class="cite-dlg-trin"></label>
      </div>
      <div class="cite-dlg-actions"><button class="modal-btn cancel">Cancel</button><button class="modal-btn primary insert" disabled>Insert</button></div>
    </div>`;
  document.body.appendChild(ov);
  const q = ov.querySelector('.cite-dlg-q'), res = ov.querySelector('.cite-dlg-results'), pick = ov.querySelector('.cite-dlg-pick'),
        view = ov.querySelector('.cite-dlg-view'), trin = ov.querySelector('.cite-dlg-trin'), ins = ov.querySelector('.insert');
  let key = '', defaultTr = '', ncols = 0, sel = null, anchor = null, timer = null, seq = 0;
  const close = () => { ov.remove(); ta.focus(); ta.setSelectionRange(at[0], at[1]); };
  ov.querySelector('.cancel').onclick = close;
  ov.addEventListener('mousedown', e => { if (e.target === ov) close(); });
  q.focus();

  q.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const my = ++seq;
      let d = { results: [] };
      try { d = await (await fetch('/api/cite/search?q=' + encodeURIComponent(q.value))).json(); } catch (e) { /* an empty list says so */ }
      if (my !== seq) return;
      res.innerHTML = d.results.map(r => `<button type="button" class="cite-dlg-res" data-key="${esc(r.key)}">
          <span class="cite-dlg-texts">${r.texts.slice(0, 3).map(t => `<i>${esc(t.text)}</i>`).join('')}</span>
          <span class="cite-dlg-meta">${r.translation ? '‘' + esc(r.translation) + '’ · ' : ''}${esc(r.label)}</span></button>`).join('');
    }, 250);
  });

  res.addEventListener('click', async e => {
    const b = e.target.closest('.cite-dlg-res'); if (!b) return;
    key = b.dataset.key;
    let d;
    try { d = await (await fetch('/api/cite/preview?key=' + encodeURIComponent(key))).json(); } catch (err) { return; }
    if (d.error) return;
    res.hidden = true; q.hidden = true; pick.hidden = false; ins.disabled = false;
    view.innerHTML = d.html;
    view.querySelector('.cite-n')?.remove(); view.querySelector('.cite-ref')?.remove(); view.querySelector('.cite-transl')?.remove();
    defaultTr = d.translation; trin.value = defaultTr;
    // the columns: the cells of each row, after the language label of a parallel example
    const cols = [];
    view.querySelectorAll('table tr').forEach(tr => {
      const lead = tr.closest('table').classList.contains('cite-fn-table') ? 1 : 0;
      [...tr.children].slice(lead).forEach((td, i) => { (cols[i] = cols[i] || []).push(td); td.dataset.col = i + 1; });
    });
    ncols = cols.length; sel = null; anchor = null;
    view.classList.toggle('cite-dlg-single', ncols < 2);
  });

  const paint = () => view.querySelectorAll('[data-col]').forEach(td => td.classList.toggle('cite-dlg-on', !!sel && +td.dataset.col >= sel[0] && +td.dataset.col <= sel[1]));
  view.addEventListener('click', e => {
    const td = e.target.closest('[data-col]'); if (!td || ncols < 2) return;
    const c = +td.dataset.col;
    if (sel && sel[0] === c && sel[1] === c) { sel = null; anchor = null; }               // the only column chosen, clicked again: the whole sentence
    else if (anchor === null || (sel && sel[0] !== sel[1])) { anchor = c; sel = [c, c]; } // a first click starts a portion
    else { sel = [Math.min(anchor, c), Math.max(anchor, c)]; anchor = null; }            // the next one ends it
    paint();
  });

  ins.onclick = () => {
    const parts = [key];
    if (sel && !(sel[0] === 1 && sel[1] === ncols)) parts.push('words=' + (sel[0] === sel[1] ? sel[0] : sel[0] + '-' + sel[1]));
    const tr = trin.value.trim();
    if (tr && tr !== defaultTr.trim()) parts.push('translation=' + tr.replace(/[{}]/g, ''));
    const code = '{{cite: ' + parts.join(' | ') + '}}';
    ov.remove();
    ta.focus(); ta.setSelectionRange(at[0], at[1]);
    insertAtCursor(ta, code);
  };
}
