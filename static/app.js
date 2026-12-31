(() => {
  "use strict";

  const state = {
    demo: false,
    tab: "devices",
    category: "all",
    search: "",
    agentFilter: "all",
    live: null,
    demoData: null,
    speedTests: {},
    modalType: null,
    modalDeviceId: null,
    tickTimer: null,
  };

  /* ---------- Sanitized Demo Dataset (zero real hostnames/IPs/domains) ---------- */
  function buildDemoDataset() {
    const mk = (seed, base, amp, n = 24) => {
      const arr = [];
      let s = seed;
      for (let i = 0; i < n; i++) {
        s = (s * 1664525 + 1013904223) % 4294967296;
        const r = (s / 4294967296 - 0.5) * 2;
        const v = Math.max(5, Math.min(94, base + Math.sin(i * 0.45 + seed) * amp * 0.55 + r * amp * 0.45));
        arr.push(Number(v.toFixed(1)));
      }
      return arr;
    };

    return {
      snapshot: {
        mode: "demo",
        tailnet_name: "DemoLab",
        subtitle: "Sanitized Demo",
        summary: { online: 5, total: 5, direct: 4, relay: 1 },
        devices: [
          {
            id: "atlas-mini",
            name: "Atlas Mini",
            hostname: "atlas-mini",
            magic_dns: "atlas-mini.example-tailnet.example",
            ip: "192.0.2.51",
            category: "computers",
            category_label: "Computers",
            illustration: "mac-mini",
            subtitle: "ARM64 Workstation · 64 GB · macOS",
            status: "direct",
            status_label: "Direct",
            online: true,
            latency_ms: 0.9,
            derp: "lon",
            featured: true,
            metrics: { cpu_pct: 21, ram_pct: 49, cpu_history: mk(3, 21, 12), ram_history: mk(7, 49, 7) },
            bars: [
              { label: "Internal SSD", value: "210 GB free", pct: 58, tone: "mint" },
              { label: "/Volumes/ExampleDrive", value: "2.4 TB free", pct: 40, tone: "mint" },
            ],
            rows: [
              { label: "Inference", value: "Magnitude · Ollama" },
              { label: "Uptime", value: "24d 9h" },
            ],
            details: {
              os: "macOS Demo (arm64)",
              hardware: "14-core ARM · 64 GB Unified Memory",
              route: "Direct LAN / Tailscale Mesh",
              tailscale_version: "1.92.1",
              key_expiry: "Never",
              services: [
                { name: "Local Inference API", port: ":10100", state: "running" },
                { name: "Model Runner", port: ":11434", state: "running" },
                { name: "Dashboard Collector", port: ":8787", state: "running" },
              ],
            },
          },
          {
            id: "sandbox-vm",
            name: "Sandbox VM",
            hostname: "sandbox-vm",
            magic_dns: "sandbox-vm.example-tailnet.example",
            ip: "192.0.2.52",
            category: "vms",
            category_label: "Virtual Machines",
            illustration: "macos-vm",
            subtitle: "Isolated Guest VM · 6 CPU / 8 GB",
            status: "direct",
            status_label: "Direct",
            online: true,
            latency_ms: 1.6,
            derp: "lon",
            featured: true,
            metrics: { cpu_pct: 14, ram_pct: 55, cpu_history: mk(13, 14, 9), ram_history: mk(17, 55, 6) },
            bars: [{ label: "VM Disk", value: "740 GB free", pct: 26, tone: "mint" }],
            rows: [
              { label: "Memory Index", value: ":8888 · Healthy" },
              { label: "Mirror Sync", value: "Example sync completed" },
            ],
            details: {
              os: "Guest VM (arm64)",
              hardware: "6 vCPU · 8 GB RAM · 1 TB Virtual Disk",
              route: "Direct (bridged)",
              tailscale_version: "1.92.1",
              key_expiry: "Never",
              services: [
                { name: "Semantic Memory Index", port: ":8888", state: "running" },
                { name: "Read-Only Sync", port: "sqlite", state: "running" },
              ],
            },
          },
          {
            id: "horizon-desk",
            name: "Horizon Desk",
            hostname: "horizon-desk",
            magic_dns: "horizon-desk.example-tailnet.example",
            ip: "192.0.2.53",
            category: "computers",
            category_label: "Computers",
            illustration: "mac-desktop",
            subtitle: "Studio Desktop · Primary Display",
            status: "direct",
            status_label: "Direct",
            online: true,
            latency_ms: 2.1,
            derp: "lon",
            featured: true,
            metrics: { cpu_pct: 16, ram_pct: 44, cpu_history: mk(21, 16, 10), ram_history: mk(29, 44, 6) },
            bars: [{ label: "System Volume", value: "580 GB free", pct: 42, tone: "mint" }],
            rows: [
              { label: "Latency", value: "2.1 ms · Direct" },
              { label: "Uptime", value: "8d 12h" },
            ],
            details: {
              os: "macOS Demo (arm64)",
              hardware: "Desktop Workstation · 1 TB SSD",
              route: "Direct Peer-to-Peer",
              tailscale_version: "1.92.1",
              key_expiry: "Jun 2027",
              services: [{ name: "Desktop Companion", port: "local", state: "running" }],
            },
          },
          {
            id: "pocket-phone",
            name: "Pocket Phone",
            hostname: "pocket-phone",
            magic_dns: "pocket-phone.example-tailnet.example",
            ip: "192.0.2.54",
            category: "mobile",
            category_label: "Mobile",
            illustration: "iphone",
            subtitle: "Mobile · Tailscale Client",
            status: "relay",
            status_label: "Relay",
            online: true,
            latency_ms: 24.0,
            derp: "lon",
            featured: false,
            metrics: { cpu_pct: null, ram_pct: null, battery_pct: 79 },
            bars: [{ label: "Battery", value: "79%", pct: 79, tone: "mint" }],
            rows: [
              { label: "Route", value: "DERP lon · 24.0 ms" },
              { label: "Last seen", value: "Just now" },
            ],
            details: {
              os: "Mobile OS",
              hardware: "Smartphone · 5G",
              route: "Relayed via DERP lon",
              tailscale_version: "1.92.0",
              key_expiry: "May 2027",
              services: [{ name: "MagicDNS Client", port: "mobile", state: "running" }],
            },
          },
          {
            id: "cloud-runner",
            name: "Cloud Runner",
            hostname: "cloud-runner",
            magic_dns: "cloud-runner.example-tailnet.example",
            ip: "192.0.2.55",
            category: "infrastructure",
            category_label: "Infrastructure",
            illustration: "cloud-box",
            subtitle: "Linux Cloud Node · DERP iad (4.5 ms)",
            status: "direct",
            status_label: "Direct",
            online: true,
            latency_ms: 4.5,
            derp: "iad",
            featured: false,
            metrics: { cpu_pct: 11, ram_pct: 29 },
            bars: [{ label: "CPU / RAM", value: "11% · 29%", pct: 29, tone: "lavender" }],
            rows: [
              { label: "DERP Region", value: "iad · 4.5 ms" },
              { label: "Key valid to", value: "Dec 2027" },
            ],
            details: {
              os: "Linux 6.12 (x86_64)",
              hardware: "Automation Worker Node",
              route: "Direct / DERP iad",
              tailscale_version: "1.92.1",
              key_expiry: "Dec 2027",
              services: [{ name: "Nightly Health Audit", port: "cron", state: "scheduled" }],
            },
          },
        ],
        local_models: {
          host: "Atlas Mini (demo)",
          simulated: true,
          models: [
            { id: "mistral-5-nano-95b", name: "Mistral 5 Nano 95B", engine: "Magnitude", quant: "IQ2_XXS", size: "33.1 GB", status: "ready", target_tok_s: 39.2, load_s: 2.31 },
            { id: "gemma-4-e2b", name: "Gemma 4 E2B", engine: "Magnitude", quant: "Q4_0", size: "1.9 GB", status: "ready", target_tok_s: 116.4, load_s: 0.64 },
            { id: "qwen3-14b", name: "Qwen3 14B", engine: "Ollama", quant: "Q4_K_M", size: "9.0 GB", status: "ready", target_tok_s: 55.8, load_s: 1.28 },
          ],
        },
        agents: [
          { id: "vm-daemon", name: "Sandbox VM Daemon", host: "Atlas Mini", endpoint: "launchd · always-on", status: "running", status_label: "Running", detail: "Headless guest VM active · auto-restart enabled", uptime: "24d 9h" },
          { id: "inf-api", name: "Local Inference API", host: "Atlas Mini", endpoint: "127.0.0.1:10100", status: "running", status_label: "Running", detail: "Metal acceleration ready · 0 active requests", uptime: "24d 9h" },
          { id: "vec-mem", name: "Semantic Memory Index", host: "Sandbox VM", endpoint: ":8888", status: "running", status_label: "Running", detail: "Health probe 200 OK · 11 ms avg query", uptime: "16d 3h" },
          { id: "digest", name: "Morning Digest Relay", host: "Cloud Runner", endpoint: "Daily 06:30", status: "scheduled", status_label: "Scheduled", detail: "Queued for next morning delivery", uptime: "Next in 11h" },
          { id: "dedupe", name: "Directory Reconciler", host: "Atlas Mini", endpoint: "Sync worker", status: "idle", status_label: "Idle", detail: "Last run clean · 0 conflicts", uptime: "3h ago" },
        ],
      },
      traffic: {
        hub: { label: "DemoLab", online: 5, total: 5 },
        nodes: [
          { id: "atlas-mini", label: "Atlas Mini", icon: "mini", pos: "top-left", active: true },
          { id: "sandbox-vm", label: "Sandbox VM", icon: "vm", pos: "bottom-left", active: true },
          { id: "horizon-desk", label: "Horizon Desk", icon: "desktop", pos: "top-right", active: true },
          { id: "cloud-runner", label: "Cloud Runner", icon: "cloud", pos: "bottom-right", active: true },
        ],
        streams: [
          { id: "atlas-mini", name: "Atlas Mini", route: "Direct", rate_label: "2.44 MB/s", sent_total: "684 MB", recv_total: "962 MB", sent: mk(41, 48, 25, 36), recv: mk(43, 42, 22, 36) },
          { id: "pocket-phone", name: "Pocket Phone", route: "Relay", rate_label: "585 KB/s", sent_total: "546 MB", recv_total: "182 MB", sent: mk(47, 32, 20, 36), recv: mk(53, 28, 18, 36) },
          { id: "sandbox-vm", name: "Sandbox VM", route: "Direct", rate_label: "410 KB/s", sent_total: "290 MB", recv_total: "215 MB", sent: mk(61, 26, 16, 36), recv: mk(67, 24, 15, 36) },
        ],
      },
      activity: {
        events: [
          { time: "19:08:12", severity: "ok", source: "Mirror Sync", host: "Sandbox VM", message: "Example read-only sync completed" },
          { time: "19:04:40", severity: "ok", source: "Tailscale Mesh", host: "Cloud Runner", message: "DERP iad latency check passed at 4.5 ms" },
          { time: "18:59:15", severity: "ok", source: "Inference API", host: "Atlas Mini", message: "Metal backend ready on :10100 — models warmed" },
          { time: "18:45:02", severity: "info", source: "Reconciler", host: "Atlas Mini", message: "Directory sync completed with 0 pending conflicts" },
        ],
      },
    };
  }

  /* ---------- Inline SVG Hardware Illustrations ---------- */
  let laptopSvgCounter = 0;
  function getHardwareSvg(type) {
    switch (type) {
      case "mac-mini":
        return `
          <svg viewBox="0 0 160 94" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="mmTop" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#e9edf4"/>
                <stop offset="55%" stop-color="#c3cbd8"/>
                <stop offset="100%" stop-color="#8b95a6"/>
              </linearGradient>
              <linearGradient id="mmFront" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="#8f99aa"/>
                <stop offset="35%" stop-color="#cfd6e2"/>
                <stop offset="70%" stop-color="#aeb7c7"/>
                <stop offset="100%" stop-color="#6e7788"/>
              </linearGradient>
            </defs>
            <ellipse cx="80" cy="82" rx="54" ry="8" fill="rgba(0,0,0,0.45)"/>
            <rect x="26" y="64" width="108" height="14" rx="7" fill="#171923"/>
            <path d="M22,36 Q22,22 36,22 L124,22 Q138,22 138,36 L138,60 Q138,72 124,72 L36,72 Q22,72 22,60 Z" fill="url(#mmFront)"/>
            <path d="M24,33 Q24,21 38,21 L122,21 Q136,21 136,33 L136,41 Q136,46 122,46 L38,46 Q24,46 24,41 Z" fill="url(#mmTop)"/>
            <rect x="52" y="55" width="9" height="4.2" rx="2" fill="#1b1e29"/>
            <rect x="65" y="55" width="9" height="4.2" rx="2" fill="#1b1e29"/>
            <circle cx="84" cy="57.2" r="2.3" fill="#1b1e29"/>
            <circle cx="122" cy="57.2" r="2" fill="#4ade80"/>
          </svg>`;
      case "macos-vm":
        return `
          <svg viewBox="0 0 160 94" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="vmGlass" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#a78bfa" stop-opacity="0.9"/>
                <stop offset="50%" stop-color="#f472b6" stop-opacity="0.72"/>
                <stop offset="100%" stop-color="#fb923c" stop-opacity="0.88"/>
              </linearGradient>
            </defs>
            <rect x="20" y="16" width="96" height="62" rx="10" fill="rgba(22,14,34,0.88)" stroke="rgba(255,215,190,0.28)" stroke-width="1.3"/>
            <rect x="24" y="20" width="88" height="10" rx="4" fill="rgba(255,255,255,0.08)"/>
            <circle cx="31" cy="25" r="2.2" fill="#f87171"/>
            <circle cx="38" cy="25" r="2.2" fill="#fbbf24"/>
            <circle cx="45" cy="25" r="2.2" fill="#4ade80"/>
            <rect x="44" y="26" width="96" height="58" rx="10" fill="url(#vmGlass)" stroke="rgba(255,240,225,0.45)" stroke-width="1.4"/>
            <rect x="52" y="36" width="80" height="40" rx="6" fill="rgba(18,10,30,0.72)"/>
            <path d="M62,50 L72,56 L62,62" fill="none" stroke="#5eead4" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
            <line x1="77" y1="62" x2="96" y2="62" stroke="#ffd8b4" stroke-width="2.2" stroke-linecap="round"/>
            <circle cx="122" cy="45" r="3" fill="#4ade80"/>
          </svg>`;
      case "mac-desktop":
        return `
          <svg viewBox="0 0 160 94" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="scrGrad" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#312e81"/>
                <stop offset="50%" stop-color="#7e22ce"/>
                <stop offset="100%" stop-color="#f97316"/>
              </linearGradient>
              <linearGradient id="standGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#cbd5e1"/>
                <stop offset="100%" stop-color="#64748b"/>
              </linearGradient>
            </defs>
            <rect x="28" y="8" width="104" height="64" rx="7" fill="#11131b" stroke="#94a3b8" stroke-width="1.4"/>
            <rect x="33" y="13" width="94" height="54" rx="3.5" fill="url(#scrGrad)"/>
            <path d="M33,54 Q62,36 86,47 T127,40 L127,67 L33,67 Z" fill="rgba(18,10,34,0.45)"/>
            <path d="M68,72 L92,72 L96,85 L64,85 Z" fill="url(#standGrad)"/>
            <rect x="54" y="84" width="52" height="4" rx="2" fill="#cbd5e1"/>
          </svg>`;
      case "laptop":
      case "macbook": {
        const n = ++laptopSvgCounter;
        return `
          <svg viewBox="0 0 160 94" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Laptop" data-illustration="laptop">
            <defs>
              <linearGradient id="laptopScreen-${n}" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#312e81"/>
                <stop offset="52%" stop-color="#7e22ce"/>
                <stop offset="100%" stop-color="#f97316"/>
              </linearGradient>
              <linearGradient id="laptopBase-${n}" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="#f1f5f9"/>
                <stop offset="65%" stop-color="#cbd5e1"/>
                <stop offset="100%" stop-color="#64748b"/>
              </linearGradient>
            </defs>
            <ellipse cx="80" cy="88" rx="60" ry="3.5" fill="rgba(0,0,0,0.35)"/>
            <rect x="32" y="7" width="96" height="62" rx="5" fill="#11131b" stroke="#cbd5e1" stroke-width="1.6"/>
            <rect x="36" y="11" width="88" height="54" rx="2" fill="url(#laptopScreen-${n})"/>
            <path d="M36,49 C54,35 68,55 87,43 S112,32 124,39 L124,63 Q124,65 122,65 L38,65 Q36,65 36,63 Z" fill="#1e1238" fill-opacity="0.48"/>
            <circle cx="80" cy="9" r="0.8" fill="#94a3b8"/>
            <path d="M32,69 L128,69 L145,80 L145,83 Q145,86 141,86 L19,86 Q15,86 15,83 L15,80 Z" fill="url(#laptopBase-${n})" stroke="#e2e8f0" stroke-width="1" stroke-linejoin="round"/>
            <path d="M37,71.5 L123,71.5 L127,76.5 L33,76.5 Z" fill="#475569"/>
            <path d="M43,74 L117,74 M53,71.5 L51,76.5 M64,71.5 L63,76.5 M75,71.5 L75,76.5 M86,71.5 L86,76.5 M97,71.5 L98,76.5 M108,71.5 L110,76.5" fill="none" stroke="#94a3b8" stroke-width="0.8"/>
            <path d="M69,78 L91,78 L93,81.5 L67,81.5 Z" fill="#e2e8f0" stroke="#64748b" stroke-width="0.7" stroke-linejoin="round"/>
            <path d="M16,82.5 L144,82.5" fill="none" stroke="#64748b" stroke-width="1"/>
          </svg>`;
      }
      case "iphone":
        return `
          <svg viewBox="0 0 120 94" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="ipScreen" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#1e1b4b"/>
                <stop offset="55%" stop-color="#6d28d9"/>
                <stop offset="100%" stop-color="#fb923c"/>
              </linearGradient>
            </defs>
            <rect x="34" y="8" width="44" height="78" rx="9" fill="#18181f" stroke="#a8a29e" stroke-width="2"/>
            <rect x="38" y="12" width="36" height="70" rx="6" fill="url(#ipScreen)"/>
            <rect x="50" y="15" width="12" height="3.2" rx="1.6" fill="#09090b"/>
            <rect x="64" y="16" width="22" height="66" rx="7" fill="#3a373f" stroke="#a8a29e" stroke-width="1.4"/>
            <circle cx="71" cy="24" r="3.4" fill="#11131a" stroke="#78716c" stroke-width="1"/>
            <circle cx="79" cy="29" r="3.4" fill="#11131a" stroke="#78716c" stroke-width="1"/>
            <circle cx="71" cy="34" r="3.4" fill="#11131a" stroke="#78716c" stroke-width="1"/>
          </svg>`;
      default:
        return `
          <svg viewBox="0 0 160 94" xmlns="http://www.w3.org/2000/svg">
            <defs>
              <linearGradient id="srvGrad" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0%" stop-color="#3f3b52"/>
                <stop offset="100%" stop-color="#1d1a2c"/>
              </linearGradient>
            </defs>
            <rect x="24" y="18" width="112" height="24" rx="6" fill="url(#srvGrad)" stroke="rgba(255,215,190,0.24)" stroke-width="1.2"/>
            <rect x="24" y="48" width="112" height="24" rx="6" fill="url(#srvGrad)" stroke="rgba(255,215,190,0.24)" stroke-width="1.2"/>
            <circle cx="38" cy="30" r="3" fill="#4ade80"/>
            <circle cx="48" cy="30" r="2.2" fill="#5eead4"/>
            <rect x="64" y="27" width="58" height="6" rx="3" fill="rgba(255,255,255,0.12)"/>
            <circle cx="38" cy="60" r="3" fill="#c084fc"/>
            <circle cx="48" cy="60" r="2.2" fill="#fbbf24"/>
            <rect x="64" y="57" width="58" height="6" rx="3" fill="rgba(255,255,255,0.12)"/>
          </svg>`;
    }
  }

  /* ---------- Sparkline & Area Chart Builders ---------- */
  function buildMiniSparkSvg(values, stroke, fillId) {
    const w = 120, h = 28;
    const pts = values.map((v, i) => {
      const x = (i / Math.max(1, values.length - 1)) * w;
      const y = h - (Math.max(4, Math.min(96, v)) / 100) * (h - 4) - 2;
      return [x, y];
    });
    const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const area = `${d} L${w},${h} L0,${h} Z`;
    const last = pts[pts.length - 1] || [w, h / 2];
    return `
      <svg class="mini-spark-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
        <defs>
          <linearGradient id="${fillId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${stroke}" stop-opacity="0.34"/>
            <stop offset="100%" stop-color="${stroke}" stop-opacity="0"/>
          </linearGradient>
        </defs>
        <path d="${area}" fill="url(#${fillId})"/>
        <path d="${d}" fill="none" stroke="${stroke}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="2.6" fill="${stroke}"/>
      </svg>`;
  }

  function buildDualStreamSvg(sent, recv, uid, height = 44) {
    const w = 290, h = height;
    const toPath = (arr) => arr.map((v, i) => {
      const x = (i / Math.max(1, arr.length - 1)) * (w - 8) + 2;
      const y = h - (Math.max(4, Math.min(96, v)) / 100) * (h - 8) - 4;
      return [x, y];
    });
    const pS = toPath(sent);
    const pR = toPath(recv);
    const dS = pS.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const dR = pR.map((p, i) => `${i === 0 ? "M" : "L"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    const lastS = pS[pS.length - 1];
    const lastR = pR[pR.length - 1];
    return `
      <svg class="stream-svg" style="height:${h}px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
        <defs>
          <linearGradient id="sg-${uid}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#5eead4" stop-opacity="0.34"/>
            <stop offset="100%" stop-color="#5eead4" stop-opacity="0.02"/>
          </linearGradient>
          <linearGradient id="rg-${uid}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#c084fc" stop-opacity="0.36"/>
            <stop offset="100%" stop-color="#c084fc" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <path d="${dR} L${lastR[0].toFixed(1)},${h} L2,${h} Z" fill="url(#rg-${uid})"/>
        <path d="${dS} L${lastS[0].toFixed(1)},${h} L2,${h} Z" fill="url(#sg-${uid})"/>
        <path d="${dR}" fill="none" stroke="#c084fc" stroke-width="1.6" stroke-linejoin="round"/>
        <path d="${dS}" fill="none" stroke="#5eead4" stroke-width="1.6" stroke-linejoin="round"/>
        <circle cx="${lastR[0].toFixed(1)}" cy="${lastR[1].toFixed(1)}" r="3.2" fill="#c084fc"/>
        <circle cx="${lastS[0].toFixed(1)}" cy="${lastS[1].toFixed(1)}" r="3.2" fill="#5eead4"/>
      </svg>`;
  }

  /* ---------- Animated SVG Topology ---------- */
  function buildTopologySvg(traffic, expanded = false) {
    const w = expanded ? 560 : 300;
    const h = expanded ? 210 : 128;
    const cx = w / 2, cy = h / 2 - 4;
    const rHub = expanded ? 26 : 18;
    const rNode = expanded ? 20 : 14;
    const padX = expanded ? 78 : 44;
    const topY = expanded ? 48 : 30;
    const botY = expanded ? 148 : 90;

    const coords = {
      "top-left": [padX, topY],
      "bottom-left": [padX, botY],
      "top-right": [w - padX, topY],
      "bottom-right": [w - padX, botY],
    };

    const nodeIcon = (kind) => {
      if (kind === "mini") return `<rect x="-7" y="-4" width="14" height="8" rx="2"/><circle cx="3.5" cy="0" r="0.9" fill="currentColor"/>`;
      if (kind === "vm") return `<path d="M0-7 L6-3.5 L6 3.5 L0 7 L-6 3.5 L-6-3.5 Z"/><path d="M0 0 L6-3.5 M0 0 L0 7 M0 0 L-6-3.5"/>`;
      if (kind === "laptop") return `<rect x="-6" y="-6" width="12" height="9" rx="1.2"/><path d="M-6 3 L-9 6 L9 6 L6 3"/>`;
      if (kind === "desktop") return `<rect x="-7" y="-5.5" width="14" height="9" rx="1.5"/><path d="M-3 6 L3 6 M0 3.5 L0 6"/>`;
      return `<rect x="-7" y="-5" width="14" height="4.2" rx="1.2"/><rect x="-7" y="1" width="14" height="4.2" rx="1.2"/>`;
    };

    const uid = expanded ? "exp" : "mini";
    const paths = traffic.nodes.map((n, idx) => {
      const [nx, ny] = coords[n.pos] || [padX, topY];
      const isLeft = nx < cx;
      const c1x = isLeft ? nx + (cx - nx) * 0.55 : nx - (nx - cx) * 0.55;
      const c2x = isLeft ? cx - (cx - nx) * 0.45 : cx + (nx - cx) * 0.45;
      const pathD = `M ${nx} ${ny} C ${c1x} ${ny}, ${c2x} ${cy}, ${cx} ${cy}`;
      const dur = (2.1 + idx * 0.42).toFixed(2);
      const begin = (idx * 0.45).toFixed(2);
      return `
        <path id="link-${uid}-${idx}" d="${pathD}" fill="none" stroke="rgba(246,173,123,0.34)" stroke-width="${expanded ? 1.8 : 1.3}"/>
        <circle r="${expanded ? 3.5 : 2.5}" fill="#ffb36b" opacity="0" filter="url(#pktGlow-${uid})">
          <set attributeName="opacity" to="1" begin="${begin}s"/>
          <animateMotion dur="${dur}s" begin="${begin}s" repeatCount="indefinite" keyPoints="0;1" keyTimes="0;1">
            <mpath href="#link-${uid}-${idx}"/>
          </animateMotion>
        </circle>
        <circle r="${expanded ? 2.6 : 1.9}" fill="#ffe1b0" opacity="0">
          <set attributeName="opacity" to="0.85" begin="${(Number(begin) + Number(dur) / 2).toFixed(2)}s"/>
          <animateMotion dur="${dur}s" begin="${(Number(begin) + Number(dur) / 2).toFixed(2)}s" repeatCount="indefinite" keyPoints="1;0" keyTimes="0;1">
            <mpath href="#link-${uid}-${idx}"/>
          </animateMotion>
        </circle>`;
    }).join("");

    const nodes = traffic.nodes.map((n) => {
      const [nx, ny] = coords[n.pos] || [padX, topY];
      return `
        <g transform="translate(${nx}, ${ny})">
          <circle r="${rNode}" fill="rgba(42,24,56,0.9)" stroke="rgba(255,214,194,0.32)" stroke-width="1.2"/>
          <g fill="none" stroke="#f5e6df" stroke-width="1.35" transform="scale(${expanded ? 1 : 0.8})">${nodeIcon(n.icon)}</g>
          <text y="${rNode + (expanded ? 16 : 13)}" text-anchor="middle" class="topo-label" style="font-size:${expanded ? 12 : 9.8}px">${n.label}</text>
        </g>`;
    }).join("");

    return `
      <svg class="topology-svg" viewBox="0 0 ${w} ${h}" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <filter id="pktGlow-${uid}" x="-80%" y="-80%" width="260%" height="260%">
            <feGaussianBlur stdDeviation="2.4" result="blur"/>
            <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
          </filter>
          <radialGradient id="hubGrad-${uid}" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stop-color="#f97316" stop-opacity="0.45"/>
            <stop offset="100%" stop-color="#f97316" stop-opacity="0"/>
          </radialGradient>
        </defs>
        ${paths}
        <g transform="translate(${cx}, ${cy})">
          <circle r="${rHub * 1.65}" fill="url(#hubGrad-${uid})"/>
          <circle r="${rHub}" fill="rgba(180,82,42,0.42)" stroke="#f6ad7b" stroke-width="1.6"/>
          <g fill="none" stroke="#ffe4c4" stroke-width="1.5" transform="scale(${expanded ? 1.1 : 0.85})">
            <path d="M-7 2 L7 2 L7 7 L-7 7 Z"/>
            <circle cx="-3.5" cy="4.5" r="0.8" fill="#ffe4c4"/>
            <circle cx="0" cy="4.5" r="0.8" fill="#ffe4c4"/>
            <path d="M-5 -2 A7 7 0 0 1 5 -2"/>
            <path d="M-2.5 0 A3.5 3.5 0 0 1 2.5 0"/>
          </g>
          <text y="${rHub + (expanded ? 18 : 14)}" text-anchor="middle" class="topo-hub-label" style="font-size:${expanded ? 12.5 : 10.5}px">${traffic.hub.label}</text>
        </g>
        ${nodes}
      </svg>`;
  }

  /* ---------- Active Data Helper ---------- */
  function activeData() {
    return state.demo ? state.demoData : state.live;
  }

  /* ---------- Renderers ---------- */
  function renderHeader() {
    const data = activeData();
    if (!data) return;
    document.getElementById("brandName").textContent = data.snapshot.tailnet_name;
    document.getElementById("brandSub").textContent = data.snapshot.subtitle;
    const demoBtn = document.getElementById("demoToggle");
    demoBtn.classList.toggle("active", state.demo);
    demoBtn.setAttribute("aria-pressed", String(state.demo));
  }

  function renderDevices() {
    const data = activeData();
    if (!data) return;
    const snap = data.snapshot;
    const q = state.search.trim().toLowerCase();

    const filtered = snap.devices.filter((d) => {
      if (state.category !== "all" && d.category !== state.category) return false;
      if (!q) return true;
      return (
        d.name.toLowerCase().includes(q) ||
        d.hostname.toLowerCase().includes(q) ||
        d.subtitle.toLowerCase().includes(q) ||
        d.category_label.toLowerCase().includes(q)
      );
    });

    document.getElementById("onlineSummary").textContent = `${snap.summary.online} of ${snap.summary.total} devices online`;
    const catNames = { all: "TAILNET NODES", computers: "COMPUTERS", vms: "VIRTUAL MACHINES", mobile: "MOBILE", infrastructure: "INFRASTRUCTURE" };
    document.getElementById("sectionKicker").textContent = catNames[state.category] || "TAILNET NODES";
    const onlineFiltered = filtered.filter((d) => d.online).length;
    document.getElementById("sectionCount").textContent = `${onlineFiltered} of ${filtered.length} online`;

    const grid = document.getElementById("deviceGrid");
    if (!filtered.length) {
      grid.innerHTML = `<div class="glass-card empty-state">No devices match your current filter.</div>`;
      return;
    }

    grid.innerHTML = filtered.map((d) => {
      const sparksHtml = d.metrics && d.metrics.cpu_history && d.metrics.ram_history
        ? `<div class="card-sparks">
             <div class="mini-metric">
               <div class="mini-metric-head"><span>CPU</span><span class="mini-metric-val">${d.metrics.cpu_pct}%</span></div>
               ${buildMiniSparkSvg(d.metrics.cpu_history, "#4ade80", "cpu-" + d.id)}
             </div>
             <div class="mini-metric">
               <div class="mini-metric-head"><span>RAM</span><span class="mini-metric-val">${d.metrics.ram_pct}%</span></div>
               ${buildMiniSparkSvg(d.metrics.ram_history, "#c084fc", "ram-" + d.id)}
             </div>
           </div>`
        : "";

      const barsHtml = (d.bars || []).length
        ? `<div class="card-bars">${d.bars.map((b) => `
            <div class="bar-item">
              <div class="bar-head"><span>${b.label}</span><strong>${b.value}</strong></div>
              <div class="bar-track"><div class="bar-fill ${b.tone || "mint"}" style="width:${b.pct}%"></div></div>
            </div>`).join("")}</div>`
        : "";

      const rowsHtml = (d.rows || []).length
        ? `<div class="card-rows">${d.rows.map((r) => `
            <div class="kv-row"><span class="kv-key">${r.label}</span><span class="kv-val">${r.value}</span></div>`).join("")}</div>`
        : "";

      return `
        <article class="glass-card device-card ${d.featured ? "featured" : ""}" data-device-id="${d.id}" tabindex="0" role="button" aria-label="Inspect ${d.name}">
          <div class="card-top">
            <span class="route-badge"><span class="route-dot ${d.status}"></span>${d.status_label}</span>
            <span class="card-more">•••</span>
          </div>
          <div class="device-art">${getHardwareSvg(d.illustration)}</div>
          <div>
            <h2 class="device-title">${d.name}</h2>
            <p class="device-sub">${d.subtitle}</p>
          </div>
          ${sparksHtml}
          ${barsHtml}
          ${rowsHtml}
        </article>`;
    }).join("");

    grid.querySelectorAll(".device-card").forEach((el) => {
      const open = () => openDeviceModal(el.dataset.deviceId);
      el.addEventListener("click", open);
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
      });
    });
  }

  function renderTrafficWidget() {
    const data = activeData();
    if (!data) return;
    const t = data.traffic;
    document.getElementById("trafficOnlineCount").textContent = `${t.hub.online} of ${t.hub.total} online`;
    document.getElementById("miniTopology").innerHTML = buildTopologySvg(t, false);
    document.getElementById("miniTrafficStreams").innerHTML = t.streams.slice(0, 2).map((s) => `
      <div class="stream-block">
        <div class="stream-head">
          <span class="stream-name">
            <span class="route-dot ${s.route.toLowerCase() === "direct" ? "direct" : "relay"}"></span>
            ${s.name}
            <span class="stream-route">${s.route}</span>
          </span>
          <span class="stream-rate">${s.rate_label}</span>
        </div>
        ${buildDualStreamSvg(s.sent, s.recv, "mini-" + s.id, 42)}
        <div class="stream-totals">
          <span class="legend-sent">Sent ${s.sent_total}</span>
          <span class="legend-recv">Received ${s.recv_total}</span>
        </div>
      </div>`).join("");
  }

  function renderModelsWidget() {
    const data = activeData();
    if (!data) return;
    const lm = data.snapshot.local_models;
    const isSim = state.demo || lm.simulated;
    document.getElementById("modelsHost").textContent = lm.host.split(" (")[0];

    const list = document.getElementById("modelsList");
    list.innerHTML = lm.models.map((m) => {
      const st = state.speedTests[m.id];
      const running = st && (st.phase === "loading" || st.phase === "decoding");
      let stageHtml = "";

      if (st && st.phase === "loading") {
        stageHtml = `
          <div class="speedtest-stage">
            <div class="st-header">
              <span class="st-phase">Loading model…</span>
              <span class="st-metric">${st.load_s.toFixed(2)} s</span>
            </div>
            <div class="st-progress-track"><div class="st-progress-fill" style="width:${Math.round(st.progress * 100)}%"></div></div>
          </div>`;
      } else if (st && st.phase === "decoding") {
        const bars = Array.from({ length: 28 }, (_, i) => {
          const active = i / 28 <= st.progress;
          const h = active ? 24 + Math.round(Math.abs(Math.sin(i * 0.8 + st.tick * 0.7)) * 72) : 22 + ((i * 17) % 35);
          return `<span class="wave-bar ${active ? "" : "dim"}" style="height:${h}%"></span>`;
        }).join("");
        stageHtml = `
          <div class="speedtest-stage">
            <div class="st-header">
              <span class="st-phase">Decoding</span>
              <span class="st-metric">${st.tok_s.toFixed(1)} tok/s</span>
            </div>
            <div class="waveform">${bars}</div>
            <div class="st-progress-track"><div class="st-progress-fill" style="width:${Math.round(st.progress * 100)}%"></div></div>
          </div>`;
      } else if (st && st.phase === "done") {
        stageHtml = `
          <div class="speedtest-stage">
            <div class="st-result-row">
              <div class="st-result-nums">
                <strong>${st.tok_s.toFixed(1)} tok/s decode</strong>
                <span>Load ${st.load_s.toFixed(2)} s</span>
              </div>
              <span class="mem-badge"><span class="route-dot ${st.error ? "offline" : "direct"}"></span>${st.error ? escHtml(st.error) : "Memory released"}</span>
            </div>
          </div>`;
      }

      return `
        <div class="model-row">
          <div class="model-head">
            <span class="model-name">${m.name}</span>
            <span class="model-ready"><span class="route-dot ${m.status === "standby" || m.status === "missing" ? "offline" : "direct"}"></span>${(m.status || "ready").replace(/^./, (c) => c.toUpperCase())}</span>
          </div>
          <div class="model-sub-row">
            <div class="model-meta">
              ${m.engine} · ${m.quant} · ${m.size}
              ${isSim ? '<span class="sim-tag">Simulated demo data</span>' : ""}
            </div>
            <button class="speedtest-btn" data-model-id="${m.id}" ${running ? "disabled" : ""}>
              <span>${running ? "▶ Running…" : "▶ Run speed test"}</span>
            </button>
          </div>
          ${stageHtml}
        </div>`;
    }).join("");

    list.querySelectorAll(".speedtest-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        runSpeedTest(btn.dataset.modelId);
      });
    });
  }

  function renderAgents() {
    const data = activeData();
    if (!data) return;
    const all = data.snapshot.agents;
    const counts = { running: 0, scheduled: 0, idle: 0 };
    all.forEach((a) => { if (counts[a.status] !== undefined) counts[a.status]++; });
    document.getElementById("agentsSummary").textContent = `${counts.running} running · ${counts.scheduled} scheduled · ${counts.idle} idle`;

    const shown = state.agentFilter === "all" ? all : all.filter((a) => a.status === state.agentFilter);
    document.getElementById("agentsList").innerHTML = shown.map((a) => `
      <div class="agent-row">
        <div><span class="state-pill ${a.status}"><span class="route-dot ${a.status === "running" ? "direct" : a.status === "scheduled" ? "relay" : "offline"}"></span>${a.status_label}</span></div>
        <div><div class="row-primary">${a.name}</div><div class="row-sub">${a.endpoint}</div></div>
        <div class="row-detail">${a.host}</div>
        <div class="row-detail">${a.detail}</div>
        <div class="row-mono">${a.uptime}</div>
      </div>`).join("");
  }

  function renderActivity() {
    const data = activeData();
    if (!data) return;
    document.getElementById("activityFeed").innerHTML = data.activity.events.map((ev) => `
      <div class="activity-row">
        <div class="act-time">${ev.time}</div>
        <div class="act-source"><span class="sev-dot ${ev.severity}"></span>${ev.source}</div>
        <div class="row-detail">${ev.host}</div>
        <div class="row-detail">${ev.message}</div>
      </div>`).join("");
  }

  function renderAll() {
    renderHeader();
    renderDevices();
    renderTrafficWidget();
    renderModelsWidget();
    renderAgents();
    renderActivity();
    renderLlmBrains();
    if (state.modalType === "topology") renderTopologyModalBody();
  }

  /* ---------- LLM Brains & Zero Data Retention ---------- */
  const llmUi = { testing: false, message: "", open: {} };

  function escHtml(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function fmtLocalTime(isoStr) {
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return "—";
    return d.toLocaleString(undefined, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  function brainSvg(uid, status) {
    const gid = `brainFill-${uid}`;
    return `
      <svg class="brain-svg" viewBox="0 0 120 106" aria-hidden="true">
        <defs>
          <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="0.16" />
            <stop offset="100%" stop-color="#ffffff" stop-opacity="0.02" />
          </linearGradient>
        </defs>
        <!-- brain silhouette: two hemispheres with lobes -->
        <path class="brain-fill" opacity="0.22" d="M60 14 C56 6 44 4 38 10 C30 6 20 11 20 20 C10 22 6 33 12 41 C4 47 6 59 14 63 C12 73 21 82 31 80 C36 89 50 90 56 82 L60 84 L64 82 C70 90 84 89 89 80 C99 82 108 73 106 63 C114 59 116 47 108 41 C114 33 110 22 100 20 C100 11 90 6 82 10 C76 4 64 6 60 14 Z" />
        <path fill="url(#${gid})" d="M60 14 C56 6 44 4 38 10 C30 6 20 11 20 20 C10 22 6 33 12 41 C4 47 6 59 14 63 C12 73 21 82 31 80 C36 89 50 90 56 82 L60 84 L64 82 C70 90 84 89 89 80 C99 82 108 73 106 63 C114 59 116 47 108 41 C114 33 110 22 100 20 C100 11 90 6 82 10 C76 4 64 6 60 14 Z" />
        <path class="brain-outline" fill="none" stroke-width="2.4" stroke-linejoin="round" d="M60 14 C56 6 44 4 38 10 C30 6 20 11 20 20 C10 22 6 33 12 41 C4 47 6 59 14 63 C12 73 21 82 31 80 C36 89 50 90 56 82 L60 84 L64 82 C70 90 84 89 89 80 C99 82 108 73 106 63 C114 59 116 47 108 41 C114 33 110 22 100 20 C100 11 90 6 82 10 C76 4 64 6 60 14 Z" />
        <!-- stem -->
        <path class="brain-outline" fill="none" stroke-width="2.2" stroke-linecap="round" d="M56 83 C55 91 57 97 62 100 M64 83 C66 90 70 93 75 94" />
        <!-- central fissure -->
        <path class="neural" fill="none" stroke-width="1.8" stroke-linecap="round" d="M60 14 C58 28 62 40 60 52 C58 64 62 74 60 84" opacity="0.9" />
        <!-- gyri / folds -->
        <g class="neural" fill="none" stroke-width="1.5" stroke-linecap="round" opacity="0.85">
          <path d="M38 11 C40 18 34 22 38 28 C42 33 36 38 40 44" />
          <path d="M21 21 C28 22 30 28 26 33" />
          <path d="M13 41 C20 40 26 44 24 51 C22 56 27 58 31 56" />
          <path d="M15 64 C22 64 24 70 30 69 C35 68 38 73 36 78" />
          <path d="M40 46 C46 44 50 48 48 54 C46 60 51 64 55 62" />
          <path d="M31 80 C34 74 40 74 43 78" />
          <path d="M82 11 C80 18 86 22 82 28 C78 33 84 38 80 44" />
          <path d="M99 21 C92 22 90 28 94 33" />
          <path d="M107 41 C100 40 94 44 96 51 C98 56 93 58 89 56" />
          <path d="M105 64 C98 64 96 70 90 69 C85 68 82 73 84 78" />
          <path d="M80 46 C74 44 70 48 72 54 C74 60 69 64 65 62" />
          <path d="M89 80 C86 74 80 74 77 78" />
        </g>
        <!-- neural circuit nodes -->
        <g>
          <circle class="neuron" cx="38" cy="28" r="2.1" /><circle class="neuron" cx="40" cy="44" r="2.1" />
          <circle class="neuron" cx="26" cy="33" r="1.8" /><circle class="neuron" cx="31" cy="56" r="2.1" />
          <circle class="neuron" cx="48" cy="54" r="1.8" /><circle class="neuron" cx="36" cy="78" r="1.8" />
          <circle class="neuron" cx="82" cy="28" r="2.1" /><circle class="neuron" cx="80" cy="44" r="2.1" />
          <circle class="neuron" cx="94" cy="33" r="1.8" /><circle class="neuron" cx="89" cy="56" r="2.1" />
          <circle class="neuron" cx="72" cy="54" r="1.8" /><circle class="neuron" cx="84" cy="78" r="1.8" />
        </g>
      </svg>`;
  }

  function zdrShieldSvg(state) {
    const palette = {
      verified: ["#34d399", "#065f46", "#ecfdf5"],
      partial: ["#fbbf24", "#78350f", "#fffbeb"],
      unverified: ["#fbbf24", "#78350f", "#fffbeb"],
      failed: ["#fb7185", "#881337", "#fff1f2"],
    }[state] || ["#94a3b8", "#334155", "#f8fafc"];
    const inner = state === "verified"
      ? `<path d="M13.2 21.5l3.2 3.2 6.4-6.8" fill="none" stroke="${palette[2]}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />`
      : state === "failed"
        ? `<path d="M15 17l6 6M21 17l-6 6" stroke="${palette[2]}" stroke-width="2.4" stroke-linecap="round" />`
        : `<path d="M18 15.5v6" stroke="${palette[2]}" stroke-width="2.6" stroke-linecap="round" /><circle cx="18" cy="25" r="1.5" fill="${palette[2]}" />`;
    return `
      <svg class="zdr-shield" viewBox="0 0 36 42" aria-hidden="true">
        <path d="M18 1.5l15 5.2v12.1c0 9.6-6.2 17.6-15 21.2C9.2 36.4 3 28.4 3 18.8V6.7L18 1.5z" fill="${palette[1]}" stroke="${palette[0]}" stroke-width="2" stroke-linejoin="round" />
        <rect x="11.5" y="9" width="13" height="3" rx="1.5" fill="${palette[0]}" opacity="0.0" />
        <text x="18" y="13.6" text-anchor="middle" font-size="7.2" font-weight="800" letter-spacing="0.6" fill="${palette[0]}">ZDR</text>
        ${inner}
      </svg>`;
  }

  const LLM_STATUS_LABEL = {
    healthy: "Healthy", degraded: "Degraded", down: "Down", not_configured: "Not configured",
    untested: "Not tested yet", skipped: "Skipped",
  };

  function brainCardHtml(m, idx) {
    const status = m.status || "untested";
    const z = m.zdr || { state: "unverified", label: "ZDR Unverified", summary: "Not checked", checks: [] };
    const zState = z.state || (z.verified ? "verified" : "unverified");
    const lat = typeof m.latency_ms === "number" ? (m.latency_ms >= 1000 ? (m.latency_ms / 1000).toFixed(2) + " s" : m.latency_ms + " ms") : "—";
    const tps = typeof m.tokens_per_sec === "number" ? m.tokens_per_sec.toFixed(1) : "—";
    const runtime = m.runtime || "";
    const model = m.model ? ` · ${m.model}` : "";
    const streak = typeof m.pass_streak === "number" ? ` · streak ${m.pass_streak}` : "";
    const checks = (z.checks || []).map((c) => `<li class="${c.ok ? "ok" : "bad"}"><span class="ck">${c.ok ? "✓" : "!"}</span><span>${escHtml(c.text)}</span></li>`).join("");
    const open = llmUi.open[m.id] ? "" : " open"; // checks visible by default; badge click collapses
    return `
      <article class="brain-card ${escHtml(status)}${open}" data-llm-id="${escHtml(m.id)}">
        <div class="brain-top">
          <div class="brain-art">${brainSvg(idx, status)}</div>
          <div class="brain-id">
            <span class="brain-name">${escHtml(m.name)}</span>
            <span class="brain-status">${escHtml(LLM_STATUS_LABEL[status] || status)}</span>
            <span class="brain-meta">${escHtml(runtime)}${escHtml(model)} · ${m.group === "local" ? "local" : "cloud"}${escHtml(streak)}</span>
          </div>
        </div>
        <div class="brain-body">
          <button class="zdr-badge ${escHtml(zState)}" type="button" data-zdr-toggle="${escHtml(m.id)}" aria-expanded="${llmUi.open[m.id] ? "true" : "false"}" title="Show ZDR checks">
            ${zdrShieldSvg(zState)}
            <span class="zdr-text">
              <span class="zdr-label">${escHtml(z.label || "ZDR Unverified")}</span>
              <span class="zdr-caption">ZERO DATA RETENTION</span>
              <span class="zdr-summary">${escHtml(z.summary || "")}</span>
            </span>
          </button>
          <ul class="zdr-checks">${checks}</ul>
          <div class="brain-metrics">
            <div class="brain-metric"><span class="brain-metric-k">Latency</span><span class="brain-metric-v">${lat}</span></div>
            <div class="brain-metric"><span class="brain-metric-k">Tokens/sec</span><span class="brain-metric-v">${tps}</span></div>
            <div class="brain-metric"><span class="brain-metric-k">Last 12h test</span><span class="brain-metric-v">${fmtLocalTime(m.checked_at)}</span></div>
            <div class="brain-metric"><span class="brain-metric-k">Next test</span><span class="brain-metric-v">${fmtLocalTime(m.next_check_at)}</span></div>
          </div>
          ${m.error ? `<div class="brain-error">${escHtml(m.error)}</div>` : ""}
        </div>
      </article>`;
  }

  function renderOpenRouterCredit(c) {
    const box = document.getElementById("openrouterCredit");
    if (!box) return;
    c = c || { status: "untested", label: "Not checked yet" };
    const st = c.status || "untested";
    box.className = `glass-card or-credit ${st}`;
    const money = (v) => (typeof v === "number" ? "$" + v.toFixed(2) : "—");
    const th = c.thresholds || { green: 10, amber: 2 };
    const sub = c.error ? escHtml(c.error)
      : `Green ≥ $${Number(th.green).toFixed(2)} · Amber ≥ $${Number(th.amber).toFixed(2)} · checked ${fmtLocalTime(c.checked_at)}`;
    box.innerHTML = `
      <div class="or-light"><div class="or-light-core"></div></div>
      <div class="or-main">
        <div class="or-title-row"><span class="or-title">OpenRouter credit</span><span class="or-status">${escHtml(c.label || st)}</span></div>
        <div class="or-sub">${sub}</div>
      </div>
      <div class="or-figures">
        <div><div class="or-fig-label">Remaining</div><div class="or-fig-val">${money(c.remaining_usd)}</div></div>
        <div><div class="or-fig-label">Total usage</div><div class="or-fig-val small">${money(c.total_usage_usd)}</div></div>
        <div><div class="or-fig-label">Last check</div><div class="or-fig-val small">${fmtLocalTime(c.checked_at)}</div></div>
      </div>`;
  }

  function renderLlmBrains() {
    const data = activeData();
    const section = document.getElementById("llmSection");
    if (!data || !section) return;
    // The sanitized demo dataset has no LLM probe data; keep showing the real/preview probe result.
    const h = (data.snapshot && data.snapshot.llm_health) || (state.live && state.live.snapshot && state.live.snapshot.llm_health) || null;
    const models = h && Array.isArray(h.models) ? h.models : [];
    const local = models.filter((m) => m.group !== "cloud");
    const cloud = models.filter((m) => m.group === "cloud");
    document.getElementById("localBrains").innerHTML = local.map((m, i) => brainCardHtml(m, "l" + i)).join("") || `<p class="brain-meta">No local models reported.</p>`;
    document.getElementById("cloudBrains").innerHTML = cloud.map((m, i) => brainCardHtml(m, "c" + i)).join("") || `<p class="brain-meta">No cloud models reported.</p>`;
    renderOpenRouterCredit(h && h.openrouter_credit);

    const sub = document.getElementById("llmSubtitle");
    if (!h) sub.textContent = "12-hour health + ZDR test · no data yet";
    else if (h.source === "fallback-discovery") sub.textContent = "12-hour health + ZDR test · probe has not run yet (showing discovered models)";
    else sub.textContent = `12-hour health + ZDR test · last run ${fmtLocalTime(h.checked_at)}${h.simulated ? " · simulated preview data" : ""}${h.stale ? " · STALE (over 26h old)" : ""}`;
    document.getElementById("llmSchedule").innerHTML = (h && h.next_check_at ? `Next scheduled test ${fmtLocalTime(h.next_check_at)}` : "") + (llmUi.message ? ` <span class="llm-test-msg">${escHtml(llmUi.message)}</span>` : "");
    const btn = document.getElementById("llmTestBtn");
    btn.disabled = llmUi.testing;
    btn.textContent = llmUi.testing ? "Testing…" : "Test Now";

    section.querySelectorAll("[data-zdr-toggle]").forEach((b) => {
      b.addEventListener("click", () => {
        const id = b.dataset.zdrToggle;
        llmUi.open[id] = !llmUi.open[id];
        renderLlmBrains();
      });
    });
  }

  async function runLlmProbeNow() {
    if (llmUi.testing) return;
    if (window.__STANDALONE_PREVIEW__ || !window.location.protocol.startsWith("http")) {
      llmUi.message = "Preview only — Test Now runs the real probe on the dashboard host";
      renderLlmBrains();
      return;
    }
    llmUi.testing = true;
    llmUi.message = "";
    renderLlmBrains();
    try {
      const res = await fetch("/api/llm-probe", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok && !body.running) {
        llmUi.message = body.reason || `Test not started (${res.status})`;
        llmUi.testing = false;
        renderLlmBrains();
        return;
      }
      if (!res.ok) llmUi.message = body.reason || "A test is already running";
      const started = Date.now();
      const poll = async () => {
        try {
          const st = await fetch("/api/llm-probe").then((r) => r.json());
          if (!st.running || Date.now() - started > 15 * 60 * 1000) {
            llmUi.testing = false;
            llmUi.message = st.error ? `Test finished with error: ${st.error}` : (body.simulated ? "Preview test finished (simulated)" : "Test finished");
            await loadData();
            return;
          }
        } catch (e) { /* keep polling */ }
        setTimeout(poll, 2500);
      };
      setTimeout(poll, 2000);
    } catch (e) {
      llmUi.testing = false;
      llmUi.message = "Could not start the test";
      renderLlmBrains();
    }
  }

  /* ---------- Modals ---------- */
  function openModal(html) {
    document.getElementById("modalBody").innerHTML = html;
    const bd = document.getElementById("modalBackdrop");
    bd.classList.add("open");
    bd.setAttribute("aria-hidden", "false");
  }

  function closeModal() {
    state.modalType = null;
    state.modalDeviceId = null;
    const bd = document.getElementById("modalBackdrop");
    bd.classList.remove("open");
    bd.setAttribute("aria-hidden", "true");
  }

  function openDeviceModal(deviceId) {
    const data = activeData();
    const d = data.snapshot.devices.find((x) => x.id === deviceId);
    if (!d) return;
    state.modalType = "device";
    state.modalDeviceId = deviceId;

    const services = (d.details.services || []).map((s) => `
      <div class="service-item">
        <div><strong>${s.name}</strong><span class="service-port">${s.port}</span></div>
        <span class="state-pill ${s.state}">${s.state}</span>
      </div>`).join("");

    openModal(`
      <div class="modal-header">
        <div class="modal-title-group">
          <div style="width:52px;height:36px;display:flex;align-items:center;justify-content:center">${getHardwareSvg(d.illustration)}</div>
          <div>
            <h2 class="modal-title" id="modalTitle">${d.name}</h2>
            <p class="modal-subtitle">${d.subtitle}</p>
          </div>
        </div>
        <span class="route-badge"><span class="route-dot ${d.status}"></span>${d.status_label}</span>
      </div>
      <div class="modal-grid">
        <div class="modal-stat"><div class="modal-stat-label">MagicDNS</div><div class="modal-stat-val">${d.magic_dns}</div></div>
        <div class="modal-stat"><div class="modal-stat-label">Tailscale IP</div><div class="modal-stat-val">${d.ip}</div></div>
        <div class="modal-stat"><div class="modal-stat-label">Route &amp; Latency</div><div class="modal-stat-val">${d.details.route}${d.latency_ms === "—" || d.latency_ms == null ? "" : " · " + d.latency_ms + " ms"}</div></div>
        <div class="modal-stat"><div class="modal-stat-label">Operating System</div><div class="modal-stat-val">${d.details.os}</div></div>
        <div class="modal-stat"><div class="modal-stat-label">Hardware</div><div class="modal-stat-val">${d.details.hardware}</div></div>
        <div class="modal-stat"><div class="modal-stat-label">Key Expiry</div><div class="modal-stat-val">${d.details.key_expiry} (v${d.details.tailscale_version})</div></div>
      </div>
      <div class="section-meta-row"><span class="section-kicker">Services on this node</span></div>
      <div class="modal-services">${services}</div>
    `);
  }

  function renderTopologyModalBody() {
    const data = activeData();
    const t = data.traffic;
    const streamsHtml = t.streams.map((s) => `
      <div class="stream-block">
        <div class="stream-head">
          <span class="stream-name">
            <span class="route-dot ${s.route.toLowerCase() === "direct" ? "direct" : "relay"}"></span>
            ${s.name}
            <span class="stream-route">${s.route}</span>
          </span>
          <span class="stream-rate">${s.rate_label}</span>
        </div>
        ${buildDualStreamSvg(s.sent, s.recv, "exp-" + s.id, 56)}
        <div class="stream-totals">
          <span class="legend-sent">Sent ${s.sent_total}</span>
          <span class="legend-recv">Received ${s.recv_total}</span>
        </div>
      </div>`).join("");

    openModal(`
      <div class="modal-header">
        <div class="modal-title-group">
          <svg class="accent-icon" viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2 10h3l2-5.5 3 11 2-5.5h6"/></svg>
          <div>
            <h2 class="modal-title" id="modalTitle">Tailscale traffic</h2>
            <p class="modal-subtitle">${t.hub.label} live mesh topology &amp; real-time throughput</p>
          </div>
        </div>
        <span class="widget-meta">${t.hub.online} of ${t.hub.total} online</span>
      </div>
      <div class="expanded-topo">${buildTopologySvg(t, true)}</div>
      <div class="traffic-streams">${streamsHtml}</div>
    `);
  }

  function openTopologyModal() {
    state.modalType = "topology";
    renderTopologyModalBody();
  }

  /* ---------- Local Model Speed Test ---------- */
  async function runSpeedTest(modelId) {
    const data = activeData();
    const model = data.snapshot.local_models.models.find((m) => m.id === modelId);
    if (!model) return;

    state.speedTests[modelId] = { phase: "loading", progress: 0.08, load_s: 0.0, tok_s: 0, tick: 0 };
    renderModelsWidget();

    const canCallApi = window.location.protocol.startsWith("http") && !window.__STANDALONE_PREVIEW__;
    if (canCallApi) {
      try {
        const res = await fetch("/api/speedtest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model_id: modelId, demo: state.demo }),
        });
        if (res.ok && res.body) {
          const reader = res.body.getReader();
          const decoder = new TextDecoder();
          let buf = "";
          let tick = 0;
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            const lines = buf.split("\n");
            buf = lines.pop() || "";
            for (const line of lines) {
              if (!line.trim()) continue;
              const ev = JSON.parse(line);
              tick += 1;
              state.speedTests[modelId] = { ...ev, tick };
              renderModelsWidget();
            }
          }
          return;
        }
      } catch (_err) {
        // Fallback to local simulation below
      }
    }

    // Standalone / client-side realistic 3-phase speed test
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const loadSteps = 8;
    const t0 = performance.now();
    for (let i = 1; i <= loadSteps; i++) {
      await sleep(110);
      state.speedTests[modelId] = {
        phase: "loading",
        progress: i / loadSteps,
        load_s: (performance.now() - t0) / 1000,
        tok_s: 0,
        tick: i,
      };
      renderModelsWidget();
    }
    const finalLoad = Number((model.load_s + (Math.random() - 0.5) * 0.14).toFixed(2));
    const decodeSteps = 16;
    for (let i = 1; i <= decodeSteps; i++) {
      await sleep(95);
      const ramp = Math.min(1, 0.64 + (i / decodeSteps) * 0.4);
      const tok = Number((model.target_tok_s * ramp + (Math.random() - 0.5) * 3.2).toFixed(1));
      state.speedTests[modelId] = {
        phase: "decoding",
        progress: i / decodeSteps,
        load_s: finalLoad,
        tok_s: Math.max(8, tok),
        tick: i,
      };
      renderModelsWidget();
    }
    state.speedTests[modelId] = {
      phase: "done",
      tok_s: Number((model.target_tok_s + (Math.random() - 0.5) * 1.4).toFixed(1)),
      load_s: finalLoad,
      memory_released: true,
    };
    renderModelsWidget();
  }

  /* ---------- Live Sparkline & Clock Ticks ---------- */
  function updateClock() {
    const el = document.getElementById("ukClock");
    if (!el) return;
    try {
      const fmt = new Intl.DateTimeFormat(undefined, {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
        timeZoneName: "short",
      });
      el.textContent = fmt.format(new Date());
    } catch (_e) {
      el.textContent = new Date().toLocaleTimeString("en-GB");
    }
  }

  function nudgeSeries(arr, delta, lo = 5, hi = 94) {
    const last = arr[arr.length - 1] ?? 30;
    const next = Math.max(lo, Math.min(hi, last + (Math.random() - 0.48) * delta));
    arr.shift();
    arr.push(Number(next.toFixed(1)));
    return next;
  }

  function liveTick() {
    const data = activeData();
    if (!data) return;
    const liveMode = !state.demo && data.snapshot && data.snapshot.mode === "live";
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
    data.traffic.streams.forEach((s) => {
      const latest = nudgeSeries(s.sent, 14, 10, 90);
      nudgeSeries(s.recv, 12, 8, 86);
      if (s.rate_label.includes("MB/s")) {
        s.rate_label = `${(1.4 + (latest / 100) * 2.4).toFixed(2)} MB/s`;
      } else {
        s.rate_label = `${Math.round(140 + latest * 8.5)} KB/s`;
      }
    });
    renderTrafficWidget();
    if (state.modalType === "topology") {
      renderTopologyModalBody();
    }
  }

  /* ---------- Tab & Event Wiring ---------- */
  function switchTab(tab) {
    state.tab = tab;
    document.querySelectorAll(".nav-btn").forEach((b) => {
      const active = b.dataset.tab === tab;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", String(active));
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tab}`);
    });
  }

  function wireEvents() {
    document.querySelectorAll(".nav-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.querySelectorAll("#categoryPills .filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.category = pill.dataset.category;
        document.querySelectorAll("#categoryPills .filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
        renderDevices();
      });
    });

    document.querySelectorAll("#agentFilterPills .filter-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        state.agentFilter = pill.dataset.agentStatus;
        document.querySelectorAll("#agentFilterPills .filter-pill").forEach((p) => p.classList.toggle("active", p === pill));
        renderAgents();
      });
    });

    document.getElementById("deviceSearch").addEventListener("input", (e) => {
      state.search = e.target.value;
      renderDevices();
    });

    document.getElementById("demoToggle").addEventListener("click", () => {
      state.demo = !state.demo;
      state.speedTests = {};
      renderAll();
    });

    document.getElementById("llmTestBtn").addEventListener("click", runLlmProbeNow);

    document.getElementById("refreshBtn").addEventListener("click", async () => {
      const btn = document.getElementById("refreshBtn");
      btn.classList.add("spinning");
      await loadData();
      setTimeout(() => btn.classList.remove("spinning"), 450);
    });

    const tw = document.getElementById("trafficWidget");
    tw.addEventListener("click", openTopologyModal);
    tw.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openTopologyModal(); }
    });

    document.getElementById("modalClose").addEventListener("click", closeModal);
    document.getElementById("modalBackdrop").addEventListener("click", (e) => {
      if (e.target.id === "modalBackdrop") closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });

    // Left Floating Icon Rail
    document.querySelectorAll(".rail-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".rail-btn").forEach((b) => b.classList.toggle("active", b === btn));
        const action = btn.dataset.rail;
        if (action === "devices") {
          switchTab("devices");
          state.category = "all";
          document.querySelectorAll("#categoryPills .filter-pill").forEach((p) => p.classList.toggle("active", p.dataset.category === "all"));
          renderDevices();
        } else if (action === "topology") {
          switchTab("devices");
          openTopologyModal();
        } else if (action === "models") {
          switchTab("devices");
          document.getElementById("modelsWidget").scrollIntoView({ behavior: "smooth", block: "center" });
        } else if (action === "cat-computers" || action === "cat-vms") {
          switchTab("devices");
          const cat = action === "cat-computers" ? "computers" : "vms";
          state.category = cat;
          document.querySelectorAll("#categoryPills .filter-pill").forEach((p) => p.classList.toggle("active", p.dataset.category === cat));
          renderDevices();
        } else if (action === "agents") {
          switchTab("agents");
        } else if (action === "activity") {
          switchTab("activity");
        }
      });
    });
  }

  /* ---------- Data Loader ---------- */
  async function loadData() {
    const inlineEl = document.getElementById("inline-data");
    if (inlineEl && inlineEl.textContent.trim()) {
      window.__STANDALONE_PREVIEW__ = true;
      state.live = JSON.parse(inlineEl.textContent);
    } else {
      const [snapshot, traffic, activity] = await Promise.all([
        fetch("/api/snapshot").then((r) => r.json()),
        fetch("/api/traffic").then((r) => r.json()),
        fetch("/api/activity").then((r) => r.json()),
      ]);
      state.live = { snapshot, traffic, activity };
    }
    state.demoData = buildDemoDataset();
    renderAll();
  }

  /* ---------- Boot ---------- */
  wireEvents();
  updateClock();
  setInterval(updateClock, 1000);
  loadData().then(() => {
    state.tickTimer = setInterval(liveTick, 1800);
  });
})();
