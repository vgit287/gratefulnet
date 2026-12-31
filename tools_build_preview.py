#!/usr/bin/env python3
"""Rebuild the standalone preview.html from static/ + collector preview LLM data."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import collector
HERE = Path(__file__).resolve().parent
idx = (HERE / 'static/index.html').read_text()
css = (HERE / 'static/styles.css').read_text()
js = (HERE / 'static/app.js').read_text()
head = idx.split('<body>')[0].replace('  <link rel="stylesheet" href="styles.css" />\n', '  <style>\n' + css.rstrip('\n') + '\n  </style>\n')
body = idx.split('<body>')[1].split('  <script id="inline-data"')[0]
prefix = '<script id="inline-data" type="application/json">'
snapshot, traffic, activity = collector.build_preview_datasets()
snapshot['llm_health'] = collector._llm_preview_health()
data = {'snapshot': snapshot, 'traffic': traffic, 'activity': activity}
payload = json.dumps(data, separators=(',', ':'), ensure_ascii=False).replace('<', '\u003c')
inline = prefix + payload + '</script>'
pjs = js
reps = [
 ('<span class="mem-badge"><span class="route-dot ${st.error ? "offline" : "direct"}"></span>${st.error ? escHtml(st.error) : "Memory released"}</span>', '<span class="mem-badge"><span class="route-dot direct"></span>Memory released</span>'),
 ('<span class="model-ready"><span class="route-dot ${m.status === "standby" || m.status === "missing" ? "offline" : "direct"}"></span>${(m.status || "ready").replace(/^./, (c) => c.toUpperCase())}</span>', '<span class="model-ready"><span class="route-dot direct"></span>Ready</span>'),
 ('${d.details.route}${d.latency_ms === "—" || d.latency_ms == null ? "" : " · " + d.latency_ms + " ms"}', '${d.details.route} · ${d.latency_ms} ms'),
]
for a, b in reps:
    assert a in pjs, a[:40]
    pjs = pjs.replace(a, b, 1)
live_block = '''    const liveMode = !state.demo && data.snapshot && data.snapshot.mode === "live";
    if (liveMode) {
      if (window.location.protocol.startsWith("http") && !window.__STANDALONE_PREVIEW__) {
        Promise.all([
          fetch("/api/snapshot").then((r) => r.json()),
          fetch("/api/traffic").then((r) => r.json()),
          fetch("/api/activity").then((r) => r.json()),
        ]).then(([snapshot, traffic, activity]) => {
          state.live = { snapshot, traffic, activity };
          if (!state.demo) renderAll();
        }).catch(() => {});
      }
      return;
    }
'''
assert live_block in pjs
pjs = pjs.replace(live_block, '', 1)
out = head + '<body>' + body + '  ' + inline.lstrip() + '\n  <script>\n' + pjs.rstrip('\n') + '\n  </script>\n</body>\n</html>\n'
(HERE / 'preview.html').write_text(out)
print('preview.html rebuilt')
