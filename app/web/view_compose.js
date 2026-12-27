/* Writing mail: the app's own write window, for a new message, a reply, a reply to all, a forward and saved drafts.
   Send asks once more, then the app builds the finished email and the add-on gives it to Betterbird's own mail sender. No Betterbird window opens.
   The text area is a frame of its own in which nothing can run and nothing can be loaded: a quoted email cannot do anything here either. */

const ADDR_RE = /^[^@\s<>",;]+@[^@\s<>",;]+\.[^@\s<>",;]+$/;
const LIMITS = { files: 30, total: 14.5e6, people: 50 };   // the same limits the app enforces
const fileSize = n => (n >= 1e6 ? (n / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1e3)) + ' KB');
function bufToB64(buf) { const b = new Uint8Array(buf); let s = ''; for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000)); return btoa(s); }

/* Address box: typed addresses become chips; people you have written to or heard from are suggested as you type. */
function addrInput(getAccount, onChange, label) {
  const items = [];                                    // {addr, name, bad}
  const wrap = h('div', { class: 'chips', onclick: e => { if (e.target === wrap) inp.focus(); } });
  const inp = h('input', { type: 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': label });
  const drop = h('div', { class: 'suggest', hidden: true });
  let sugg = [], at = -1, seq = 0;
  const draw = () => {
    wrap.querySelectorAll('.chipaddr').forEach(x => x.remove());
    items.forEach((it, i) => wrap.insertBefore(h('span', { class: 'chipaddr' + (it.bad ? ' bad' : ''), title: it.bad ? 'This is not a valid address' : it.addr },
      it.name || it.addr, h('button', { type: 'button', class: 'x', 'aria-label': 'Remove ' + it.addr, onclick: () => { items.splice(i, 1); draw(); onChange?.(); inp.focus(); } }, '×')), inp));
  };
  const add = (addr, name) => {
    addr = addr.trim(); if (!addr) return;
    if (items.some(x => x.addr.toLowerCase() === addr.toLowerCase())) return;
    items.push({ addr, name: name || '', bad: !ADDR_RE.test(addr) });
  };
  function commit() {
    const t = inp.value; inp.value = '';
    t.split(/[,;\n]+/).map(x => x.trim()).filter(Boolean).forEach(part => {
      const found = part.match(/[^\s<>,;"'()]+@[^\s<>,;"'()]+/g);          // "Name <a@b.c>" or a bare address; anything else stays as a red chip
      if (found) found.forEach(x => add(x.replace(/[.]+$/, ''))); else add(part);
    });
    hide(); draw(); onChange?.();
  }
  const hide = () => { drop.hidden = true; sugg = []; at = -1; };
  const pick = c => { inp.value = ''; add(c.addr, c.name); hide(); draw(); onChange?.(); inp.focus(); };
  const showSugg = () => {
    drop.innerHTML = ''; if (!sugg.length) { drop.hidden = true; return; }
    sugg.forEach((c, i) => drop.append(h('div', { class: i === at ? 'on' : '', onmousedown: e => { e.preventDefault(); pick(c); } }, h('span', {}, c.name || c.addr), c.name ? h('span', { class: 'muted small' }, c.addr) : null)));
    drop.hidden = false;
  };
  const look = debounce(async () => {
    const q = inp.value.trim(), mine = ++seq; if (q.length < 2) { hide(); return; }
    try { const r = await api('contacts?account=' + encodeURIComponent(getAccount() || '') + '&q=' + encodeURIComponent(q)); if (mine !== seq) return; sugg = r.contacts.filter(c => !items.some(x => x.addr.toLowerCase() === c.addr.toLowerCase())); at = -1; showSugg(); } catch (e) { hide(); }
  }, 200);
  inp.addEventListener('input', () => { if (/[,;\n]\s*$/.test(inp.value)) commit(); else look(); onChange?.(); });
  inp.addEventListener('keydown', e => {
    if (!drop.hidden && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) { e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + sugg.length) % sugg.length; showSugg(); }
    else if (e.key === 'Enter' || e.key === ',' || e.key === ';') { if (!drop.hidden && at >= 0) { e.preventDefault(); pick(sugg[at]); } else if (inp.value.trim()) { e.preventDefault(); commit(); } }
    else if (e.key === 'Tab' && inp.value.trim()) { if (!drop.hidden && at >= 0) { e.preventDefault(); pick(sugg[at]); } else commit(); }
    else if (e.key === 'Escape' && !drop.hidden) { e.stopPropagation(); hide(); }
    else if (e.key === 'Backspace' && !inp.value && items.length) { items.pop(); draw(); onChange?.(); }
  });
  inp.addEventListener('blur', () => setTimeout(() => { if (inp.value.trim()) commit(); else hide(); }, 120));
  wrap.append(inp, drop); draw();
  return {
    el: wrap, inp,
    set(list) { items.length = 0; (list || []).forEach(x => (typeof x === 'string' ? add(x) : add(x.addr, x.name))); draw(); },
    add(addr, name) { add(addr, name); draw(); onChange?.(); },
    list() { if (inp.value.trim()) commit(); return items.map(x => ({ addr: x.addr, name: x.name })); },
    peek() { return items.map(x => (x.name ? `"${x.name.replace(/["\\]/g, '')}" <${x.addr}>` : x.addr)).concat(inp.value.trim() ? [inp.value.trim()] : []).join(', '); },   // looks without turning typed text into a chip
    anyBad() { this.list(); return items.some(x => x.bad); },
    focus() { inp.focus(); },
  };
}

/* ---------- the text editor ---------- */
const lines = (...w) => '<svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="none" aria-hidden="true">' + w.map(([x1, x2], i) => `<path d="M${x1} ${3.5 + i * 3}H${x2}"/>`).join('') + '</svg>';
const ICONS = {
  left: lines([2, 14], [2, 10], [2, 14], [2, 10]), center: lines([2, 14], [4, 12], [2, 14], [4, 12]), right: lines([2, 14], [6, 14], [2, 14], [6, 14]), justify: lines([2, 14], [2, 14], [2, 14], [2, 14]),
  indent: '<svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="none" aria-hidden="true"><path d="M7 3.5H14M7 8H14M7 12.5H14M2 5.5L4.5 8L2 10.5"/></svg>',
  outdent: '<svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="none" aria-hidden="true"><path d="M7 3.5H14M7 8H14M7 12.5H14M4.5 5.5L2 8L4.5 10.5"/></svg>',
  ul: '<svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="currentColor" aria-hidden="true"><path d="M6 3.5H14M6 8H14M6 12.5H14"/><g stroke="none"><circle cx="2.8" cy="3.5" r="1.3"/><circle cx="2.8" cy="8" r="1.3"/><circle cx="2.8" cy="12.5" r="1.3"/></g></svg>',
  ol: '<svg width="16" height="16" viewBox="0 0 16 16" stroke="currentColor" stroke-width="1.5" fill="currentColor" aria-hidden="true"><path d="M7 3.5H14M7 8H14M7 12.5H14"/><g stroke="none" font-size="5.5" font-family="sans-serif"><text x="1" y="5.5">1</text><text x="1" y="10">2</text><text x="1" y="14.5">3</text></g></svg>',
};
const FONTS = [['', 'Standard font'], ['Arial, Helvetica, sans-serif', 'Arial'], ['Calibri, Carlito, sans-serif', 'Calibri'], ['Georgia, serif', 'Georgia'], ['"Times New Roman", Times, serif', 'Times New Roman'], ['Verdana, Geneva, sans-serif', 'Verdana'], ['"Trebuchet MS", sans-serif', 'Trebuchet'], ['"Courier New", Courier, monospace', 'Fixed width']];
const BLOCKS = [['p', 'Paragraph'], ['h1', 'Heading 1'], ['h2', 'Heading 2'], ['h3', 'Heading 3'], ['pre', 'Preformatted']];
const SWATCHES = ['#000000', '#5f6b7a', '#b3261e', '#c2570c', '#a16207', '#15803d', '#0f766e', '#1d4ed8', '#6d28d9', '#be185d'];
const EMOJI = [...'😀😃😄😁😅😂🙂😉😊😍😘😋😎🤔😐😏😴😢😭😡😱🤗🤝👍👎👌👏🙏💪👋✌🤞❤💔🎉🎂🎁🎄☀🌧⭐🔥✨✅❌❗❓⏰📅📎📧📞📌💡💰🏠🚗✈☕🍕🍺'];
const SYMBOLS = [...'–—…•·©®™°±×÷≈≠≤≥€£¥¢§¶†‡←→↑↓½¼¾¹²³µπΩßäöüÄÖÜéèêëàâçñøåæœ¿¡«»„“”‚‘’'];

function mailEditor({ onChange, onFiles, onKey }) {
  const css = getComputedStyle(document.documentElement), c = k => css.getPropertyValue('--' + k).trim();
  const frame = h('iframe', { class: 'w-ed', sandbox: 'allow-same-origin', title: 'Message text' });
  frame.srcdoc = `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><style>
    html{height:100%;background:${c('panel')};color-scheme:${document.documentElement.dataset.mode === 'dark' ? 'dark' : 'light'}}
    body{min-height:calc(100% - 28px);box-sizing:border-box;margin:0;padding:14px 18px;font:15px/1.5 system-ui,"Segoe UI",sans-serif;color:${c('ink')};outline:0;overflow-wrap:anywhere}
    p{margin:0 0 .8em} a{color:${c('accent')}} img{max-width:100%;cursor:pointer} blockquote{margin:.4em 0;padding-left:.9em;border-left:3px solid ${c('accent')}} pre{white-space:pre-wrap} td,th{min-width:1em}
    [data-orig]{margin-top:1.2em;padding:10px 12px;background:#fff;color:#1b2733;border-radius:6px;color-scheme:light} [data-orig] a{color:#2457c5} [data-orig] img[data-remote]{min-width:18px;min-height:18px;background:#e8ecf1;border:1px dashed #a9b4c0}
    ::selection{background:${c('accent-soft')}}</style></head><body contenteditable="true" spellcheck="true"></body></html>`;
  let doc, win, ready; const loaded = new Promise(r => { ready = r; });
  const back = () => { frame.focus(); doc.body.focus({ preventScroll: true }); };      // the cursor goes back to where it was in the text
  const exec = (cmd, arg = null, asCss = false) => { back(); doc.execCommand('styleWithCSS', false, asCss); doc.execCommand(cmd, false, arg); state(); onChange(); };
  const insert = html => exec('insertHTML', html);

  // ----- toolbar -----
  const keep = e => e.preventDefault();            // pressing a button must not take the cursor out of the text
  const btn = (label, title, fn, cls = '') => { const b = h('button', { type: 'button', class: 'w-b ' + cls, title, 'aria-label': title, onmousedown: keep, onclick: fn }); if (label.startsWith('<')) b.innerHTML = label; else b.textContent = label; return b; };
  const toggles = {}, tog = (cmd, label, title, cls) => (toggles[cmd] = btn(label, title, () => exec(cmd), cls));
  const block = h('select', { title: 'Paragraph style', 'aria-label': 'Paragraph style', onchange: () => exec('formatBlock', block.value) }, BLOCKS.map(([v, l]) => h('option', { value: v }, l)));
  const font = h('select', { title: 'Font', 'aria-label': 'Font', onchange: () => (font.value ? exec('fontName', font.value) : exec('fontName', 'system-ui')) }, FONTS.map(([v, l]) => h('option', { value: v }, l)));
  const size = d => { const now = parseInt(doc.queryCommandValue('fontSize'), 10) || 3; exec('fontSize', String(Math.max(1, Math.min(7, now + d)))); };
  const grid = (list, fn, cls) => h('div', { class: 'w-grid ' + (cls || '') }, list.map(x => h('button', { type: 'button', onmousedown: keep, onclick: () => { closePop(); fn(x); } }, x)));
  const colours = (cmd, title) => e => popover(e.currentTarget, el => {
    const own = h('input', { type: 'color', 'aria-label': 'Another colour', onchange: () => { closePop(); exec(cmd, own.value, true); } });
    el.append(h('div', { class: 'small muted' }, title), h('div', { class: 'w-colours' }, SWATCHES.map(x => h('button', { type: 'button', style: 'background:' + x, title: x, 'aria-label': x, onmousedown: keep, onclick: () => { closePop(); exec(cmd, x, true); } })), own),
      h('button', { type: 'button', class: 'small ghost', onmousedown: keep, onclick: () => { closePop(); exec(cmd, cmd === 'foreColor' ? c('ink') : 'transparent', true); } }, 'None'));
  });
  function linkPop(anchor) {
    const sel = win.getSelection(), at = sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement)?.closest('a');
    popover(anchor, (el, close) => {
      const url = h('input', { type: 'text', placeholder: 'https://…', value: at?.getAttribute('href') || '', 'aria-label': 'Address' }), text = h('input', { type: 'text', placeholder: 'Text to show', value: at ? at.textContent : String(sel), 'aria-label': 'Text' });
      const add = () => {
        let u = url.value.trim(); if (!u) return;
        if (!/^(https?:|mailto:|tel:)/i.test(u)) u = /@/.test(u) && !/\//.test(u) ? 'mailto:' + u : 'https://' + u;
        if (at) { at.setAttribute('href', u); if (text.value.trim()) at.textContent = text.value; onChange(); }
        else insert(`<a href="${esc(u)}">${esc(text.value.trim() || u)}</a>&nbsp;`);
        close();
      };
      [url, text].forEach(i => i.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); add(); } }));
      el.append(h('div', { class: 'col w-pop' }, url, text, h('div', { class: 'row' }, h('button', { type: 'button', class: 'small primary', onclick: add }, at ? 'Change' : 'Add link'),
        at ? h('button', { type: 'button', class: 'small', onclick: () => { at.replaceWith(...at.childNodes); onChange(); close(); } }, 'Remove link') : null)));
      setTimeout(() => url.focus(), 0);
    });
  }
  function tablePop(anchor) {
    popover(anchor, (el, close) => {
      const r = h('input', { type: 'number', min: 1, max: 50, value: 3, 'aria-label': 'Rows' }), k = h('input', { type: 'number', min: 1, max: 12, value: 2, 'aria-label': 'Columns' });
      el.append(h('div', { class: 'col w-pop' }, h('label', { class: 'row' }, 'Rows', r), h('label', { class: 'row' }, 'Columns', k), h('button', { type: 'button', class: 'small primary', onclick: () => {
        const n = Math.min(50, Math.max(1, +r.value || 1)), m = Math.min(12, Math.max(1, +k.value || 1));
        insert('<div><table border="1" cellpadding="6" cellspacing="0" style="border-collapse:collapse;border:1px solid #9aa5b1"><tbody>' + ('<tr>' + '<td style="border:1px solid #9aa5b1"><br></td>'.repeat(m) + '</tr>').repeat(n) + '</tbody></table></div><p><br></p>'); close();
      } }, 'Add table')));
    });
  }
  const picIn = h('input', { type: 'file', accept: 'image/png,image/jpeg,image/gif,image/webp', multiple: true, hidden: true });
  picIn.onchange = guard(async () => { const l = [...picIn.files]; picIn.value = ''; await pictures(l); });
  async function pictures(list) {
    for (const f of list) {
      if (f.size > 8e6) throw new Error(`${f.name || 'This picture'} is ${fileSize(f.size)}. Pictures in the text can be up to 8 MB; attach it instead.`);
      const url = `data:${f.type};base64,${bufToB64(await f.arrayBuffer())}`, im = new Image();
      await new Promise((ok, no) => { im.onload = ok; im.onerror = () => no(new Error(`${f.name || 'This picture'} could not be read.`)); im.src = url; });
      insert(`<img src="${url}" alt="${esc(f.name || '')}" width="${Math.min(im.naturalWidth, 640)}">`);
    }
  }
  function picturePop(img) {
    const w0 = img.naturalWidth || 640, set = w => { img.removeAttribute('height'); img.setAttribute('width', Math.min(w, w0)); onChange(); closePop(); };
    popover(frame, el => el.append(h('div', { class: 'small muted' }, 'Picture'), h('div', { class: 'row' }, [['Small', 160], ['Medium', 320], ['Large', 640], ['Original', w0]].map(([l, w]) => h('button', { type: 'button', class: 'small', onclick: () => set(w) }, l)),
      h('button', { type: 'button', class: 'small', onclick: () => { img.remove(); onChange(); closePop(); } }, 'Remove'))));
    const r = frame.getBoundingClientRect(), p = img.getBoundingClientRect(), el = POP.el;
    if (el) { el.style.top = Math.max(r.top + 8, Math.min(r.top + p.top + 8, r.bottom - 90)) + 'px'; el.style.left = Math.min(r.left + p.left + 8, innerWidth - el.offsetWidth - 8) + 'px'; el.style.maxHeight = '200px'; }
  }
  const item = (label, fn) => h('button', { type: 'button', class: 'item', onmousedown: keep, onclick: fn }, label);
  const more = btn('Insert ▾', 'Insert a link, picture, table, line, character or HTML', e => { const a = e.currentTarget; popover(a, (el, close) => el.append(
    item('Link…', () => { close(); linkPop(a); }), item('Picture…', () => { close(); picIn.click(); }), item('Table…', () => { close(); tablePop(a); }), item('Horizontal line', () => { close(); exec('insertHorizontalRule'); }),
    item('Special character…', () => { close(); popover(a, p => p.append(grid(SYMBOLS, x => exec('insertText', x)))); }), item('HTML…', () => { close(); htmlBox(); }))); }, 'txt');
  function htmlBox() {
    const ta = h('textarea', { rows: 10, spellcheck: 'false', style: 'font-family:monospace', placeholder: '<p>Your HTML</p>' });
    modal('Insert HTML', h('div', { class: 'col' }, ta, h('div', { class: 'small muted' }, 'Scripts, forms and style sheets are taken out when the email is sent.')), [{ label: 'Cancel' }, { label: 'Insert', cls: 'primary', run: () => insert(ta.value) }], false, { stack: true });
    setTimeout(() => ta.focus(), 30);
  }
  const align = [['justifyLeft', 'left', 'Left'], ['justifyCenter', 'center', 'Centre'], ['justifyRight', 'right', 'Right'], ['justifyFull', 'justify', 'Justify']];
  const alignBtn = btn(ICONS.left, 'Align', e => popover(e.currentTarget, (el, close) => el.append(...align.map(([cmd, ic, l]) => { const b = item('', () => { exec(cmd, null, true); alignBtn.innerHTML = ICONS[ic]; close(); }); b.innerHTML = ICONS[ic] + ' ' + l; return b; }))));
  const sep = () => h('span', { class: 'w-sep' });
  const bar = h('div', { class: 'w-bar', role: 'toolbar', 'aria-label': 'Formatting' }, block, font,
    btn('A', 'Text colour', colours('foreColor', 'Text colour'), 'w-ink'), btn('A', 'Highlight', colours('hiliteColor', 'Highlight'), 'w-mark'), btn('A−', 'Smaller', () => size(-1)), btn('A+', 'Bigger', () => size(1)), sep(),
    tog('bold', 'B', 'Bold (Ctrl+B)', 'b'), tog('italic', 'I', 'Italic (Ctrl+I)', 'i'), tog('underline', 'U', 'Underline (Ctrl+U)', 'u'), tog('strikeThrough', 'S', 'Strikethrough', 's'), btn('T̶', 'Remove formatting', () => { exec('removeFormat'); exec('formatBlock', 'p'); }), sep(),
    tog('insertUnorderedList', ICONS.ul, 'Bulleted list'), tog('insertOrderedList', ICONS.ol, 'Numbered list'), btn(ICONS.outdent, 'Less indent', () => exec('outdent')), btn(ICONS.indent, 'More indent', () => exec('indent')), alignBtn, sep(),
    btn('🔗', 'Link (Ctrl+K)', e => linkPop(e.currentTarget)), btn('🖼', 'Picture', () => picIn.click()), btn('☺', 'Emoji', e => popover(e.currentTarget, el => el.append(grid(EMOJI, x => exec('insertText', x), 'big')))), more, sep(),
    btn('↶', 'Undo (Ctrl+Z)', () => exec('undo')), btn('↷', 'Redo (Ctrl+Y)', () => exec('redo')), picIn);
  function state() {
    for (const [cmd, b] of Object.entries(toggles)) b.classList.toggle('on', !!doc.queryCommandState(cmd));
    const v = String(doc.queryCommandValue('formatBlock')).toLowerCase(); block.value = BLOCKS.some(([x]) => x === v) ? v : 'p';
    const f = String(doc.queryCommandValue('fontName')).split(',')[0].replace(/["']/g, '').toLowerCase(); font.value = (FONTS.find(([x]) => x && x.split(',')[0].replace(/"/g, '').toLowerCase() === f) || [''])[0];
  }

  frame.addEventListener('load', () => {
    if (doc === frame.contentDocument) return;
    doc = frame.contentDocument; win = frame.contentWindow;
    doc.execCommand('defaultParagraphSeparator', false, 'p');
    doc.addEventListener('input', () => onChange()); doc.addEventListener('selectionchange', () => state());
    doc.addEventListener('mousedown', () => closePop());
    doc.addEventListener('click', e => { const a = e.target.closest?.('a'); if (a) e.preventDefault(); if (e.target.tagName === 'IMG') picturePop(e.target); });
    doc.addEventListener('keydown', e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); linkPop(bar); } else onKey(e); });
    doc.addEventListener('paste', e => { const fs = [...(e.clipboardData?.files || [])]; if (fs.length && !e.clipboardData.types.includes('text/html')) { e.preventDefault(); const pics = fs.filter(f => /^image\/(png|jpeg|gif|webp)$/.test(f.type)); guard(pictures)(pics); const rest = fs.filter(f => !pics.includes(f)); if (rest.length) onFiles(rest); } });
    doc.addEventListener('dragover', e => { if ([...(e.dataTransfer?.types || [])].includes('Files')) e.preventDefault(); });
    doc.addEventListener('drop', e => { const fs = [...(e.dataTransfer?.files || [])]; if (!fs.length) return; e.preventDefault(); const pics = fs.filter(f => /^image\/(png|jpeg|gif|webp)$/.test(f.type)); guard(pictures)(pics); const rest = fs.filter(f => !pics.includes(f)); if (rest.length) onFiles(rest); });
    ready();
  });
  const own = () => { const out = []; for (const n of doc.body.childNodes) { if (n.nodeType === 1 && (n.hasAttribute('data-sig') || n.hasAttribute('data-orig'))) break; out.push(n); } return out; };   // what you wrote: everything above the signature and the quoted email
  return {
    frame, bar, loaded,
    get html() {
      const d = doc.body.cloneNode(true), look = win.getComputedStyle(doc.body);
      // Chrome puts lists and tables inside a paragraph, which is not valid and shows differently in other mail programs: take the paragraph away there
      d.querySelectorAll('p').forEach(p => { if (p.querySelector('ul,ol,table,div,p,h1,h2,h3,pre,blockquote,hr')) p.replaceWith(...p.childNodes); });
      // The colours and font of this window are how the app looks, not part of the email: light text from a dark theme would be invisible to the reader
      const mine = [['color', look.color], ['background-color', win.getComputedStyle(doc.documentElement).backgroundColor], ['background-color', 'transparent'], ['font-size', look.fontSize], ['font-family', look.fontFamily], ['font-family', 'system-ui'], ['caret-color', look.color]];
      d.querySelectorAll('[style]').forEach(e => { if (e.closest('[data-orig]')) return; for (const [k, v] of mine) if (e.style.getPropertyValue(k) === v) e.style.removeProperty(k); if (!e.getAttribute('style')) e.removeAttribute('style'); });
      d.querySelectorAll('font[face="system-ui"]').forEach(e => { e.removeAttribute('face'); if (!e.attributes.length) e.replaceWith(...e.childNodes); });
      return d.innerHTML;
    },
    set html(v) { doc.body.innerHTML = v; },
    get ownText() { const d = doc.createElement('div'); own().forEach(n => d.append(n.cloneNode(true))); d.style.cssText = 'position:absolute;left:-9999px'; doc.body.append(d); const t = d.innerText; d.remove(); return t.replace(/\u00a0/g, ' ').replace(/\n{3,}/g, '\n\n').trim(); },
    setOwnText(v) { const old = own(), first = doc.body.firstChild, d = doc.createDocumentFragment(); String(v || '').split(/\n{2,}/).filter(Boolean).forEach(par => { const p = doc.createElement('p'); par.split('\n').forEach((l, i) => { if (i) p.append(doc.createElement('br')); p.append(l); }); d.append(p); }); doc.body.insertBefore(d, first); old.forEach(n => n.remove()); onChange(); },
    get signature() { return doc.body.querySelector('[data-sig]'); },
    hasText() { return !!doc.body.innerText.trim() || !!doc.body.querySelector('img'); },
    spell(on) { doc.body.spellcheck = on; },
    focus() { win.focus(); doc.body.focus(); const r = doc.createRange(), first = doc.body.firstChild; if (first && !this._placed) { r.setStart(first, 0); r.collapse(true); const s = win.getSelection(); s.removeAllRanges(); s.addRange(r); this._placed = true; } },
  };
}

