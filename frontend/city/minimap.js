/**
 * frontend/city/minimap.js
 * 2D Interactive Radar Minimap HUD: renders real-time civic towers,
 * plots (#1–#16), 4 neon billboards, and camera field-of-view cone.
 * Clicking anywhere on the minimap triggers a smooth 3D fly-to.
 */
export function createCityMinimap({ canvas, getCityState, getCameraInfo, onNavigate } = {}) {
  if (!canvas) return null;
  const ctx = canvas.getContext("2d");
  const size = canvas.width || 140;
  const half = size / 2;
  const worldRange = 58; // +/- 29 units
  const scale = size / worldRange;

  function _toCanvas(wx, wz) {
    return {
      x: half + wx * scale,
      y: half + wz * scale,
    };
  }

  function _toWorld(cx, cy) {
    return {
      wx: (cx - half) / scale,
      wz: (cy - half) / scale,
    };
  }

  function draw() {
    ctx.clearRect(0, 0, size, size);

    // Background circle
    ctx.fillStyle = "rgba(7, 11, 22, 0.88)";
    ctx.beginPath();
    ctx.arc(half, half, half - 3, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Concentric range rings
    ctx.strokeStyle = "rgba(255, 255, 255, 0.08)";
    ctx.lineWidth = 1;
    [10, 20].forEach((r) => {
      ctx.beginPath();
      ctx.arc(half, half, r * scale, 0, Math.PI * 2);
      ctx.stroke();
    });

    // Crosshairs
    ctx.beginPath();
    ctx.moveTo(half, 8);
    ctx.lineTo(half, size - 8);
    ctx.moveTo(8, half);
    ctx.lineTo(size - 8, half);
    ctx.stroke();

    const state = typeof getCityState === "function" ? getCityState() : null;
    const plots = (state && state.plots) || [];
    const reserved = (state && state.reserved_plots) || [];

    // Draw Plots
    plots.forEach((p) => {
      if (p.wx == null || p.wz == null) return;
      const pt = _toCanvas(p.wx, p.wz);
      ctx.fillStyle = p.occupied ? "#f43f5e" : "#22c55e";
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 2.5, 0, Math.PI * 2);
      ctx.fill();
    });

    reserved.forEach((p) => {
      if (p.wx == null || p.wz == null) return;
      const pt = _toCanvas(p.wx, p.wz);
      ctx.fillStyle = "#f59e0b";
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 2.5, 0, Math.PI * 2);
      ctx.fill();
    });

    // Draw 4 Billboards (diamonds)
    const bbs = [
      { wx: 0.0, wz: -6.5, c: "#14f195" },
      { wx: 0.0, wz: 6.5, c: "#9945ff" },
      { wx: 6.5, wz: 0.0, c: "#38bdf8" },
      { wx: -6.5, wz: 0.0, c: "#ec4899" },
    ];
    bbs.forEach((b) => {
      const pt = _toCanvas(b.wx, b.wz);
      ctx.fillStyle = b.c;
      ctx.beginPath();
      ctx.moveTo(pt.x, pt.y - 3.5);
      ctx.lineTo(pt.x + 3.5, pt.y);
      ctx.lineTo(pt.x, pt.y + 3.5);
      ctx.lineTo(pt.x - 3.5, pt.y);
      ctx.closePath();
      ctx.fill();
    });

    // Draw Civic Towers
    const civic = [
      { wx: 0, wz: 0, c: "#eab308", r: 4 }, // Cartorio Notary center
      { wx: 0, wz: -13.5, c: "#a855f7", r: 3 }, // AI Service North
      { wx: 13.5, wz: 0, c: "#22c55e", r: 3 }, // Physical East
      { wx: 0, wz: 13.5, c: "#3b82f6", r: 3 }, // Digital South
      { wx: -35, wz: -35, c: "#ef4444", r: 3 }, // Usina West
    ];
    civic.forEach((b) => {
      const pt = _toCanvas(b.wx, b.wz);
      ctx.fillStyle = b.c;
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, b.r, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 1;
      ctx.stroke();
    });

    // CONWAY_MAP_ALL: avenues, CEP, public buildings, lots, radio, power.
    ctx.font="bold 7px Arial";ctx.textAlign="center";
    for(const [txt,x,z,c] of [["NORTH\nCC-N020",0,-24,"#fff"],["SOUTH\nCC-S020",0,24,"#fff"],["EAST CC-E020",24,0,"#fff"],["WEST CC-W020",-24,0,"#fff"],["CARTORIO",0,-3,"#facc15"],["MINING POWER",-35,-31,"#fb923c"],["RADIO",15,24,"#22d3ee"],["SHOPS",17,-4,"#22c55e"],["x402",4,-17,"#c084fc"],["LOTS",0,18,"#86efac"],["BROKERAGE",35,8,"#22d3ee"],["AUCTION",-35,8,"#f59e0b"]]){
      const pt=_toCanvas(x,z);ctx.fillStyle=c;txt.split("\n").forEach((line,i)=>ctx.fillText(line,pt.x,pt.y+i*7));
    }
    ctx.strokeStyle="rgba(255,255,255,0.28)";ctx.lineWidth=5;
    for(const d of [-28,0,28]){let a=_toCanvas(d,-29),b=_toCanvas(d,29);ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();a=_toCanvas(-29,d);b=_toCanvas(29,d);ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke()}    // Draw Camera Position & Direction Cone
    if (typeof getCameraInfo === "function") {
      const cam = getCameraInfo();
      if (cam && cam.target) {
        const pt = _toCanvas(cam.target.x || 0, cam.target.z || 0);
        const angle = cam.angle != null ? cam.angle : Math.PI * 0.25;

        // Camera target dot
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(pt.x, pt.y, 2.5, 0, Math.PI * 2);
        ctx.fill();

        // View frustum cone
        ctx.fillStyle = "rgba(56, 189, 248, 0.22)";
        ctx.beginPath();
        ctx.moveTo(pt.x, pt.y);
        const fov = 0.55; // radians
        const coneLen = 18;
        ctx.arc(pt.x, pt.y, coneLen, angle - fov - Math.PI / 2, angle + fov - Math.PI / 2);
        ctx.closePath();
        ctx.fill();
      }
    }
  }

  // Handle click on minimap to fly-to
  canvas.addEventListener("click", (e) => {
    const rect = canvas.getBoundingClientRect();
    const cx = e.clientX - rect.left;
    const cy = e.clientY - rect.top;
    const w = _toWorld(cx, cy);
    if (typeof onNavigate === "function") {
      onNavigate(w.wx, w.wz);
    }
  });

  return {
    draw,
    redraw: draw,
  };
}

