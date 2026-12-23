const PRODUTOS = [
  { nome: "Mint Verdict", preco: "0.50 USDC", link: "/verdict", foto: "", cor: "#14f195", icone: "✔" },
];
const painel = document.getElementById("shopOverlay");
if (painel) {
  const grade = document.createElement("div");
  grade.style.cssText = "display:flex;flex-wrap:wrap;gap:10px;margin:10px 0";
  for (const p of PRODUTOS) {
    const a = document.createElement("a");
    a.href = p.link; a.target = "_blank"; a.rel = "noopener";
    a.style.cssText = `flex:1 1 140px;border:1px solid ${p.cor};border-radius:12px;overflow:hidden;text-decoration:none;color:#e2e8f0;background:#07131e`;
    const foto = p.foto
      ? `<img src="${p.foto}" alt="${p.nome}" style="width:100%;height:110px;object-fit:cover">`
      : `<div style="height:110px;display:flex;align-items:center;justify-content:center;font-size:52px;color:${p.cor};background:radial-gradient(circle,#123,#07131e)">${p.icone}</div>`;
    a.innerHTML = `${foto}<div style="padding:8px"><b>${p.nome}</b><br>${p.preco}<br><span style="color:${p.cor}">Open official store ↗</span></div>`;
    grade.appendChild(a);
  }
  const caixa = painel.firstElementChild || painel;
  caixa.insertBefore(grade, caixa.children[1] || null);
}