/* ---------- the write window ---------- */
const COMPOSE_LABEL = { new: 'New message', reply: 'Reply', replyAll: 'Reply to all', forward: 'Forward' };
const sigOf = acct => { const r = S.st.settings.reply || {}, x = (r.signatures || {})[acct]; return (x != null && String(x).trim() ? x : r.signature || '').trim(); };
const sigHtml = s => (s ? `<div data-sig="1"><br>${esc(s).replace(/\n/g, '<br>')}</div>` : '');
const parsePeople = s => String(s || '').split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(x => x.trim()).filter(Boolean).map(x => { const m = x.match(/^"?([^"<]*?)"?\s*<([^>]+)>$/); return m ? { addr: m[2].trim(), name: m[1].trim() } : { addr: x, name: '' }; });

/* o: { kind: 'new'|'reply'|'replyAll'|'forward', m: the message being answered (not for 'new'), draft: a saved draft to continue, to, from, subject, text: what to start with,
   answer: 'accepted' | 'tentative' | 'declined', the answer to the invitation in m, onSent: called once it was sent } */
async function composer(o = {}) {
  const kind = o.kind || 'new', m = o.m || null, dr = o.draft || null, refId = m?.id || dr?.ref_id || 0;
  const account = dr?.account || m?.account || curProfile() || firstProfile() || '';
  const start = await api('write/start?' + new URLSearchParams(kind === 'new' || dr ? { kind: 'new', account, alias: dr ? '' : curAlias() } : { kind, id: m.id }));
  const opts = { reply_to: '', plain: false, receipt: false, dsn: false, priority: '', answer: o.answer || '', ...(dr?.opts || {}) };
  let draftId = dr?.id || 0, saved = null, finished = false, sending = false, M = null, maybeSent = false;
  let files = (dr?.files || []).map(f => ({ name: f.name, type: f.type || 'application/octet-stream', size: f.size, b64: f.b64 || '' })).concat(dr ? [] : start.files.map(f => ({ name: f.name, type: f.type, size: f.size, original: f.index })));

  // ----- who -----
  const from = h('select', { 'aria-label': 'From' }), note = h('div', { class: 'small', role: 'status', style: 'color:var(--bad)', hidden: true });
  let senders = [];
  const fillFrom = (list, want) => { senders = list; from.innerHTML = ''; list.forEach(x => from.append(h('option', { value: x.email }, x.name ? `${x.name} <${x.email}>` : x.email))); if (!list.length) from.append(h('option', { value: '' }, 'Betterbird is not connected yet')); if (list.some(x => x.email === want)) from.value = want; };
  let lastFrom = ''; try { lastFrom = localStorage.getItem('writeFrom') || ''; } catch (e) {}
  const profileOf = email => senders.find(x => x.email === email)?.profile || account;
  fillFrom(start.senders, dr?.from || start.senders.find(x => x.email === (o.from || '').toLowerCase())?.email || (kind === 'new' && !curProfile() && start.senders.some(x => x.email === lastFrom) ? lastFrom : start.from));
  const ins = {}, rows = {};
  for (const [k, label] of [['to', 'To'], ['cc', 'Cc'], ['bcc', 'Bcc'], ['reply_to', 'Reply-To']]) { ins[k] = addrInput(() => '', () => touch(), label); rows[k] = h('div', { class: 'cmp-row', hidden: k !== 'to' }, h('label', {}, label), ins[k].el); }
  ins.to.set(dr ? parsePeople(dr.to) : o.to || start.to); ins.cc.set(dr ? parsePeople(dr.cc) : start.cc); ins.bcc.set(dr ? parsePeople(dr.bcc) : []); ins.reply_to.set(parsePeople(opts.reply_to));
  const links = h('div', { class: 'cmp-links' });
  const drawLinks = () => { links.innerHTML = ''; [['cc', 'Cc'], ['bcc', 'Bcc'], ['reply_to', 'Reply-To']].forEach(([k, l]) => { if (rows[k].hidden) links.append(h('a', { href: '#', onclick: e => { e.preventDefault(); rows[k].hidden = false; drawLinks(); ins[k].focus(); } }, l)); }); };
  ['cc', 'bcc', 'reply_to'].forEach(k => { if (ins[k].peek()) rows[k].hidden = false; }); drawLinks();
  const subj = h('input', { type: 'text', value: dr ? dr.subject : o.subject || start.subject, maxlength: 900, 'aria-label': 'Subject' });
  subj.addEventListener('input', () => touch());

  // ----- text -----
  const onKey = e => { const k = e.key.toLowerCase(), mod = e.ctrlKey || e.metaKey; if (mod && k === 'enter') { e.preventDefault(); guard(send)(); } else if (mod && k === 's') { e.preventDefault(); guard(saveNow)(); } else if (k === 'escape') closePop(); };
  const ed = mailEditor({ onChange: () => touch(), onFiles: l => guard(addFiles)(l), onKey });
  let sigNow = sigOf(profileOf(from.value));
  from.onchange = () => {   // another sender, another signature: only if you did not change it
    const s = ed.signature, was = sigNow; sigNow = sigOf(profileOf(from.value));
    if (s && s.innerText.trim() === was) { const t = document.createElement('template'); t.innerHTML = sigHtml(sigNow); const n = t.content.firstChild; if (n) s.replaceWith(ed.frame.contentDocument.importNode(n, true)); else s.remove(); }
    note.hidden = true; touch();
  };

  // ----- attachments -----
  const strip = h('div', { class: 'row w-files' }), fileIn = h('input', { type: 'file', multiple: true, hidden: true }), total = () => files.reduce((n, f) => n + f.size, 0);
  const drawFiles = () => {
    strip.innerHTML = ''; strip.hidden = !files.length;
    files.forEach((f, i) => strip.append(h('span', { class: 'attach', title: f.name }, '📎 ' + f.name, h('span', { class: 'muted' }, fileSize(f.size)), h('button', { type: 'button', 'aria-label': 'Remove ' + f.name, onclick: () => { files.splice(i, 1); drawFiles(); touch(); } }, '×'))));
    if (files.length) strip.append(h('span', { class: 'small muted' }, `${files.length} file${files.length > 1 ? 's' : ''}, ${fileSize(total())} of ${fileSize(LIMITS.total)}`));
  };
  async function addFiles(list) {
    for (const f of list) {
      if (files.length >= LIMITS.files) throw new Error(`At most ${LIMITS.files} files per message.`);
      if (total() + f.size > LIMITS.total) throw new Error(`${f.name} does not fit: attachments together can be at most ${fileSize(LIMITS.total)}. Share a link to it instead.`);
      files.push({ name: f.name, type: f.type || 'application/octet-stream', size: f.size, b64: bufToB64(await f.arrayBuffer()) });
    }
    drawFiles(); touch();
  }
  fileIn.onchange = guard(async () => { const l = [...fileIn.files]; fileIn.value = ''; await addFiles(l); });

  // ----- drafts -----
  const status = h('span', { class: 'small muted' });
  const snapshot = () => JSON.stringify([from.value, ...['to', 'cc', 'bcc', 'reply_to'].map(k => ins[k].peek()), subj.value, ed.html, opts, files.map(f => f.name + f.size)]);
  const dirty = () => saved !== null && snapshot() !== saved;
  function touch() { if (saved !== null) status.textContent = 'Not saved yet'; }
  async function save(silent) {
    const b = { account: profileOf(from.value), kind, ref_id: refId, from: from.value, to: ins.to.peek(), cc: ins.cc.peek(), bcc: ins.bcc.peek(), subject: subj.value, html: ed.html, ...opts, reply_to: ins.reply_to.peek() };
    if (draftId) b.id = draftId;
    if (!silent) { b.attachments = files.filter(f => f.original === undefined).map(f => ({ name: f.name, type: f.type, b64: f.b64 })); b.original_files = files.filter(f => f.original !== undefined).map(f => f.original); }
    const snap = snapshot(), r = await api('drafts/save', { body: b });
    draftId = r.id; saved = snap; status.textContent = 'Draft saved ' + new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }); refreshDrafts();
  }
  async function saveNow() { await save(false); toast('Draft saved'); }
  const timer = setInterval(() => {
    if (finished || sending || !M || !M.box.isConnected) return;
    if (dirty() && !files.length) save(true).catch(() => {});
    if (!senders.length && S.st.betterbird?.identities?.length) api('write/start?kind=new&account=' + encodeURIComponent(account)).then(s => fillFrom(s.senders, s.from)).catch(() => {});   // Betterbird was opened meanwhile
  }, 15000);
  const dropDraft = async () => { if (draftId) { try { await api('drafts/' + draftId, { method: 'DELETE' }); } catch (e) {} draftId = 0; refreshDrafts(); } };
  function discard() {
    modal('Discard this message?', h('div', {}, draftId ? 'The message and its saved draft are deleted from this app. Nothing was sent.' : 'The message is thrown away. Nothing was saved or sent.'),
      [{ label: 'Keep writing' }, { label: 'Discard', cls: 'primary', run: async () => { finished = true; await dropDraft(); M.close(); } }], false, { stack: true });
  }
  function guardClose() {
    if (sending) { toast('It is being sent. One moment.'); return false; }
    if (finished || !dirty()) return true;
    modal('Save this message as a draft?', h('div', {}, draftId ? 'You have changes that are not saved. Your last saved draft stays in Drafts if you discard them.' : 'It has not been saved yet.'),
      [{ label: 'Keep writing' }, { label: draftId ? 'Discard changes' : 'Discard', run: () => { finished = true; M.close(); } }, { label: 'Save draft and close', cls: 'primary', run: async () => { await save(false); finished = true; M.close(); } }], false, { stack: true });
    return false;
  }

  // ----- sending: one question, then the finished email goes to Betterbird -----
  const say = (text, extra) => { note.hidden = !text; note.innerHTML = ''; if (text) note.append(text, ...(extra ? [' ', extra] : [])); };
  function problem() {
    const bb = S.st.betterbird || {};
    if (!bb.connected) return ['Betterbird is not connected, so nothing can be sent now. What you write is safe: save it as a draft if you want to finish later.', h('button', { type: 'button', class: 'small', onclick: guard(async () => { const r = await api('betterbird/open', { body: {} }); toast(r.message || 'Opening Betterbird'); }) }, 'Open Betterbird')];
    if (!bb.send_ready) return [addonProblem(bb), h('button', { type: 'button', class: 'small', onclick: guard(saveAddon) }, 'Save the add-on to Downloads')];
    return null;
  }
  async function send() {
    if (sending || finished) return;
    await refresh(false);
    const p = problem(); if (p) { say(...p); throw new Error(p[0]); }
    if (!senders.length) { const s = await api('write/start?kind=new&account=' + encodeURIComponent(account)); fillFrom(s.senders, s.from); }
    const who = { to: ins.to.list(), cc: ins.cc.list(), bcc: ins.bcc.list() }, rt = ins.reply_to.list(), n = who.to.length + who.cc.length + who.bcc.length;
    if (['to', 'cc', 'bcc', 'reply_to'].some(k => ins[k].anyBad())) throw new Error('One of the addresses (in red) is not valid. Fix or remove it.');
    if (!n) { ins.to.focus(); throw new Error('Type who it goes to.'); }
    if (n > LIMITS.people) throw new Error(`At most ${LIMITS.people} recipients per message.`);
    if (!from.value) throw new Error('Choose who it is from.');
    if (rt.length > 1) throw new Error('Only one Reply-To address, please.');
    // exactly what is shown in the question is what is sent
    const body = { kind, ref_id: refId, from: from.value, ...who, reply_to: rt, subject: subj.value.trim(), html: ed.html, plain: opts.plain, receipt: opts.receipt, dsn: opts.dsn, priority: opts.priority, answer: opts.answer,
      attachments: files.filter(f => f.original === undefined).map(f => ({ name: f.name, type: f.type, b64: f.b64 })), original_files: files.filter(f => f.original !== undefined).map(f => f.original), confirmed: true };
    const show = l => l.map(x => (x.name ? `${x.name} <${x.addr}>` : x.addr)).join(', '), row = (k, v) => (v ? [h('dt', {}, k), h('dd', {}, v)] : []);
    const warn = [];
    if (maybeSent) warn.push('An earlier try may already have been sent. Look in Sent first, or they may get it twice.');
    if (!body.subject) warn.push('There is no subject.');
    if (!ed.hasText() && !files.length) warn.push('The message is empty.');
    if (!files.length && /\b(attach(ed|ment|ing)?|enclosed|anbei|anhang|angehängt|adjunt[oa]|ci-joint|pièce jointe|in bijlage|bijgevoegd|allegat[oi])\b/i.test(subj.value + ' ' + ed.ownText)) warn.push('You mention an attachment, but there is none.');
    const extra = [opts.priority && opts.priority + ' priority', opts.receipt && 'asks for a read receipt', opts.dsn && 'asks for a delivery notice', opts.plain && 'plain text only'].filter(Boolean).join(', ');
    modal('Send this?', h('div', { class: 'col' }, h('dl', { class: 'w-sum' }, ...row('From', from.selectedOptions[0].textContent), ...row('To', show(who.to)), ...row('Cc', show(who.cc)), ...row('Bcc', show(who.bcc)), ...row('Reply-To', show(rt)), ...row('Subject', body.subject || '(no subject)'), ...row('Invitation', opts.answer && `your answer is: ${ANSWER[opts.answer][1].toLowerCase()}`),
      ...row('Attached', files.map(f => `${f.name} (${fileSize(f.size)})`).join(', ')), ...row('Options', extra)),
      warn.map(w => h('div', { class: 'banner' }, w)), h('div', { class: 'small muted' }, 'It is sent through Betterbird right away. A sent email cannot be taken back.')),
      [{ label: 'Keep writing' }, { label: 'Send', cls: 'primary w-send-yes', run: () => deliver(body) }], false, { stack: true, sticky: true });
    setTimeout(() => $('.w-send-yes')?.focus(), 30);
  }
  async function deliver(body) {
    sending = true; say('');
    try {
      status.textContent = 'Sending…'; $('.w-send-yes').textContent = 'Sending…';
      if (dirty() || !draftId) await save(false).catch(() => {});      // so that nothing is lost, whatever happens now. It is deleted once the message was sent
      const { id } = await api('send', { body: { ...body, draft: draftId } });
      let st = { state: 'queued' }, misses = 0;
      while (['queued', 'delivered', 'claimed'].includes(st.state)) {
        await new Promise(r => setTimeout(r, 400));
        try { st = await api('send/status?id=' + encodeURIComponent(id)); misses = 0; } catch (e) { if (++misses > 25) st = { state: 'unknown', message: 'The app stopped answering. Look in Sent before you send this again.' }; }
      }
      if (st.state === 'done') {
        try { localStorage.setItem('writeFrom', body.from); } catch (e) {}
        finished = true; const n = body.to.length + body.cc.length + body.bcc.length, first = (body.to[0] || body.cc[0] || body.bcc[0]);
        toast(`Sent to ${first.name || first.addr}${n > 1 ? ` and ${n - 1} more` : ''}`); refreshDrafts(); M.close(); o.onSent?.(); return;
      }
      maybeSent = st.state === 'unknown'; status.textContent = maybeSent ? 'Not sure if it was sent' : 'Not sent'; say(st.message); toast(st.message, true);
    } catch (e) { status.textContent = 'Not sent'; say(e.message); toast(e.message, true); } finally { sending = false; }
  }

  // ----- help with a reply: ready-made replies and the AI on this computer -----
  let help = null;
  if (m && kind !== 'new') {
    const R = S.st.settings.reply || {}, pick = h('select', { 'aria-label': 'Ready-made reply' }, h('option', { value: '' }, 'Insert a ready-made reply…')), said = h('input', { type: 'text', placeholder: 'What should it say? (optional) e.g. "yes, but not before Friday"' });
    const tone = h('select', { 'aria-label': 'Tone' }, [['friendly', 'Friendly'], ['formal', 'Formal'], ['brief', 'Brief'], ['neutral', 'Neutral']].map(([v, l]) => h('option', { value: v, selected: v === (R.tone || 'friendly') }, l))), info = h('span', { class: 'small muted' });
    let tpls = []; api('reply/templates?id=' + m.id).then(r => { tpls = r.templates; const g = {}; tpls.forEach(t => (g[t.group || 'Other'] ||= []).push(t)); Object.entries(g).forEach(([k, l]) => pick.append(h('optgroup', { label: k }, l.map(t => h('option', { value: t.id }, (t.mine ? '★ ' : '') + t.name))))); }).catch(() => {});
    const bare = t => { const g = (R.signature || '').trim(); return g && t.endsWith(g) ? t.slice(0, -g.length).trimEnd() : t; };   // the signature is there already
    pick.onchange = () => { const t = tpls.find(x => x.id === pick.value); if (t) ed.setOwnText([ed.ownText, bare(t.text)].filter(Boolean).join('\n\n')); pick.value = ''; };
    const all = [], ai = (label, action, cls = 'small') => { const b = h('button', { type: 'button', class: cls, onclick: guard(async () => {
      all.forEach(x => { x.disabled = true; }); info.textContent = 'Thinking… (the AI on this computer, up to a minute)';
      try { const r = await api('reply/ai', { body: { id: m.id, action, instruction: said.value, tone: tone.value, current: ed.ownText } }); ed.setOwnText(bare(r.text)); info.textContent = `Written by ${r.model} on this computer. Read it before you send.`; }
      catch (e) { info.textContent = ''; throw e; } finally { all.forEach(x => { x.disabled = false; }); }
    }) }, label); all.push(b); return b; };
    help = h('div', { class: 'w-help col', hidden: true }, h('div', { class: 'row nowrap' }, pick, tone, said, ai('Write with local AI', 'draft', 'small primary nowrap')), h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Fix my text:'), ai('Polish', 'polish'), ai('Shorter', 'shorter'), ai('More formal', 'formal'), ai('Friendlier', 'friendly'), info));
  }

  // ----- the window -----
  const check = (label, k) => { const i = h('input', { type: 'checkbox', checked: opts[k], onchange: () => { opts[k] = i.checked; if (k === 'plain') ed.bar.classList.toggle('off', i.checked); touch(); } }); return h('label', { class: 'item chk' }, i, label); };
  const optBtn = h('button', { type: 'button', onclick: () => popover(optBtn, el => {
    const pr = h('select', { 'aria-label': 'Priority', onchange: () => { opts.priority = pr.value; touch(); } }, [['highest', 'Highest'], ['high', 'High'], ['', 'Normal'], ['low', 'Low'], ['lowest', 'Lowest']].map(([v, l]) => h('option', { value: v, selected: v === opts.priority }, l)));
    el.append(h('label', { class: 'item row' }, 'Priority', pr), check('Ask for a read receipt', 'receipt'), check('Ask for a delivery notice', 'dsn'), check('Send as plain text only', 'plain'));
  }) }, 'Options ▾');
  let spell = true; const spellBtn = h('button', { type: 'button', class: 'on', 'aria-pressed': 'true', title: 'Underline spelling mistakes while you type', onclick: () => { spell = !spell; ed.spell(spell); subj.spellcheck = spell; spellBtn.classList.toggle('on', spell); spellBtn.setAttribute('aria-pressed', spell); } }, 'Spelling');
  const helpBtn = help ? h('button', { type: 'button', onclick: () => { help.hidden = !help.hidden; helpBtn.classList.toggle('on', !help.hidden); } }, 'Help me write') : null;
  const tools = h('div', { class: 'w-tools' }, h('button', { type: 'button', class: 'primary', title: 'Send (Ctrl+Enter)', onclick: guard(send) }, '➤ Send'), h('button', { type: 'button', title: 'Save as a draft (Ctrl+S)', onclick: guard(saveNow) }, 'Save'),
    h('button', { type: 'button', onclick: () => fileIn.click() }, '📎 Attach'), h('button', { type: 'button', onclick: () => contactsBox(ins, k => { rows[k].hidden = false; drawLinks(); }) }, 'Contacts'), spellBtn, helpBtn, optBtn, h('span', { class: 'spacer' }), h('button', { type: 'button', class: 'ghost', onclick: discard }, 'Discard'), fileIn);
  const box = h('div', { class: 'w' }, tools, h('div', { class: 'w-head' }, h('div', { class: 'cmp-row' }, h('label', {}, 'From'), h('div', { class: 'w-from' }, from, links)), rows.to, rows.cc, rows.bcc, rows.reply_to, h('div', { class: 'cmp-row' }, h('label', {}, 'Subject'), subj), note, help), ed.bar, ed.frame, strip, h('div', { class: 'w-foot' }, status));
  box.addEventListener('keydown', onKey);
  box.addEventListener('dragover', e => { if ([...(e.dataTransfer?.types || [])].includes('Files')) { e.preventDefault(); box.classList.add('drop-on'); } });
  box.addEventListener('dragleave', e => { if (!box.contains(e.relatedTarget)) box.classList.remove('drop-on'); });
  box.addEventListener('drop', guard(async e => { e.preventDefault(); box.classList.remove('drop-on'); await addFiles([...(e.dataTransfer?.files || [])]); }));
  M = modal(COMPOSE_LABEL[kind] + (subj.value ? ` · ${subj.value.slice(0, 70)}` : ''), box, [], true, { sticky: true, guardClose, onclose: () => { clearInterval(timer); closePop(); } });
  M.box.classList.add('write');
  await ed.loaded;
  ed.html = dr ? dr.html || '<p><br></p>' : o.text ? `<p>${esc(o.text)}</p>` + sigHtml(sigNow) : '<p><br></p>' + sigHtml(sigNow) + (start.quote || '');
  ed.bar.classList.toggle('off', opts.plain); drawFiles();
  if (!dr && start.from_note) say(start.from_note);
  const p = problem(); if (p) say(...p);
  saved = snapshot(); status.textContent = dr ? 'Draft' : '';
  setTimeout(() => (kind === 'new' && !dr || kind === 'forward' ? ins.to.inp : ed).focus(), 40);
  return M;
}

