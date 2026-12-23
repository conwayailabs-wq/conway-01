(() => {
  if (!new URLSearchParams(location.search).has('perf')) return;
  let calls = 0, tris = 0, last = 0, rec = null;
  for (const C of [window.WebGLRenderingContext, window.WebGL2RenderingContext]) {
    if (!C) continue;
    for (const [nome, i, inst] of [['drawArrays',2],['drawElements',1],
         ['drawArraysInstanced',2,3],['drawElementsInstanced',1,4]]) {
      const orig = C.prototype[nome];
      if (!orig) continue;
      C.prototype[nome] = function (...a) {
        calls++;
        if (a[0] === 4) tris += a[i] / 3 * (inst ? a[inst] : 1);
        return orig.apply(this, a);
      };
    }
  }
  addEventListener('DOMContentLoaded', () => {
    const box = document.createElement('button');
    box.style.cssText = 'position:fixed;left:8px;bottom:8px;z-index:99999;background:#000c;color:#0f0;font:12px monospace;padding:8px;white-space:pre;text-align:left;border:1px solid #0f0';
    box.textContent = 'MEDIR 60 s';
    document.body.appendChild(box);
    let texto = '';
    box.onclick = () => {
      if (texto) { navigator.clipboard.writeText(texto); texto = ''; return; }
      if (!rec) rec = { t: [], c: 0, tri: 0, ini: performance.now() };
    };
    const tick = now => {
      const dt = now - last; last = now;
      if (rec && now > rec.ini) {
        rec.t.push(dt); rec.c = Math.max(rec.c, calls); rec.tri = Math.max(rec.tri, tris);
        const s = (now - rec.ini) / 1000;
        box.textContent = 'medindo ' + s.toFixed(0) + ' s';
        if (s >= 60) {
          const o = [...rec.t].sort((a, b) => a - b);
          texto = `FPS medio: ${(1000 * o.length / o.reduce((a, b) => a + b, 0)).toFixed(1)}
p95: ${o[Math.floor(o.length * 0.95)].toFixed(1)} ms
quedas >50ms: ${o.filter(x => x > 50).length}
draw calls max: ${rec.c}
triangulos max: ${Math.round(rec.tri)}
tela: ${innerWidth}x${innerHeight} dpr ${devicePixelRatio}`;
          box.textContent = texto + '\n(clique para copiar)';
          rec = null;
        }
      }
      calls = 0; tris = 0;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });
})();