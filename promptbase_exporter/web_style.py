"""The web UI's style sheet, apart from its colours (see ``theme.py``)."""

from __future__ import annotations

WEB_STYLE = """
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; scrollbar-gutter: stable; scroll-padding-bottom: 6rem; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--text);
  font: 1rem/1.55 var(--sans);
}
h1, h2, h3, p, fieldset, pre { margin: 0; }
h1 { font-size: 1.25rem; line-height: 1.3; letter-spacing: -0.01em; }
h2 { font-size: 1.375rem; line-height: 1.3; letter-spacing: -0.01em; }
h3 { font-size: 1.0625rem; margin-top: 1.5rem; }
a { color: var(--link); text-underline-offset: 0.18em; }
code, pre { font-family: var(--mono); font-size: 0.875rem; overflow-wrap: anywhere; }
:focus-visible { outline: 2px solid var(--link); outline-offset: 2px; }

.top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.75rem 1.5rem;
  max-width: 84rem;
  margin: 0 auto;
  padding: 1rem 1.5rem;
}
body:not(:has(.with-outcome)) .top { max-width: 50rem; }
.brand { display: flex; align-items: center; gap: 0.75rem; margin-right: auto; }
.icon { flex: none; width: 2rem; height: 2rem; }
.icon rect { fill: var(--button); }
.icon path { stroke: var(--mark); stroke-width: 1.6; }
.theme { display: flex; align-items: center; gap: 0.6rem; }
.theme label { margin: 0; color: var(--muted); font-weight: 400; }
.theme select { width: auto; min-width: 8.5rem; }

main { max-width: 84rem; margin: 0 auto; padding: 0.5rem 1.5rem 3rem; }
main:not(.with-outcome) { max-width: 50rem; }
main.with-outcome { display: grid; gap: 1.25rem; align-items: start; }

form, .notice {
  min-width: 0;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 12px;
}
form { container-type: inline-size; view-transition-name: export-form; }
.fields { padding: 1.5rem 1.5rem 0.5rem; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 1rem; }
.full { grid-column: 1 / -1; }
label, legend { display: block; margin-bottom: 0.35rem; font-weight: 600; font-size: 0.9375rem; }
.hint { margin-top: 0.35rem; color: var(--muted); font-size: 0.875rem; }
input, select {
  width: 100%;
  min-height: 2.625rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--field);
  border-radius: 7px;
  background: var(--panel);
  color: var(--text);
  font: inherit;
  transition: border-color 0.15s;
}
input:hover, select:hover { border-color: var(--link); }
input:focus-visible, select:focus-visible { outline-offset: 0; border-color: var(--link); }
::placeholder { color: var(--muted); opacity: 1; }
input[type="checkbox"] {
  flex: none;
  width: 1.125rem;
  min-height: 0;
  height: 1.125rem;
  margin: 0;
  accent-color: var(--link);
}

details { margin-top: 1rem; border-top: 1px solid var(--line); }
.grid + details { margin-top: 1.5rem; }
summary {
  margin: 0 -0.5rem;
  padding: 0.875rem 0.5rem;
  border-radius: 7px;
  font-weight: 600;
  cursor: pointer;
}
summary::marker { color: var(--muted); }
summary:hover { color: var(--link); }
details + details { margin-top: 0; }
details > .grid { padding: 0.25rem 0 1.25rem; }
.count { margin-left: 0.4rem; color: var(--link); font-weight: 400; font-size: 0.9375rem; }
.checkline { display: flex; align-items: center; gap: 0.6rem; min-height: 1.75rem; margin: 0; }
.checkline, .checks label { font-weight: 400; font-size: 1rem; }
.stack { display: grid; gap: 0.35rem; }
fieldset { min-width: 0; padding: 0; border: 0; }
.checks { display: flex; flex-wrap: wrap; gap: 0.35rem 1.25rem; }
.checks label { display: flex; align-items: center; gap: 0.5rem; min-height: 1.75rem; margin: 0; }

.actions {
  position: sticky;
  bottom: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 0.75rem;
  padding: 1rem 1.5rem;
  border-top: 1px solid var(--line);
  border-radius: 0 0 12px 12px;
  background: var(--panel);
}
button {
  min-height: 2.75rem;
  padding: 0.55rem 1.25rem;
  border: 1px solid var(--button);
  border-radius: 7px;
  background: var(--button);
  color: var(--on-button);
  font: inherit;
  font-weight: 600;
  cursor: pointer;
  transition: box-shadow 0.15s;
}
button.secondary { background: transparent; border-color: var(--field); color: var(--text); }
button:hover { box-shadow: 0 0 0 3px color-mix(in srgb, var(--link) 30%, transparent); }

/* Shown from the press of a button until the answer replaces the page. :active ends with
   the press, so leaving the state is what is delayed; the delay also bounds it should the
   browser never leave the page. A run started with Enter has no press to show. */
.working {
  display: flex;
  align-items: center;
  gap: 0.6rem;
  margin-right: auto;
  color: var(--muted);
  visibility: hidden;
  transition: visibility 0s 30s;
}
form:valid:has(button:active) .working { visibility: visible; transition: visibility 0s; }
/* Going back restores the page as it was left; the transition that reveals it resets this. */
:root:active-view-transition .working { visibility: hidden; transition: none; }
.working .icon { width: 1.5rem; height: 1.5rem; }

.notice { padding: 1.5rem; }
.notice > p { margin-top: 0.4rem; color: var(--muted); max-width: 75ch; text-wrap: pretty; }
.notice.error { border-color: var(--danger); }
.notice.error h2 { color: var(--danger); }
.notice.error > p { color: var(--text); overflow-wrap: anywhere; }
.tablewrap, .with-outcome form {
  scrollbar-width: thin;
  scrollbar-color: var(--field) transparent;
}
.tablewrap { margin-top: 1rem; overflow: auto; }
.preview .tablewrap { max-height: 60vh; }
table { width: 100%; border-collapse: collapse; font-size: 0.9375rem; }
th, td {
  padding: 0.6rem 0.75rem;
  border-bottom: 1px solid var(--line);
  text-align: left;
  vertical-align: top;
}
th:first-child, td:first-child { padding-left: 0; }
th { position: sticky; top: 0; background: var(--panel); color: var(--muted); font-weight: 600; }
tbody tr:last-child td { border-bottom: 0; }
.preview td:first-child { min-width: 14rem; }
.preview td:nth-child(3), .preview td:last-child { white-space: nowrap; }
.preview :is(th, td):is(:nth-child(4), :nth-child(5), :nth-child(6)) {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
pre {
  margin-top: 0.6rem;
  padding: 0.9rem 1rem;
  border-radius: 7px;
  background: var(--bg);
  line-height: 1.55;
  white-space: pre-wrap;
}

@container (min-width: 40rem) {
  .basics { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
@media (min-width: 64rem) and (min-height: 32rem) {
  main.with-outcome { grid-template-columns: minmax(0, 1fr) 24rem; }
  .with-outcome form {
    position: sticky;
    top: 1rem;
    max-height: calc(100vh - 6.25rem);
    overflow-y: auto;
    scroll-padding-bottom: 8.5rem;
  }
  .with-outcome .actions { justify-content: stretch; }
  .with-outcome .actions button { flex: 1; padding-inline: 0.75rem; white-space: nowrap; }
  .with-outcome .working { position: absolute; bottom: 100%; left: 0; right: 0; margin: 0;
    padding: 0.6rem 1.5rem; border-top: 1px solid var(--line); background: var(--panel); }
  .preview .tablewrap { max-height: calc(100vh - 14.5rem); }
}
@media (max-width: 40rem) {
  .top { padding: 1rem; }
  .theme { width: 100%; }
  .theme select { flex: 1; }
  main { padding: 0 0.75rem 2rem; }
  .fields { padding: 1.15rem 1rem 0.25rem; }
  .notice { padding: 1.15rem 1rem; }
  .actions { padding: 0.75rem 1rem; }
  .actions button { flex: 1; padding-inline: 0.75rem; }
  .working { position: absolute; bottom: 100%; left: 0; right: 0; margin: 0;
    padding: 0.6rem 1rem; border-top: 1px solid var(--line); background: var(--panel); }
}

/* Motion: the form glides to its place beside the results, a section unfolds, and the
   catalog mark writes its three lines while PromptBase is being read. */
@view-transition { navigation: auto; }
@media (prefers-reduced-motion: reduce) {
  ::view-transition-group(*), ::view-transition-old(*), ::view-transition-new(*) {
    animation: none;
  }
}
@media (prefers-reduced-motion: no-preference) {
  ::view-transition-group(export-form) {
    animation-duration: 0.36s;
    animation-timing-function: cubic-bezier(0.2, 0, 0, 1);
  }
  ::view-transition-old(root), ::view-transition-new(root) { animation-duration: 0.2s; }
  :root { interpolate-size: allow-keywords; }
  details::details-content {
    height: 0;
    overflow: clip;
    overflow-clip-margin: 6px;
    transition: height 0.22s cubic-bezier(0.2, 0, 0, 1), content-visibility 0.22s allow-discrete;
  }
  details[open]::details-content { height: auto; }
  .working path { stroke-dasharray: 8; animation: write 2.4s ease-in-out infinite; }
  .working path:nth-of-type(2) { animation-delay: 0.25s; }
  .working path:nth-of-type(3) { animation-delay: 0.5s; }
}
@keyframes write {
  0% { stroke-dashoffset: 8; opacity: 1; }
  25%, 70% { stroke-dashoffset: 0; opacity: 1; }
  85% { stroke-dashoffset: 0; opacity: 0; }
  100% { stroke-dashoffset: 8; opacity: 0; }
}
"""