/* People you wrote to or heard from, from your own mail. Click To, Cc or Bcc to add one. */
async function contactsBox(ins, reveal) {
  const q = h('input', { type: 'search', placeholder: 'Search names and addresses', 'aria-label': 'Search' }), list = h('div', { class: 'w-contacts' });
  const load = guard(async () => {
    const r = await api('contacts?all=1&q=' + encodeURIComponent(q.value.trim()));
    list.innerHTML = ''; if (!r.contacts.length) list.append(h('div', { class: 'muted' }, 'Nobody found.'));
    r.contacts.forEach(c => list.append(h('div', { class: 'row' }, h('div', { class: 'who' }, h('div', {}, c.name || c.addr), c.name ? h('div', { class: 'small muted' }, c.addr) : null), [['to', 'To'], ['cc', 'Cc'], ['bcc', 'Bcc']].map(([k, l]) => { const b = h('button', { type: 'button', class: 'small', onclick: () => { ins[k].add(c.addr, c.name); reveal(k); b.textContent = l + ' ✓'; } }, l); return b; }))));
  });
  q.addEventListener('input', debounce(load, 200));
  modal('Contacts', h('div', { class: 'col' }, q, list), [{ label: 'Done', cls: 'primary' }], false, { stack: true });
  await load(); q.focus();
}

const writeNew = (o = {}) => composer({ kind: 'new', ...o });

/* Continue a saved draft. A reply or forward draft needs the message it answers; if that is gone it is opened as a new message. */
async function composeDraft(d) {
  if (d.kind !== 'new' && d.ref_id) {
    try { const m = await api(`message?id=${d.ref_id}&remote=0`); return composer({ kind: d.kind, m, draft: d }); }
    catch (e) { toast('The message this draft answers is no longer here. Opening it as a new message.', true); }
  }
  return composer({ kind: 'new', draft: { ...d, ref_id: 0, opts: { ...d.opts, answer: '' } } });   // without the invitation there is nothing to answer
}
