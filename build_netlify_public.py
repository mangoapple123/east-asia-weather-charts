#!/usr/bin/env python3
"""Generate standalone zero-CDN PWA public/index.html for Netlify from app_template.html."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
GITHUB_RAW_GFS = "https://raw.githubusercontent.com/mangoapple123/east-asia-weather-charts/main/public/data/gfs_east_asia.json"

PWA_HEAD_TAGS = """  <meta name="description" content="中央氣象署 ASAS 標準底圖｜NOAA GFS 0.5° 地面至 300 hPa 五層互動綜觀天氣圖（含低壓中心與冷暖滯留鋒面）" />
  <meta name="theme-color" content="#0f172a" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="東亞天氣圖" />
  <link rel="manifest" href="/manifest.webmanifest" />
  <link rel="apple-touch-icon" href="/icons/icon-192.png" />"""

STANDALONE_UTILITY_CSS = """    :root {
      --background: #0f172a;
      --card: #162033;
      --border: rgba(148, 163, 184, 0.22);
      --foreground: #f1f5f9;
      --muted-foreground: #94a3b8;
      --primary: #2563eb;
      --primary-foreground: #ffffff;
      --secondary: rgba(148, 163, 184, 0.14);
    }
    button { cursor: pointer; font: inherit; color: inherit; background: transparent; border: none; }
    h1 { margin: 0; }
    .antialiased { -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; }
    .hidden { display: none !important; }
    .block { display: block; }
    .inline-block { display: inline-block; }
    .flex { display: flex; }
    .grid { display: grid; }
    .grid-cols-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .flex-1 { flex: 1 1 0%; }
    .flex-col { flex-direction: column; }
    .flex-wrap { flex-wrap: wrap; }
    .shrink-0 { flex-shrink: 0; }
    .items-center { align-items: center; }
    .items-end { align-items: flex-end; }
    .justify-between { justify-content: space-between; }
    .justify-center { justify-content: center; }
    .relative { position: relative; }
    .absolute { position: absolute; }
    .top-3 { top: 0.75rem; }
    .bottom-3 { bottom: 0.75rem; }
    .left-3 { left: 0.75rem; }
    .right-3 { right: 0.75rem; }
    .z-10 { z-index: 10; }
    .z-20 { z-index: 20; }
    .z-30 { z-index: 30; }
    .min-w-0 { min-width: 0; }
    .min-h-0 { min-height: 0; }
    .min-w-\\[200px\\] { min-width: 200px; }
    .w-2 { width: 0.5rem; }
    .w-8 { width: 2rem; }
    .w-full { width: 100%; }
    .w-\\[210px\\] { width: 210px; }
    .w-\\[285px\\] { width: 285px; }
    .w-\\[290px\\] { width: 290px; }
    .max-w-full { max-width: 100%; }
    .max-w-\\[430px\\] { max-width: 430px; }
    .max-w-\\[calc\\(100\\%-24px\\)\\] { max-width: calc(100% - 24px); }
    .h-1 { height: 0.25rem; }
    .h-2 { height: 0.5rem; }
    .h-8 { height: 2rem; }
    .h-full { height: 100%; }
    .h-\\[11px\\] { height: 11px; }
    .gap-1 { gap: 0.25rem; }
    .gap-1\\.5 { gap: 0.375rem; }
    .gap-2 { gap: 0.5rem; }
    .gap-2\\.5 { gap: 0.625rem; }
    .gap-3 { gap: 0.75rem; }
    .space-y-1 > :not([hidden]) ~ :not([hidden]) { margin-top: 0.25rem; }
    .space-y-1\\.5 > :not([hidden]) ~ :not([hidden]) { margin-top: 0.375rem; }
    .space-y-2 > :not([hidden]) ~ :not([hidden]) { margin-top: 0.5rem; }
    .space-y-4 > :not([hidden]) ~ :not([hidden]) { margin-top: 1rem; }
    .p-1\\.5 { padding: 0.375rem; }
    .p-3 { padding: 0.75rem; }
    .px-1\\.5 { padding-left: 0.375rem; padding-right: 0.375rem; }
    .px-2 { padding-left: 0.5rem; padding-right: 0.5rem; }
    .px-2\\.5 { padding-left: 0.625rem; padding-right: 0.625rem; }
    .px-3 { padding-left: 0.75rem; padding-right: 0.75rem; }
    .py-0\\.5 { padding-top: 0.125rem; padding-bottom: 0.125rem; }
    .py-1 { padding-top: 0.25rem; padding-bottom: 0.25rem; }
    .py-1\\.5 { padding-top: 0.375rem; padding-bottom: 0.375rem; }
    .py-2 { padding-top: 0.5rem; padding-bottom: 0.5rem; }
    .pb-2 { padding-bottom: 0.5rem; }
    .pt-3 { padding-top: 0.75rem; }
    .mb-1 { margin-bottom: 0.25rem; }
    .mb-1\\.5 { margin-bottom: 0.375rem; }
    .mb-2 { margin-bottom: 0.5rem; }
    .mt-0\\.5 { margin-top: 0.125rem; }
    .mt-1 { margin-top: 0.25rem; }
    .border { border-width: 1px; border-style: solid; border-color: var(--border); }
    .border-b { border-bottom-width: 1px; border-bottom-style: solid; border-bottom-color: var(--border); }
    .border-t { border-top-width: 1px; border-top-style: solid; border-top-color: var(--border); }
    .border-l { border-left-width: 1px; border-left-style: solid; border-left-color: var(--border); }
    .rounded { border-radius: 0.25rem; }
    .rounded-lg { border-radius: 0.5rem; }
    .rounded-xl { border-radius: 0.75rem; }
    .rounded-full { border-radius: 9999px; }
    .text-xs { font-size: 0.75rem; line-height: 1rem; }
    .text-sm { font-size: 0.875rem; line-height: 1.25rem; }
    .text-\\[10px\\] { font-size: 10px; line-height: 1.2; }
    .text-\\[11px\\] { font-size: 11px; line-height: 1.3; }
    .text-left { text-align: left; }
    .font-medium { font-weight: 500; }
    .font-semibold { font-weight: 600; }
    .font-mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
    .uppercase { text-transform: uppercase; }
    .tracking-tight { letter-spacing: -0.025em; }
    .tracking-wider { letter-spacing: 0.05em; }
    .leading-tight { line-height: 1.2; }
    .leading-snug { line-height: 1.375; }
    .leading-relaxed { line-height: 1.6; }
    .truncate { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .whitespace-nowrap { white-space: nowrap; }
    .overflow-hidden { overflow: hidden; }
    .overflow-x-auto { overflow-x: auto; }
    .overflow-y-auto { overflow-y: auto; }
    .opacity-40 { opacity: 0.4; }
    .opacity-75 { opacity: 0.75; }
    .pointer-events-none { pointer-events: none; }
    .pointer-events-auto { pointer-events: auto; }
    .cursor-pointer { cursor: pointer; }
    .shadow-sm { box-shadow: 0 1px 3px rgba(0, 0, 0, 0.28); }
    .shadow-md { box-shadow: 0 4px 12px rgba(0, 0, 0, 0.35); }
    .shadow-lg { box-shadow: 0 10px 24px rgba(0, 0, 0, 0.45); }
    .transition-all { transition: all 0.15s ease; }
    @media (min-width: 640px) {
      .sm\\:w-\\[240px\\] { width: 240px; }
      .sm\\:w-\\[300px\\] { width: 300px; }
      .sm\\:w-\\[325px\\] { width: 325px; }
    }"""

REMOTE_LIVE_UPDATER_SNIPPET = f"""    // =========================================================================
    // 14. BOOTSTRAP & AUTO-UPDATE LATEST INITIAL FIELD (Netlify + GitHub Live Feed)
    // =========================================================================
    const isHttpHosted = window.location.protocol === "http:" || window.location.protocol === "https:";
    const isLocalServer = window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1";
    const REMOTE_GFS_URL = "{GITHUB_RAW_GFS}";
    let toastTimer = null;

    if ("serviceWorker" in navigator && isHttpHosted && !isLocalServer) {{
      window.addEventListener("load", () => {{
        navigator.serviceWorker.register("/sw.js").catch(() => {{}});
      }});
    }}

    function showUpdateToast(msg) {{
      const el = document.getElementById("updateToast");
      if (!el) return;
      el.textContent = msg;
      el.classList.remove("hidden");
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => el.classList.add("hidden"), 5000);
    }}

    function getRunSignature(gfs) {{
      if (!gfs || !gfs.meta) return "";
      const m = gfs.meta;
      const rid = m.run_id || `${{m.run_date || ""}}_${{m.cycle || ""}}`;
      return `${{rid}}#${{(gfs.steps || []).length}}`;
    }}

    async function fetchBestGfsJson() {{
      // On Netlify/public hosting, check GitHub Raw auto-updated feed first so every 6-hour GFS run arrives automatically
      const urls = isLocalServer
        ? [`/data/gfs_east_asia.json?t=${{Date.now()}}`]
        : [`${{REMOTE_GFS_URL}}?t=${{Date.now()}}`, `/data/gfs_east_asia.json?t=${{Date.now()}}`];
      for (const u of urls) {{
        try {{
          const res = await fetch(u, {{ cache: "no-store" }});
          if (res.ok) return await res.json();
        }} catch (_) {{}}
      }}
      return null;
    }}

    async function applyDataset(newGfs, isLiveReload = false) {{
      const oldRun = state.gfs && state.gfs.meta ? (state.gfs.meta.run_id || `${{state.gfs.meta.run_date}}_${{state.gfs.meta.cycle}}`) : "";
      const newRun = newGfs.meta.run_id || `${{newGfs.meta.run_date}}_${{newGfs.meta.cycle}}`;

      state.gfs = newGfs;
      state.decodedCache.clear();

      if (isLiveReload && newRun !== oldRun) {{
        state.stepIdx = 0;
      }} else if (state.stepIdx >= state.gfs.steps.length) {{
        state.stepIdx = 0;
      }}

      const m = state.gfs.meta;
      document.getElementById("modelBadge").textContent = m.model;
      document.getElementById("initInfo").textContent =
        `最新初始場 Init: ${{m.init_cst}} (${{m.init_utc}}) · 中央氣象署 ASAS 標準底圖範圍`;

      buildTimeButtons();
      syncLevelUI();
      syncTimeUI();
      fitFixedDomain();
      await renderMap(false);

      if (isLiveReload) {{
        showUpdateToast(`✓ 初始場已更新至最新 (${{m.init_cst}})`);
      }}
    }}

    async function checkLiveServerStatus(silent = true) {{
      if (!isHttpHosted) return;
      document.getElementById("btnRefreshData").classList.remove("hidden");
      const pill = document.getElementById("liveStatusPill");
      pill.classList.remove("hidden");
      const lbl = document.getElementById("refreshLabel");

      if (isLocalServer) {{
        try {{
          const res = await fetch(`/api/status?t=${{Date.now()}}`, {{ cache: "no-store" }});
          if (!res.ok) return;
          const st = await res.json();
          if (st.updating) {{
            lbl.textContent = "檢查更新中…";
            pill.textContent = "正在抓取新初始場…";
            setTimeout(() => checkLiveServerStatus(false), 3000);
            return;
          }}
          lbl.textContent = "更新初始場";
          pill.textContent = st.last_checked_cst ? `自動追蹤 · 已檢查 ${{st.last_checked_cst.slice(11, 16)}}` : "自動追蹤最新初始場";
          const remoteSig = `${{st.run_id}}#${{st.steps_count}}`;
          if (st.run_id && st.steps_count > 0 && remoteSig !== getRunSignature(state.gfs)) {{
            const fresh = await fetchBestGfsJson();
            if (fresh) await applyDataset(fresh, true);
          }} else if (!silent) {{
            showUpdateToast(`目前已是最新初始場 (${{st.init_cst || state.gfs.meta.init_cst}})`);
          }}
        }} catch (_) {{}}
        return;
      }}

      // Public Netlify PWA mode: check latest auto-updated GFS dataset directly
      try {{
        const fresh = await fetchBestGfsJson();
        const nowStr = new Date().toLocaleTimeString("zh-TW", {{ hour12: false, hour: "2-digit", minute: "2-digit" }});
        lbl.textContent = "更新初始場";
        pill.textContent = `每日自動更新 · ${{nowStr}}`;
        if (fresh && getRunSignature(fresh) !== getRunSignature(state.gfs)) {{
          await applyDataset(fresh, true);
        }} else if (!silent && state.gfs) {{
          showUpdateToast(`目前已是最新初始場 (${{state.gfs.meta.init_cst}})`);
        }}
      }} catch (_) {{
        lbl.textContent = "更新初始場";
      }}
    }}

    document.getElementById("btnRefreshData").onclick = async () => {{
      if (!isHttpHosted) return;
      document.getElementById("refreshLabel").textContent = "檢查中…";
      if (isLocalServer) {{
        try {{
          await fetch("/api/refresh", {{ method: "POST" }});
          setTimeout(() => checkLiveServerStatus(false), 2000);
        }} catch (_) {{
          document.getElementById("refreshLabel").textContent = "更新初始場";
        }}
      }} else {{
        await checkLiveServerStatus(false);
      }}
    }};

    async function boot() {{
      try {{
        let loadedLive = false;
        if (isHttpHosted) {{
          try {{
            const [geoRes, liveGfs] = await Promise.all([
              fetch(`/data/east_asia_geo.json`, {{ cache: "default" }}),
              fetchBestGfsJson(),
            ]);
            if (geoRes.ok && liveGfs) {{
              state.geo = await geoRes.json();
              updateMapStyleButton();
              await applyDataset(liveGfs, false);
              loadedLive = true;
            }}
          }} catch (_) {{}}
        }}

        if (!loadedLive) {{
          if (window.__EMBEDDED_GEO__ && window.__EMBEDDED_GFS__) {{
            state.geo = window.__EMBEDDED_GEO__;
            updateMapStyleButton();
            await applyDataset(window.__EMBEDDED_GFS__, false);
          }} else {{
            throw new Error("找不到氣象資料來源");
          }}
        }}

        if (isHttpHosted) {{
          checkLiveServerStatus(true);
          setInterval(() => checkLiveServerStatus(true), isLocalServer ? 60000 : 600000);
        }}
      }} catch (err) {{
        console.error(err);
        document.getElementById("initInfo").textContent = `載入失敗: ${{err.message}}`;
      }}
    }}

    boot();
  }})();
  </script>
</body>
</html>"""


def main():
    tpl = (BASE_DIR / "app_template.html").read_text(encoding="utf-8")

    # 1. Replace external antigravity Tailwind script with PWA tags + pure standalone CSS
    tw_tag = '<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>'
    assert tw_tag in tpl, "Tailwind tag not found in app_template.html"
    html = tpl.replace(tw_tag, PWA_HEAD_TAGS, 1)

    style_marker = "<style>\n"
    assert style_marker in html, "<style> block not found"
    html = html.replace(style_marker, f"<style>\n{STANDALONE_UTILITY_CSS}\n", 1)

    # 2. Replace section 14 with Netlify + GitHub Raw live auto-updater + Service Worker
    sec14_marker = "    // =========================================================================\n    // 14. BOOTSTRAP & AUTO-UPDATE LATEST INITIAL FIELD"
    idx = html.find(sec14_marker)
    assert idx != -1, "Section 14 marker not found"
    html = html[:idx] + REMOTE_LIVE_UPDATER_SNIPPET + "\n"

    out = BASE_DIR / "public" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"[PUBLIC] Built zero-CDN PWA public/index.html ({out.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
