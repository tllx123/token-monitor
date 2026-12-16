/* Token Prism · 前端交互与 ECharts 液态玻璃双主题可视化 */
(function () {
  "use strict";

  const SOURCE_COLORS = {
    Antigravity: "#0EA5E9",
    WorkBuddy: "#10B981",
    CodeBuddy: "#6366F1",
    "Claude Code": "#F97316",
    Codex: "#8B5CF6",
    OpenCode: "#EC4899",
    "Gemini CLI": "#14B8A6",
  };

  const PALETTE = [
    "#0EA5E9",
    "#10B981",
    "#6366F1",
    "#F59E0B",
    "#EC4899",
    "#8B5CF6",
    "#14B8A6",
    "#F97316",
    "#64748B",
  ];

  const state = {
    theme: "light",
    currency: "CNY",
    exchangeRate: 7.25,
    preset: "this_month",
    startDate: "",
    endDate: "",
    granularity: "day",
    selectedSources: [], // 空数组表示全部
    selectedModel: "",
    trendMetric: "tokens", // tokens | cost
    trendStack: "source", // source | model
    trendType: "bar", // bar | line
    modelMetric: "tokens", // tokens | cost
    activeTab: "source_model",
    searchText: "",
    sortKey: "total_tokens",
    sortDesc: true,
    dashboard: null,
    pricingData: null,
    settingsData: null,
    draftPricingEdits: {},
    sessionDetail: null,
    sessionSort: "cost_desc",
    sessionModelFilter: "",
    sessionSearch: "",
    sessionGroupFilter: "",
    sessionViewMode: "flat",
    collapsedGroups: {},
    expandedSubagents: {},
  };

  const charts = {};
  let loadSeq = 0;

  function setLoading(active, text = "正在统计数据...") {
    const bar = document.getElementById("topLoadingBar");
    const pill = document.getElementById("loadingPill");
    const pillText = document.getElementById("loadingPillText");
    const body = document.getElementById("dashboardBody");
    if (pillText && text) pillText.textContent = text;
    if (bar) bar.classList.toggle("hidden", !active);
    if (pill) pill.classList.toggle("hidden", !active);
    if (body) body.classList.toggle("is-loading", active);
  }

  // ---- 工具函数 ----
  function formatLocalDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  }

  function computePresetRange(preset) {
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const dow = (today.getDay() + 6) % 7; // 周一 = 0

    if (preset === "today") {
      const d = formatLocalDate(today);
      return [d, d];
    }
    if (preset === "yesterday") {
      const yest = new Date(today);
      yest.setDate(today.getDate() - 1);
      const d = formatLocalDate(yest);
      return [d, d];
    }
    if (preset === "last_3d") {
      const start = new Date(today);
      start.setDate(today.getDate() - 2);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    if (preset === "this_week") {
      const start = new Date(today);
      start.setDate(today.getDate() - dow);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    if (preset === "last_week") {
      const end = new Date(today);
      end.setDate(today.getDate() - dow - 1);
      const start = new Date(end);
      start.setDate(end.getDate() - 6);
      return [formatLocalDate(start), formatLocalDate(end)];
    }
    if (preset === "last_7d") {
      const start = new Date(today);
      start.setDate(today.getDate() - 6);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    if (preset === "this_month") {
      const start = new Date(today.getFullYear(), today.getMonth(), 1);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    if (preset === "last_month") {
      const start = new Date(today.getFullYear(), today.getMonth() - 1, 1);
      const end = new Date(today.getFullYear(), today.getMonth(), 0);
      return [formatLocalDate(start), formatLocalDate(end)];
    }
    if (preset === "last_30d") {
      const start = new Date(today);
      start.setDate(today.getDate() - 29);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    if (preset === "this_year") {
      const start = new Date(today.getFullYear(), 0, 1);
      return [formatLocalDate(start), formatLocalDate(today)];
    }
    return ["", formatLocalDate(today)];
  }

  function fmtTokens(n) {
    const num = Number(n || 0);
    if (num >= 1e8) return (num / 1e8).toFixed(2) + " 亿";
    if (num >= 1e4) return (num / 1e4).toFixed(1) + " 万";
    return num.toLocaleString("zh-CN");
  }

  function fmtAxisTokens(n) {
    const num = Number(n || 0);
    if (num >= 1e8) return (num / 1e8).toFixed(1) + "亿";
    if (num >= 1e4) return (num / 1e4).toFixed(0) + "万";
    return String(num);
  }

  function fmtInt(n) {
    return Number(n || 0).toLocaleString("zh-CN");
  }

  function fmtMoney(val, currency) {
    const sym = currency === "USD" ? "$" : "¥";
    const v = Number(val || 0);
    if (v >= 1000) return sym + v.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (v >= 1) return sym + v.toFixed(2);
    return sym + v.toFixed(4);
  }

  function escHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg) {
    const box = document.getElementById("toastContainer");
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => el.remove(), 2600);
  }

  function sourceColor(name, idx) {
    return SOURCE_COLORS[name] || PALETTE[idx % PALETTE.length];
  }

  // ---- 通信层（统一走本地异步 HTTP /api/*，避免阻塞 WebView2 UI 渲染线程） ----
  async function apiCall(method, payload) {
    const routes = {
      dashboard: ["/api/dashboard", "POST"],
      session_detail: ["/api/session_detail", "POST"],
      refresh: ["/api/refresh", "POST"],
      get_pricing: ["/api/pricing", "GET"],
      save_pricing: ["/api/pricing", "POST"],
      reset_pricing: ["/api/pricing/reset", "POST"],
      get_settings: ["/api/settings", "GET"],
      save_settings: ["/api/settings", "POST"],
      export: ["/api/export", "POST"],
    };
    const [url, httpMethod] = routes[method];
    const opts = { method: httpMethod, headers: { "Content-Type": "application/json" } };
    if (httpMethod === "POST") opts.body = JSON.stringify(payload || {});
    const res = await fetch(url, opts);
    if (!res.ok) throw new Error(`API ${url} 失败: ${res.status}`);
    return await res.json();
  }

  // ---- 主题管理 ----
  function getChartThemeTokens() {
    const dark = state.theme === "dark";
    return {
      text: dark ? "#E2E8F0" : "#1E293B",
      subText: dark ? "#94A3B8" : "#475569",
      splitLine: dark ? "rgba(255,255,255,0.08)" : "rgba(15,23,42,0.08)",
      axisLine: dark ? "rgba(255,255,255,0.16)" : "rgba(15,23,42,0.16)",
      tooltipBg: dark ? "rgba(15, 23, 42, 0.90)" : "rgba(255, 255, 255, 0.92)",
      tooltipBorder: dark ? "rgba(255,255,255,0.18)" : "rgba(148,163,184,0.35)",
      heatEmpty: dark ? "rgba(30, 41, 59, 0.55)" : "rgba(226, 232, 240, 0.72)",
      heatBorder: dark ? "rgba(15, 23, 42, 0.9)" : "rgba(255, 255, 255, 0.85)",
      heatScale: dark
        ? ["#0C4A6E", "#0284C7", "#10B981", "#F59E0B"]
        : ["#BAE6FD", "#38BDF8", "#0284C7", "#1D4ED8"],
    };
  }

  function applyTheme(theme, persist = false) {
    state.theme = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", state.theme);
    localStorage.setItem("token_prism_theme", state.theme);
    if (persist) {
      apiCall("save_settings", { theme: state.theme }).catch(() => {});
    }
    if (state.dashboard) {
      renderCharts();
    }
  }

  // ---- 数据加载与刷新 ----
  async function loadDashboard(loadingText = "正在统计所选区间...") {
    const seq = ++loadSeq;
    const tStart = performance.now();
    setLoading(true, loadingText);

    const params = {
      start_date: state.startDate,
      end_date: state.endDate,
      granularity: state.granularity,
      sources: state.selectedSources,
      models: state.selectedModel ? [state.selectedModel] : [],
      stack_by: state.trendStack,
    };

    try {
      const data = await apiCall("dashboard", params);
      if (seq !== loadSeq) return;
      const elapsed = performance.now() - tStart;
      if (elapsed < 150 && !document.hidden) {
        await new Promise((resolve) => setTimeout(resolve, 150 - elapsed));
      }
      if (seq !== loadSeq) return;
      state.dashboard = data;
      state.currency = (data.meta && data.meta.currency) || state.currency;
      state.exchangeRate = (data.meta && data.meta.exchange_rate) || state.exchangeRate;
      renderAll();
    } catch (e) {
      if (seq === loadSeq) {
        showToast("加载数据失败: " + (e && e.message ? e.message : String(e)));
      }
    } finally {
      if (seq === loadSeq) {
        setLoading(false);
      }
    }
  }

  async function handleRefresh(force = false) {
    const btn = document.getElementById("refreshBtn");
    btn.classList.add("spinning");
    setLoading(true, force ? "正在全量重建缓存..." : "正在扫描本地最新日志...");
    try {
      const rep = await apiCall("refresh", { force });
      await loadDashboard("正在汇总最新统计...");
      showToast(`已同步 ${rep.total_files} 个文件（更新 ${rep.updated_files} 个，耗时 ${rep.elapsed_ms} ms）`);
    } catch (e) {
      setLoading(false);
      showToast("刷新失败: " + e.message);
    } finally {
      btn.classList.remove("spinning");
    }
  }

  // ---- 渲染各模块 ----
  function renderAll() {
    const d = state.dashboard;
    if (!d) return;

    // 同步状态文本
    const meta = d.meta || {};
    const statusEl = document.getElementById("syncStatusText");
    statusEl.textContent = `本地用量透镜 · 覆盖 ${meta.min_date || "--"} 至 ${meta.max_date || "--"} · 最近同步 ${meta.last_sync || "--"}`;

    // 币种按钮高亮
    document.querySelectorAll("#currencyToggle .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.currency === state.currency);
    });

    // 软件筛选胶囊
    renderSourceChips(meta.all_sources || []);

    // 模型过滤标签
    const modelBadge = document.getElementById("activeModelBadge");
    if (state.selectedModel) {
      modelBadge.classList.remove("hidden");
      document.getElementById("activeModelText").textContent = `模型: ${state.selectedModel}`;
    } else {
      modelBadge.classList.add("hidden");
    }

    // 未定价提示横幅
    const unpriced = (d.kpi && d.kpi.unpriced_models) || [];
    const banner = document.getElementById("unpricedBanner");
    if (unpriced.length > 0) {
      banner.classList.remove("hidden");
      document.getElementById("unpricedBannerText").textContent =
        `当前筛选区间有 ${unpriced.length} 个模型暂未配置参考单价（${unpriced.slice(0, 3).join("、")}${unpriced.length > 3 ? " 等" : ""}），费用统计中暂按 0 计。`;
    } else {
      banner.classList.add("hidden");
    }

    renderKPIs(d.kpi);
    renderCharts();
    renderTable();
  }

  function renderSourceChips(allSources) {
    const box = document.getElementById("sourceChips");
    const isAll = state.selectedSources.length === 0;
    let html = `<button type="button" class="source-chip ${isAll ? "active" : ""}" data-src="__ALL__"><span class="dot" style="--chip-color:#64748B"></span>全部软件</button>`;
    allSources.forEach((src, i) => {
      const active = state.selectedSources.includes(src);
      const c = sourceColor(src, i);
      html += `<button type="button" class="source-chip ${active ? "active" : ""}" data-src="${escHtml(src)}"><span class="dot" style="--chip-color:${c}"></span>${escHtml(src)}</button>`;
    });
    box.innerHTML = html;
  }

  function renderKPIs(kpi) {
    const presetLabels = {
      today: "今天",
      yesterday: "昨天",
      last_3d: "近3天",
      this_week: "本周",
      last_week: "上周",
      last_7d: "近7天",
      this_month: "本月",
      last_month: "上月",
      last_30d: "近30天",
      this_year: "今年",
      all: "全量",
      custom: "自定义",
    };
    document.getElementById("kpiRangeTag").textContent = presetLabels[state.preset] || "区间";
    document.getElementById("kpiTotalTokens").textContent = fmtTokens(kpi.total_tokens);
    document.getElementById("kpiTotalExact").textContent = `${fmtInt(kpi.total_tokens)} tokens`;

    const totalIn = kpi.input_tokens + kpi.cache_read_tokens;
    const inShare = totalIn > 0 ? ((kpi.input_tokens / totalIn) * 100).toFixed(1) : "0.0";
    document.getElementById("kpiInputShareChip").textContent = `占 ${inShare}%`;
    document.getElementById("kpiInputTokens").textContent = fmtTokens(kpi.input_tokens);
    document.getElementById("kpiInputShare").textContent = `${fmtInt(kpi.input_tokens)} tokens`;

    const hitRate = Number(kpi.cache_hit_rate || 0).toFixed(1);
    document.getElementById("kpiCacheRead").textContent = fmtTokens(kpi.cache_read_tokens);
    document.getElementById("kpiHitRateChip").textContent = `命中 ${hitRate}%`;
    document.getElementById("kpiCacheWrite").textContent = `缓存写入 ${fmtTokens(kpi.cache_write_tokens)}`;

    const outShare = kpi.total_tokens > 0 ? ((kpi.output_tokens / kpi.total_tokens) * 100).toFixed(2) : "0.00";
    document.getElementById("kpiOutShareChip").textContent = `占 ${outShare}%`;
    document.getElementById("kpiOutputTokens").textContent = fmtTokens(kpi.output_tokens);
    document.getElementById("kpiOutRatio").textContent = `${fmtInt(kpi.output_tokens)} · 含思考`;

    document.getElementById("kpiCalls").textContent = fmtInt(kpi.calls) + " 次";
    document.getElementById("kpiSessionChip").textContent = `${fmtInt(kpi.sessions)} 会话`;
    const avgCalls = kpi.sessions > 0 ? (kpi.calls / kpi.sessions).toFixed(1) : "0.0";
    document.getElementById("kpiSessions").textContent = `场均 ${avgCalls} 次 / 会话`;

    document.getElementById("kpiCurrencyChip").textContent = state.currency;
    document.getElementById("kpiCost").textContent = fmtMoney(kpi.cost_display, state.currency);
    document.getElementById("kpiCostSub").textContent =
      state.currency === "CNY"
        ? `≈ $${Number(kpi.cost_usd || 0).toFixed(2)} · 汇率 ${state.exchangeRate}`
        : `按当前自定义/参考单价`;
  }

  // ---- ECharts 图表渲染 ----
  function getOrInitChart(id) {
    if (!charts[id]) {
      charts[id] = echarts.init(document.getElementById(id));
    }
    return charts[id];
  }

  function renderCharts() {
    if (!window.echarts || !state.dashboard) return;
    const t = getChartThemeTokens();
    renderTrendChart(t);
    renderSourcePieChart(t);
    renderModelBarChart(t);
    renderMixChart(t);
    renderHeatmapChart(t);
  }

  function renderTrendChart(t) {
    const chart = getOrInitChart("trendChart");
    const tr = state.dashboard.trend || { buckets: [], series: [] };
    const isCost = state.trendMetric === "cost";
    const isLine = state.trendType === "line";

    const series = (tr.series || []).map((s, idx) => {
      const color = state.trendStack === "source" ? sourceColor(s.name, idx) : PALETTE[idx % PALETTE.length];
      return {
        name: s.name,
        type: isLine ? "line" : "bar",
        stack: isLine ? undefined : "total",
        smooth: isLine ? 0.35 : false,
        symbolSize: 6,
        barMaxWidth: 28,
        itemStyle: { color, borderRadius: isLine ? 0 : [3, 3, 0, 0] },
        areaStyle: isLine ? { opacity: 0.14 } : undefined,
        data: isCost ? s.costs : s.tokens,
      };
    });

    chart.setOption({
      animationDuration: 360,
      tooltip: {
        trigger: "axis",
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.text, fontSize: 12 },
        formatter: (items) => {
          if (!items || !items.length) return "";
          const nonZero = items.filter((it) => Number(it.value || 0) > 0);
          const list = nonZero.length ? nonZero : items;
          let sum = 0;
          const lines = list.map((it) => {
            const val = Number(it.value || 0);
            sum += val;
            const valStr = isCost ? fmtMoney(val, state.currency) : fmtInt(val);
            return `<div style="display:flex;justify-content:space-between;gap:16px;"><span>${it.marker}${escHtml(it.seriesName)}</span><strong style="font-family:var(--font-mono)">${valStr}</strong></div>`;
          });
          const totalStr = isCost ? fmtMoney(sum, state.currency) : fmtInt(sum);
          const sumRow = list.length > 1
            ? `<div style="display:flex;justify-content:space-between;gap:16px;margin-top:4px;padding-top:4px;border-top:1px solid ${t.splitLine};"><span>合计</span><strong style="font-family:var(--font-mono)">${totalStr}</strong></div>`
            : "";
          return `<div style="font-weight:600;margin-bottom:4px;">${escHtml(items[0].axisValue)}</div>` + lines.join("") + sumRow;
        },
      },
      legend: {
        top: 0,
        textStyle: { color: t.subText, fontSize: 12 },
        type: "scroll",
      },
      grid: { left: 58, right: 20, top: 38, bottom: 28 },
      xAxis: {
        type: "category",
        data: tr.buckets || [],
        axisLine: { lineStyle: { color: t.axisLine } },
        axisLabel: { color: t.subText, fontSize: 11 },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: t.splitLine } },
        axisLabel: {
          color: t.subText,
          fontSize: 11,
          formatter: (val) => (isCost ? fmtMoney(val, state.currency) : fmtAxisTokens(val)),
        },
      },
      series,
    }, true);
  }

  function renderSourcePieChart(t) {
    const chart = getOrInitChart("sourcePieChart");
    const rows = state.dashboard.by_source || [];
    const data = rows.map((r, i) => ({
      name: r.source,
      value: r.total_tokens,
      cost: r.cost_display,
      itemStyle: { color: sourceColor(r.source, i) },
    }));

    chart.setOption({
      animationDuration: 360,
      tooltip: {
        trigger: "item",
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.text, fontSize: 12 },
        formatter: (p) => {
          const d = p.data || {};
          return `<b>${escHtml(p.name)}</b><br/>Token: ${fmtInt(p.value)} (${p.percent}%)<br/>估算费用: ${fmtMoney(d.cost, state.currency)}`;
        },
      },
      legend: {
        bottom: 0,
        textStyle: { color: t.subText, fontSize: 12 },
        type: "scroll",
      },
      series: [
        {
          name: "软件占比",
          type: "pie",
          radius: ["48%", "74%"],
          center: ["50%", "44%"],
          itemStyle: { borderRadius: 6, borderColor: "transparent", borderWidth: 2 },
          label: { show: false },
          emphasis: { scale: true, scaleSize: 6 },
          data,
        },
      ],
    }, true);

    chart.off("click");
    chart.on("click", (params) => {
      if (!params.name) return;
      if (state.selectedSources.length === 1 && state.selectedSources[0] === params.name) {
        state.selectedSources = [];
      } else {
        state.selectedSources = [params.name];
      }
      loadDashboard();
    });
  }

  function renderModelBarChart(t) {
    const chart = getOrInitChart("modelBarChart");
    const isCost = state.modelMetric === "cost";
    const rows = [...(state.dashboard.by_model || [])]
      .sort((a, b) => (isCost ? b.cost_display - a.cost_display : b.total_tokens - a.total_tokens))
      .slice(0, 12)
      .reverse();

    chart.setOption({
      animationDuration: 360,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.text, fontSize: 12 },
        formatter: (items) => {
          const item = items && items[0];
          if (!item) return "";
          const row = rows[item.dataIndex];
          return `<b>${escHtml(row.model)}</b><br/>总 Token: ${fmtInt(row.total_tokens)}<br/>命中率: ${row.cache_hit_rate}%<br/>估算费用: ${fmtMoney(row.cost_display, state.currency)}`;
        },
      },
      grid: { left: 175, right: 64, top: 10, bottom: 22 },
      xAxis: {
        type: "value",
        splitLine: { lineStyle: { color: t.splitLine } },
        axisLabel: {
          color: t.subText,
          fontSize: 11,
          formatter: (val) => (isCost ? fmtMoney(val, state.currency) : fmtAxisTokens(val)),
        },
      },
      yAxis: {
        type: "category",
        data: rows.map((r) => r.model),
        axisLine: { lineStyle: { color: t.axisLine } },
        axisLabel: {
          color: t.text,
          fontSize: 11,
          width: 162,
          overflow: "truncate",
        },
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 18,
          data: rows.map((r, i) => ({
            value: isCost ? r.cost_display : r.total_tokens,
            itemStyle: {
              color: r.model === state.selectedModel ? "#F59E0B" : PALETTE[(rows.length - 1 - i) % PALETTE.length],
              borderRadius: [0, 6, 6, 0],
            },
          })),
          label: {
            show: true,
            position: "right",
            color: t.subText,
            fontSize: 11,
            formatter: (p) => (isCost ? fmtMoney(p.value, state.currency) : fmtTokens(p.value)),
          },
        },
      ],
    }, true);

    chart.off("click");
    chart.on("click", (params) => {
      if (!params.name) return;
      state.selectedModel = state.selectedModel === params.name ? "" : params.name;
      loadDashboard();
    });
  }

  function renderMixChart(t) {
    const chart = getOrInitChart("mixChart");
    const rows = state.dashboard.by_source || [];
    const names = rows.map((r) => r.source);

    chart.setOption({
      animationDuration: 360,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.text, fontSize: 12 },
      },
      legend: {
        top: 0,
        textStyle: { color: t.subText, fontSize: 11.5 },
      },
      grid: { left: 54, right: 48, top: 36, bottom: 26 },
      xAxis: {
        type: "category",
        data: names,
        axisLine: { lineStyle: { color: t.axisLine } },
        axisLabel: { color: t.text, fontSize: 11.5 },
      },
      yAxis: [
        {
          type: "value",
          splitLine: { lineStyle: { color: t.splitLine } },
          axisLabel: { color: t.subText, fontSize: 11, formatter: fmtAxisTokens },
        },
        {
          type: "value",
          min: 0,
          max: 100,
          splitLine: { show: false },
          axisLabel: { color: t.subText, fontSize: 11, formatter: "{value}%" },
        },
      ],
      series: [
        {
          name: "缓存读取",
          type: "bar",
          stack: "tok",
          barMaxWidth: 32,
          itemStyle: { color: "#38BDF8" },
          data: rows.map((r) => r.cache_read_tokens),
        },
        {
          name: "新增输入",
          type: "bar",
          stack: "tok",
          barMaxWidth: 32,
          itemStyle: { color: "#6366F1" },
          data: rows.map((r) => r.input_tokens),
        },
        {
          name: "输出",
          type: "bar",
          stack: "tok",
          barMaxWidth: 32,
          itemStyle: { color: "#10B981", borderRadius: [4, 4, 0, 0] },
          data: rows.map((r) => r.output_tokens),
        },
        {
          name: "缓存命中率",
          type: "line",
          yAxisIndex: 1,
          smooth: 0.3,
          symbolSize: 7,
          itemStyle: { color: "#F59E0B" },
          data: rows.map((r) => r.cache_hit_rate),
        },
      ],
    }, true);
  }

  function renderHeatmapChart(t) {
    const chart = getOrInitChart("heatmapChart");
    const hm = state.dashboard.heatmap || { year: "2026", data: [] };
    document.getElementById("heatmapTitle").textContent = `${hm.year} 年每日消耗热力图`;
    const maxVal = Math.max(1, ...(hm.data || []).map((x) => x[1]));

    chart.setOption({
      animationDuration: 360,
      tooltip: {
        backgroundColor: t.tooltipBg,
        borderColor: t.tooltipBorder,
        textStyle: { color: t.text, fontSize: 12 },
        formatter: (p) => `${p.value[0]}<br/>总 Token: <b>${fmtInt(p.value[1])}</b>`,
      },
      visualMap: {
        min: 0,
        max: maxVal,
        show: true,
        orient: "horizontal",
        left: "center",
        bottom: 4,
        itemWidth: 12,
        itemHeight: 110,
        text: ["高", "低"],
        textStyle: { color: t.subText, fontSize: 11 },
        inRange: { color: t.heatScale },
      },
      calendar: {
        top: 30,
        left: 36,
        right: 16,
        bottom: 48,
        range: hm.year,
        cellSize: ["auto", 18],
        splitLine: { show: true, lineStyle: { color: t.heatBorder, width: 1.5 } },
        itemStyle: { color: t.heatEmpty, borderColor: t.heatBorder, borderWidth: 2 },
        dayLabel: { color: t.subText, fontSize: 10, nameMap: "ZH" },
        monthLabel: { color: t.subText, fontSize: 11, nameMap: "ZH" },
        yearLabel: { show: false },
      },
      series: [
        {
          type: "heatmap",
          coordinateSystem: "calendar",
          data: hm.data || [],
        },
      ],
    }, true);

    chart.off("click");
    chart.on("click", (params) => {
      if (params.value && params.value[0]) {
        const d = params.value[0];
        state.preset = "custom";
        state.startDate = d;
        state.endDate = d;
        syncDateInputs();
        loadDashboard();
      }
    });
  }

  // ---- 明细表格渲染 ----
  const TABLE_COLUMNS = {
    source_model: [
      { key: "source", label: "软件", type: "str" },
      { key: "model", label: "模型", type: "str" },
      { key: "calls", label: "调用次数", type: "num" },
      { key: "sessions", label: "会话数", type: "num" },
      { key: "input_tokens", label: "新增输入", type: "num" },
      { key: "cache_read_tokens", label: "缓存读取", type: "num" },
      { key: "output_tokens", label: "输出", type: "num" },
      { key: "total_tokens", label: "总 Token", type: "num" },
      { key: "cache_hit_rate", label: "缓存命中率", type: "pct" },
      { key: "cost_display", label: "估算费用", type: "cost" },
      { key: "pricing_status", label: "单价来源", type: "status" },
    ],
    source: [
      { key: "source", label: "软件", type: "str" },
      { key: "model_count", label: "模型数", type: "num" },
      { key: "calls", label: "调用次数", type: "num" },
      { key: "sessions", label: "会话数", type: "num" },
      { key: "input_tokens", label: "新增输入", type: "num" },
      { key: "cache_read_tokens", label: "缓存读取", type: "num" },
      { key: "output_tokens", label: "输出", type: "num" },
      { key: "total_tokens", label: "总 Token", type: "num" },
      { key: "share_pct", label: "占比", type: "pct" },
      { key: "cache_hit_rate", label: "缓存命中率", type: "pct" },
      { key: "cost_display", label: "估算费用", type: "cost" },
    ],
    date: [
      { key: "date", label: "日期", type: "str" },
      { key: "calls", label: "调用次数", type: "num" },
      { key: "sessions", label: "会话数", type: "num" },
      { key: "input_tokens", label: "新增输入", type: "num" },
      { key: "cache_read_tokens", label: "缓存读取", type: "num" },
      { key: "output_tokens", label: "输出", type: "num" },
      { key: "total_tokens", label: "总 Token", type: "num" },
      { key: "cache_hit_rate", label: "缓存命中率", type: "pct" },
      { key: "cost_display", label: "估算费用", type: "cost" },
    ],
    session: [
      { key: "source", label: "软件", type: "str" },
      { key: "title", label: "会话标题", type: "session_title" },
      { key: "last_ts", label: "日期", type: "session_date" },
      { key: "primary_model", label: "主模型", type: "primary_model" },
      { key: "calls", label: "调用次数", type: "num" },
      { key: "input_tokens", label: "新增输入", type: "num" },
      { key: "cache_read_tokens", label: "缓存读取", type: "num" },
      { key: "output_tokens", label: "输出", type: "num" },
      { key: "total_tokens", label: "总 Token", type: "num" },
      { key: "cost_display", label: "估算费用", type: "cost" },
      { key: "action", label: "问答明细", type: "session_action" },
    ],
  };

  function getTabRows() {
    const d = state.dashboard;
    if (!d) return [];
    if (state.activeTab === "source") return d.by_source || [];
    if (state.activeTab === "date") return d.by_date || [];
    if (state.activeTab === "session") return d.top_sessions || [];
    return d.by_source_model || [];
  }

  function renderTableCell(r, c, statusLabel) {
    const val = r[c.key];
    if (c.key === "source") {
      const col = sourceColor(val, 0);
      return `<td><span class="src-badge"><span class="dot" style="background:${col}"></span>${escHtml(val)}</span></td>`;
    }
    if (c.type === "session_title") {
      const subKey = `${r.source}::${r.session_id}`;
      const isExpanded = Boolean(state.expandedSubagents[subKey]);
      let subBadge = "";
      if (r.subagent_count > 0) {
        subBadge = `<button type="button" class="subagent-toggle-btn${isExpanded ? " expanded" : ""}" data-sub-toggle="${escHtml(subKey)}" title="点击展开或收起该会话下的子代理消耗">含 ${r.subagent_count} 子代理 ${isExpanded ? "▾" : "▸"}</button>`;
      } else if (r.is_subagent) {
        subBadge = `<span class="subagent-tag">子代理${r.agent_name ? ` · ${escHtml(r.agent_name)}` : ""}</span>`;
      }
      const grpBadge = r.group ? `<span class="group-badge" title="所属分组: ${escHtml(r.group)}">${escHtml(r.group)}</span>` : "";
      return `<td class="session-title-cell" title="${escHtml(val)}&#10;ID: ${escHtml(r.session_id)}${r.group ? `&#10;分组: ${escHtml(r.group)}` : ""}">
        <div class="session-title-main">${escHtml(val)}</div>
        <div class="session-title-sub"><span>${escHtml(String(r.session_id || "").slice(0, 8))}</span>${grpBadge}${subBadge}</div>
      </td>`;
    }
    if (c.type === "session_date") {
      return `<td title="最新活动: ${escHtml(r.last_time_str || r.date_range)}">${escHtml(r.date_range)}</td>`;
    }
    if (c.type === "primary_model") {
      const extra = r.model_count > 1 ? `<span class="model-extra-tag">+${r.model_count - 1}</span>` : "";
      return `<td>${escHtml(val)}${extra}</td>`;
    }
    if (c.type === "session_action") {
      const label = r.can_inspect ? "问答明细 ▸" : "模型汇总 ▸";
      return `<td><button type="button" class="detail-link-btn" data-inspect-source="${escHtml(r.source)}" data-inspect-sid="${escHtml(r.session_id)}">${label}</button></td>`;
    }
    if (c.type === "num") return `<td class="num">${fmtInt(val)}</td>`;
    if (c.type === "pct") return `<td class="num">${Number(val || 0).toFixed(2)}%</td>`;
    if (c.type === "cost") return `<td class="num">${fmtMoney(val, state.currency)}</td>`;
    if (c.type === "mono") return `<td class="mono-cell" title="${escHtml(val)}">${escHtml(val)}</td>`;
    if (c.type === "status") {
      const [lbl, cls] = statusLabel[val] || [val, "status-fallback"];
      return `<td><span class="status-tag ${cls}" data-unpriced-model="${val === "unpriced" ? escHtml(r.model) : ""}">${lbl}</span></td>`;
    }
    return `<td>${escHtml(val)}</td>`;
  }

  function syncSessionGroupControls(allSessions) {
    const isSession = state.activeTab === "session";
    const viewToggle = document.getElementById("sessionViewToggle");
    const groupSel = document.getElementById("sessionGroupFilter");
    const sortToggle = document.getElementById("sessionTableSortToggle");

    if (viewToggle) {
      viewToggle.classList.toggle("hidden", !isSession);
      viewToggle.querySelectorAll("[data-sview]").forEach((b) => {
        b.classList.toggle("active", b.dataset.sview === state.sessionViewMode);
      });
    }
    if (sortToggle) {
      sortToggle.classList.toggle("hidden", !isSession);
      sortToggle.querySelectorAll("[data-tsort]").forEach((b) => {
        b.classList.toggle("active", b.dataset.tsort === state.sortKey);
      });
    }
    if (!groupSel) return;
    groupSel.classList.toggle("hidden", !isSession);
    if (!isSession) return;

    const grpMap = new Map();
    let ungroupedCnt = 0;
    (allSessions || []).forEach((s) => {
      if (s.group) {
        const cur = grpMap.get(s.group) || { count: 0, cost: 0 };
        cur.count += 1;
        cur.cost += Number(s.cost_display || 0);
        grpMap.set(s.group, cur);
      } else {
        ungroupedCnt += 1;
      }
    });
    const sortedGroups = [...grpMap.entries()].sort((a, b) => b[1].cost - a[1].cost);
    let opts = `<option value="">全部分组 (${(allSessions || []).length})</option>`;
    sortedGroups.forEach(([gname, info]) => {
      opts += `<option value="${escHtml(gname)}">${escHtml(gname)} (${info.count})</option>`;
    });
    if (ungroupedCnt > 0) {
      opts += `<option value="__UNGROUPED__">未分组 (${ungroupedCnt})</option>`;
    }
    groupSel.innerHTML = opts;
    if (state.sessionGroupFilter && (grpMap.has(state.sessionGroupFilter) || (state.sessionGroupFilter === "__UNGROUPED__" && ungroupedCnt > 0))) {
      groupSel.value = state.sessionGroupFilter;
    } else {
      state.sessionGroupFilter = "";
      groupSel.value = "";
    }
  }

  function renderTable() {
    const cols = TABLE_COLUMNS[state.activeTab] || TABLE_COLUMNS.source_model;
    const thead = document.getElementById("detailTableHead");
    const tbody = document.getElementById("detailTableBody");

    const rawRows = getTabRows();
    syncSessionGroupControls(state.activeTab === "session" ? rawRows : []);

    thead.innerHTML =
      "<tr>" +
      cols
        .map((c) => {
          const isNum = c.type === "num" || c.type === "pct" || c.type === "cost";
          const arrow = state.sortKey === c.key ? (state.sortDesc ? " ↓" : " ↑") : "";
          return `<th class="${isNum ? "num" : ""}" data-sort="${c.key}">${escHtml(c.label)}${arrow}</th>`;
        })
        .join("") +
      "</tr>";

    const q = state.searchText.trim().toLowerCase();
    let rows = rawRows.filter((r) => {
      if (state.activeTab === "session" && state.sessionGroupFilter) {
        if (state.sessionGroupFilter === "__UNGROUPED__") {
          if (r.group) return false;
        } else if (r.group !== state.sessionGroupFilter) {
          return false;
        }
      }
      if (!q) return true;
      const hitSelf = Object.entries(r).some(([k, v]) => k !== "subagents" && String(v || "").toLowerCase().includes(q));
      if (hitSelf) return true;
      if (Array.isArray(r.subagents)) {
        return r.subagents.some((sub) =>
          [sub.session_id, sub.title, sub.agent_name, sub.primary_model].some((v) =>
            String(v || "").toLowerCase().includes(q)
          )
        );
      }
      return false;
    });

    const renderSubagentRows = (parentRow, colsList, isGroupedChild) => {
      if (!parentRow.subagents || parentRow.subagents.length === 0) return "";
      const subKey = `${parentRow.source}::${parentRow.session_id}`;
      if (!state.expandedSubagents[subKey]) return "";
      return parentRow.subagents
        .map((sub) => {
          const subRowObj = { ...sub, is_subagent: true, subagent_count: 0, group: "" };
          const tds = colsList
            .map((c) => {
              if (c.key === "source") {
                return `<td><span class="subagent-branch-mark">↳</span><span class="subagent-tag">${escHtml(sub.agent_name || "子代理")}</span></td>`;
              }
              return renderTableCell(subRowObj, c, statusLabel);
            })
            .join("");
          const cls = `clickable-row subagent-child-row${isGroupedChild ? " group-child-row" : ""}`;
          return `<tr class="${cls}" data-inspect-source="${escHtml(sub.source)}" data-inspect-sid="${escHtml(sub.session_id)}">${tds}</tr>`;
        })
        .join("");
    };

    const sortCol = cols.find((c) => c.key === state.sortKey) || cols.find((c) => c.key === "total_tokens") || cols[0];
    const compareItems = (a, b) => {
      const va = a[sortCol.key];
      const vb = b[sortCol.key];
      let cmp = 0;
      if (typeof va === "number" && typeof vb === "number") cmp = va - vb;
      else cmp = String(va || "").localeCompare(String(vb || ""), "zh-CN");
      return state.sortDesc ? -cmp : cmp;
    };
    if (sortCol) {
      rows = [...rows].sort(compareItems);
    }

    if (rows.length === 0) {
      tbody.innerHTML = `<tr><td colspan="${cols.length}" class="empty-cell">当前筛选条件下暂无记录</td></tr>`;
      return;
    }

    const statusLabel = {
      custom: ["自定义", "status-custom"],
      default: ["内置参考", "status-default"],
      fallback: ["家族推算", "status-fallback"],
      unpriced: ["未定价(点此设置)", "status-unpriced"],
    };

    if (state.activeTab === "session" && state.sessionViewMode === "grouped") {
      const groupsMap = new Map();
      rows.forEach((r) => {
        const gKey = r.group || "__UNGROUPED__";
        let grp = groupsMap.get(gKey);
        if (!grp) {
          grp = {
            groupKey: gKey,
            title: r.group || "未分组",
            sources: new Set(),
            items: [],
            calls: 0,
            input_tokens: 0,
            cache_read_tokens: 0,
            output_tokens: 0,
            total_tokens: 0,
            cost_display: 0,
            last_ts: 0,
            primary_model: r.primary_model || "",
          };
          groupsMap.set(gKey, grp);
        }
        grp.items.push(r);
        grp.sources.add(r.source);
        grp.calls += Number(r.calls || 0);
        grp.input_tokens += Number(r.input_tokens || 0);
        grp.cache_read_tokens += Number(r.cache_read_tokens || 0);
        grp.output_tokens += Number(r.output_tokens || 0);
        grp.total_tokens += Number(r.total_tokens || 0);
        grp.cost_display += Number(r.cost_display || 0);
        if (Number(r.last_ts || 0) > grp.last_ts) grp.last_ts = Number(r.last_ts || 0);
      });

      const grpList = [...groupsMap.values()];
      if (sortCol) {
        grpList.sort((a, b) => {
          if (a.groupKey === "__UNGROUPED__" && b.groupKey !== "__UNGROUPED__") return 1;
          if (b.groupKey === "__UNGROUPED__" && a.groupKey !== "__UNGROUPED__") return -1;
          return compareItems(a, b);
        });
      }

      tbody.innerHTML = grpList
        .map((g) => {
          const collapsed = Boolean(state.collapsedGroups[g.groupKey]);
          const chevron = collapsed ? "▸" : "▾";
          const srcTags = [...g.sources]
            .map((s) => `<span class="src-badge"><span class="dot" style="background:${sourceColor(s, 0)}"></span>${escHtml(s)}</span>`)
            .join(" ");
          const hdr = `<tr class="group-header-row" data-group-toggle="${escHtml(g.groupKey)}">
            <td><span class="group-header-title"><span class="group-chevron">${chevron}</span>${srcTags}</span></td>
            <td><span class="group-header-title"><strong>${escHtml(g.title)}</strong><span class="group-count-pill">${g.items.length} 会话</span></span></td>
            <td>--</td>
            <td style="color:var(--text-secondary)">分组汇总</td>
            <td class="num">${fmtInt(g.calls)}</td>
            <td class="num">${fmtInt(g.input_tokens)}</td>
            <td class="num">${fmtInt(g.cache_read_tokens)}</td>
            <td class="num">${fmtInt(g.output_tokens)}</td>
            <td class="num"><strong>${fmtInt(g.total_tokens)}</strong></td>
            <td class="num"><strong>${fmtMoney(g.cost_display, state.currency)}</strong></td>
            <td style="color:var(--text-muted);font-size:11.5px;">${collapsed ? "点击展开" : "点击收起"}</td>
          </tr>`;
          if (collapsed) return hdr;
          const childrenHtml = g.items
            .map((r) => {
              const tds = cols.map((c) => renderTableCell(r, c, statusLabel)).join("");
              const mainTr = `<tr class="clickable-row group-child-row" data-inspect-source="${escHtml(r.source)}" data-inspect-sid="${escHtml(r.session_id)}">${tds}</tr>`;
              return mainTr + renderSubagentRows(r, cols, true);
            })
            .join("");
          return hdr + childrenHtml;
        })
        .join("");
      return;
    }

    tbody.innerHTML = rows
      .map((r) => {
        const tds = cols.map((c) => renderTableCell(r, c, statusLabel)).join("");
        const rowAttr = state.activeTab === "session"
          ? ` class="clickable-row" data-inspect-source="${escHtml(r.source)}" data-inspect-sid="${escHtml(r.session_id)}"`
          : "";
        return `<tr${rowAttr}>${tds}</tr>` + (state.activeTab === "session" ? renderSubagentRows(r, cols, false) : "");
      })
      .join("");
  }

  // ---- 会话问答明细弹窗 ----
  async function openSessionDetail(source, sessionId) {
    const modal = document.getElementById("sessionDetailModal");
    modal.classList.remove("hidden");
    state.sessionDetail = null;
    state.sessionModelFilter = "";
    state.sessionSearch = "";
    state.sessionSort = "cost_desc";
    document.getElementById("sessionTurnSearch").value = "";
    document.querySelectorAll("#sessionSortToggle .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.ssort === "cost_desc");
    });

    const badge = document.getElementById("sessionModalSourceBadge");
    badge.innerHTML = `<span class="dot" style="background:${sourceColor(source, 0)}"></span>${escHtml(source)}`;
    document.getElementById("sessionModalTitle").textContent = "正在解析会话问答明细...";
    document.getElementById("sessionModalIdText").textContent = `会话 ID: ${sessionId}`;
    document.getElementById("sessionSummaryStrip").innerHTML = "";
    document.getElementById("sessionModelsStrip").innerHTML = "";
    document.getElementById("sessionSubagentsPanel").classList.add("hidden");
    document.getElementById("sessionSubagentsPanel").innerHTML = "";
    document.getElementById("sessionBackParentBtn").classList.add("hidden");
    document.getElementById("sessionDetailNote").classList.add("hidden");
    document.getElementById("sessionTurnsList").innerHTML = `<div class="empty-cell">正在读取本地日志并按问题拆分...</div>`;

    try {
      const data = await apiCall("session_detail", {
        source,
        session_id: sessionId,
        start_date: state.startDate,
        end_date: state.endDate,
      });
      state.sessionDetail = data;
      renderSessionDetailModal();
    } catch (e) {
      document.getElementById("sessionTurnsList").innerHTML = `<div class="empty-cell">读取失败: ${escHtml(e.message)}</div>`;
    }
  }

  function renderSessionDetailModal() {
    const d = state.sessionDetail;
    if (!d) return;
    const sum = d.summary || {};
    const cur = sum.currency || state.currency;

    document.getElementById("sessionModalTitle").textContent = d.title || `会话 ${d.session_id.slice(0, 8)}`;
    document.getElementById("sessionModalIdText").textContent =
      `会话 ID: ${d.session_id}${d.group ? ` · 分组: ${d.group}` : ""}${d.is_subagent ? ` · 子代理会话${d.agent_name ? ` (${d.agent_name})` : ""}` : ""}`;

    const backBtn = document.getElementById("sessionBackParentBtn");
    if (d.parent_session_id) {
      backBtn.classList.remove("hidden");
      backBtn.dataset.parentSource = d.source;
      backBtn.dataset.parentSid = d.parent_session_id;
      backBtn.title = d.parent_title ? `返回主会话: ${d.parent_title}` : "返回主会话";
    } else {
      backBtn.classList.add("hidden");
    }

    const subTokSubline =
      sum.subagent_count > 0
        ? `<div class="session-stat-sub">含 ${sum.subagent_count} 子代理 · ${fmtTokens(sum.subagent_tokens)}</div>`
        : "";
    const subCostSubline =
      sum.subagent_count > 0
        ? `<div class="session-stat-sub">含子代理 ${fmtMoney(sum.subagent_cost_display, cur)}</div>`
        : "";

    document.getElementById("sessionSummaryStrip").innerHTML = `
      <div class="session-stat-box">
        <div class="session-stat-label">提问次数 / 调用次数</div>
        <div class="session-stat-val">${d.supported_turns ? `${fmtInt(sum.questions)} 问` : "仅模型汇总"} · ${fmtInt(sum.calls)} 次</div>
      </div>
      <div class="session-stat-box">
        <div class="session-stat-label">总 Token 消耗</div>
        <div class="session-stat-val">${fmtTokens(sum.total_tokens)}</div>
        ${subTokSubline}
      </div>
      <div class="session-stat-box">
        <div class="session-stat-label">新增输入 / 缓存命中率</div>
        <div class="session-stat-val">${fmtTokens(sum.input_tokens)} · ${Number(sum.cache_hit_rate || 0).toFixed(1)}%</div>
      </div>
      <div class="session-stat-box">
        <div class="session-stat-label">估算费用 (${escHtml(cur)})</div>
        <div class="session-stat-val">${fmtMoney(sum.cost_display, cur)}</div>
        ${subCostSubline}
      </div>
    `;

    const subPanel = document.getElementById("sessionSubagentsPanel");
    if (d.subagents && d.subagents.length > 0) {
      const subRowsHtml = d.subagents
        .map(
          (sub) => `<tr class="clickable-row" data-inspect-sub-source="${escHtml(sub.source)}" data-inspect-sub-sid="${escHtml(sub.session_id)}">
            <td><span class="subagent-tag">${escHtml(sub.agent_name || "子代理")}</span></td>
            <td>
              <div class="subagent-panel-title">${escHtml(sub.title)}</div>
              <div class="subagent-panel-id">${escHtml(String(sub.session_id || "").slice(0, 8))} · ${escHtml(sub.date_range)}</div>
            </td>
            <td>${escHtml(sub.primary_model)}${sub.model_count > 1 ? ` <span class="model-extra-tag">+${sub.model_count - 1}</span>` : ""}</td>
            <td class="num">${fmtInt(sub.calls)}</td>
            <td class="num"><strong>${fmtTokens(sub.total_tokens)}</strong></td>
            <td class="num">${fmtMoney(sub.cost_display, cur)}</td>
            <td><button type="button" class="detail-link-btn" data-inspect-sub-source="${escHtml(sub.source)}" data-inspect-sub-sid="${escHtml(sub.session_id)}">查看步骤 ▸</button></td>
          </tr>`
        )
        .join("");
      subPanel.innerHTML = `<details open>
        <summary class="session-subagents-summary">
          <span>关联子代理任务 (${d.subagents.length})</span>
          <span class="session-subagents-meta">共 ${fmtInt(sum.subagent_calls)} 次调用 · ${fmtTokens(sum.subagent_tokens)} · ${fmtMoney(sum.subagent_cost_display, cur)}（已计入上方总计）</span>
        </summary>
        <div class="session-subagents-table-wrap">
          <table class="turn-models-table">
            <thead>
              <tr><th>角色</th><th>子代理会话</th><th>主模型</th><th class="num">调用</th><th class="num">总 Token</th><th class="num">估算费用</th><th>操作</th></tr>
            </thead>
            <tbody>${subRowsHtml}</tbody>
          </table>
        </div>
      </details>`;
      subPanel.classList.remove("hidden");
    } else {
      subPanel.innerHTML = "";
      subPanel.classList.add("hidden");
    }

    document.getElementById("sessionModelsStrip").innerHTML = (d.by_model || [])
      .map(
        (m, idx) => `<span class="model-dist-pill">
          <span class="dot" style="width:7px;height:7px;border-radius:50%;background:${PALETTE[idx % PALETTE.length]}"></span>
          <strong>${escHtml(m.model)}</strong>
          <span>${fmtTokens(m.total_tokens)}</span>
          <span style="color:var(--text-muted)">(${m.calls}次 · ${fmtMoney(m.cost_display, cur)})</span>
        </span>`
      )
      .join("");

    const sel = document.getElementById("sessionModelFilter");
    sel.innerHTML = `<option value="">全部模型 (${(d.by_model || []).length})</option>` +
      (d.by_model || []).map((m) => `<option value="${escHtml(m.model)}">${escHtml(m.model)}</option>`).join("");
    sel.value = state.sessionModelFilter;

    const noteEl = document.getElementById("sessionDetailNote");
    if (d.note) {
      noteEl.textContent = d.note;
      noteEl.classList.remove("hidden");
    } else {
      noteEl.classList.add("hidden");
    }

    renderSessionTurns();
  }

  function renderSessionTurns() {
    const d = state.sessionDetail;
    if (!d) return;
    const box = document.getElementById("sessionTurnsList");
    const cur = (d.summary && d.summary.currency) || state.currency;

    if (!d.supported_turns) {
      const mRows = (d.by_model || [])
        .map(
          (m) => `<tr>
            <td>${escHtml(m.model)}</td>
            <td class="num">${fmtInt(m.calls)}</td>
            <td class="num">${fmtInt(m.input_tokens)}</td>
            <td class="num">${fmtInt(m.cache_read_tokens)}</td>
            <td class="num">${fmtInt(m.output_tokens)}</td>
            <td class="num">${fmtInt(m.total_tokens)}</td>
            <td class="num">${fmtMoney(m.cost_display, cur)}</td>
          </tr>`
        )
        .join("");
      box.innerHTML = mRows
        ? `<table class="turn-models-table"><thead><tr><th>模型</th><th class="num">调用</th><th class="num">新增输入</th><th class="num">缓存读取</th><th class="num">输出</th><th class="num">总 Token</th><th class="num">估算费用</th></tr></thead><tbody>${mRows}</tbody></table>`
        : `<div class="empty-cell">暂无模型记录</div>`;
      return;
    }

    const q = state.sessionSearch.trim().toLowerCase();
    const mf = state.sessionModelFilter;
    let turns = (d.turns || []).filter((t) => {
      if (mf && !(t.models || []).some((m) => m.model === mf)) return false;
      if (q) {
        const hitPrompt = (t.prompt || "").toLowerCase().includes(q);
        const hitModel = (t.models || []).some((m) => m.model.toLowerCase().includes(q));
        if (!hitPrompt && !hitModel) return false;
      }
      return true;
    });

    if (state.sessionSort === "cost_desc") {
      turns = [...turns].sort((a, b) => (b.cost_display - a.cost_display) || (b.total_tokens - a.total_tokens));
    } else if (state.sessionSort === "tokens_desc") {
      turns = [...turns].sort((a, b) => b.total_tokens - a.total_tokens);
    } else {
      turns = [...turns].sort((a, b) => a.index - b.index);
    }

    if (turns.length === 0) {
      box.innerHTML = `<div class="empty-cell">当前筛选下没有匹配的提问记录</div>`;
      return;
    }

    box.innerHTML = turns
      .map((t) => {
        const idxLabel = t.is_system ? "系统" : `Q${t.index}`;
        const modelTags = (t.models || [])
          .map(
            (m, i) => `<span class="model-dist-pill" style="padding:2px 8px;font-size:11px;">
              <span class="dot" style="width:6px;height:6px;border-radius:50%;background:${PALETTE[i % PALETTE.length]}"></span>
              ${escHtml(m.model)}
            </span>`
          )
          .join("");

        const isLong = (t.prompt || "").length > 240 || (t.prompt || "").split("\n").length > 4;
        const mRows = (t.models || [])
          .map(
            (m) => `<tr>
              <td>${escHtml(m.model)}</td>
              <td class="num">${fmtInt(m.calls)}</td>
              <td class="num">${fmtInt(m.input_tokens)}</td>
              <td class="num">${fmtInt(m.cache_read_tokens)}</td>
              <td class="num">${fmtInt(m.output_tokens)}</td>
              <td class="num"><strong>${fmtInt(m.total_tokens)}</strong></td>
              <td class="num">${fmtMoney(m.cost_display, cur)}</td>
            </tr>`
          )
          .join("");

        const stepRows = (t.steps || [])
          .map(
            (st, sidx) => `<tr>
              <td class="num">#${sidx + 1}</td>
              <td class="mono-cell">${escHtml(st.time_str)}</td>
              <td>${escHtml(st.model)}</td>
              <td class="num">${fmtInt(st.input_tokens)}</td>
              <td class="num">${fmtInt(st.cache_read_tokens)}</td>
              <td class="num">${fmtInt(st.output_tokens)}</td>
              <td class="num">${fmtInt(st.total_tokens)}</td>
              <td class="num">${fmtMoney(st.cost_display, cur)}</td>
            </tr>`
          )
          .join("");

        return `<article class="turn-card">
          <div class="turn-head">
            <div class="turn-head-left">
              <span class="turn-index-badge">${idxLabel}</span>
              <span class="turn-time">${escHtml(t.time_str)}</span>
              ${modelTags}
            </div>
            <div class="turn-head-right">
              <span>${fmtInt(t.calls)} 次调用</span>
              <strong>${fmtInt(t.total_tokens)} tokens</strong>
              <span style="color:var(--accent-amber)">${fmtMoney(t.cost_display, cur)}</span>
            </div>
          </div>
          <div class="turn-prompt ${isLong ? "clamped" : ""}">${escHtml(t.prompt)}</div>
          ${isLong ? `<button type="button" class="turn-expand-btn">展开完整提问</button>` : ""}
          ${
            mRows
              ? `<table class="turn-models-table">
                  <thead><tr><th>本问使用模型</th><th class="num">调用</th><th class="num">新增输入</th><th class="num">缓存读取</th><th class="num">输出</th><th class="num">总 Token</th><th class="num">估算费用</th></tr></thead>
                  <tbody>${mRows}</tbody>
                </table>`
              : ""
          }
          ${
            stepRows
              ? `<details class="turn-steps-details">
                  <summary>查看逐步调用明细 (${t.steps.length} 步)</summary>
                  <div class="turn-steps-list">
                    <table class="turn-models-table">
                      <thead><tr><th class="num">步</th><th>时间</th><th>模型</th><th class="num">新增输入</th><th class="num">缓存读取</th><th class="num">输出</th><th class="num">合计</th><th class="num">费用</th></tr></thead>
                      <tbody>${stepRows}</tbody>
                    </table>
                  </div>
                </details>`
              : ""
          }
        </article>`;
      })
      .join("");
  }

  // ---- 模型单价弹窗 ----
  async function openPricingModal(focusModel = "") {
    const modal = document.getElementById("pricingModal");
    modal.classList.remove("hidden");
    try {
      const data = await apiCall("get_pricing");
      state.pricingData = data;
      state.draftPricingEdits = {};
      document.getElementById("pricingCurrencySelect").value = data.currency || "CNY";
      document.getElementById("exchangeRateInput").value = data.exchange_rate || 7.25;
      document.getElementById("pricingSearchInput").value = focusModel || "";
      renderPricingTable();
    } catch (e) {
      showToast("加载单价配置失败: " + e.message);
    }
  }

  function renderPricingTable() {
    const data = state.pricingData;
    if (!data) return;
    const q = document.getElementById("pricingSearchInput").value.trim().toLowerCase();
    const tbody = document.getElementById("pricingTableBody");

    const list = (data.models || []).filter((m) => !q || m.model.toLowerCase().includes(q));
    const statusMap = {
      custom: ["自定义", "status-custom"],
      default: ["内置", "status-default"],
      fallback: ["推算", "status-fallback"],
      unpriced: ["未定价", "status-unpriced"],
    };

    tbody.innerHTML = list
      .map((m) => {
        const edited = state.draftPricingEdits[m.model];
        const inp = edited ? edited.input : m.input ?? "";
        const cr = edited ? edited.cache_read : m.cache_read ?? "";
        const cw = edited ? edited.cache_write : m.cache_write ?? "";
        const out = edited ? edited.output : m.output ?? "";
        const [lbl, cls] = statusMap[edited ? "custom" : m.status] || ["内置", "status-default"];
        return `<tr data-model="${escHtml(m.model)}">
          <td><strong>${escHtml(m.model)}</strong><div style="font-size:11px;color:var(--text-muted)">历史用量 ${fmtTokens(m.total_tokens)}</div></td>
          <td><span class="status-tag ${cls}">${lbl}</span></td>
          <td class="num"><input type="number" step="0.001" min="0" class="glass-input price-cell-input" data-field="input" value="${inp}" placeholder="-" /></td>
          <td class="num"><input type="number" step="0.001" min="0" class="glass-input price-cell-input" data-field="cache_read" value="${cr}" placeholder="-" /></td>
          <td class="num"><input type="number" step="0.001" min="0" class="glass-input price-cell-input" data-field="cache_write" value="${cw}" placeholder="-" /></td>
          <td class="num"><input type="number" step="0.001" min="0" class="glass-input price-cell-input" data-field="output" value="${out}" placeholder="-" /></td>
        </tr>`;
      })
      .join("");
  }

  async function savePricingModal() {
    const currency = document.getElementById("pricingCurrencySelect").value;
    const rate = parseFloat(document.getElementById("exchangeRateInput").value) || 7.25;

    // 合并原有的 custom_pricing 与本次编辑项
    const customMap = {};
    (state.pricingData.models || []).forEach((m) => {
      if (m.status === "custom") {
        customMap[m.model] = {
          input: Number(m.input || 0),
          cache_read: Number(m.cache_read || 0),
          cache_write: Number(m.cache_write || 0),
          output: Number(m.output || 0),
        };
      }
    });
    Object.entries(state.draftPricingEdits).forEach(([mod, vals]) => {
      customMap[mod] = vals;
    });

    await apiCall("save_pricing", { currency, exchange_rate: rate, custom_pricing: customMap });
    document.getElementById("pricingModal").classList.add("hidden");
    await loadDashboard();
    showToast("模型单价已保存并重新计算");
  }

  // ---- 数据源配置弹窗 ----
  async function openSettingsModal() {
    const modal = document.getElementById("settingsModal");
    modal.classList.remove("hidden");
    try {
      const data = await apiCall("get_settings");
      state.settingsData = data;
      renderSettingsList();
    } catch (e) {
      showToast("加载数据源配置失败: " + e.message);
    }
  }

  function renderSettingsList() {
    const data = state.settingsData;
    if (!data) return;
    const enabled = new Set(data.enabled_sources || []);
    const customDirs = data.custom_dirs || {};
    const repSources = (data.sync_report && data.sync_report.sources) || {};
    const box = document.getElementById("sourcesConfigList");

    box.innerHTML = Object.entries(data.default_sources || {})
      .map(([src, info], idx) => {
        const stat = repSources[src] || { files: 0, events: 0 };
        const extra = (customDirs[src] || []).join("; ");
        return `<div class="source-cfg-item" data-source="${escHtml(src)}">
          <div class="source-cfg-top">
            <label class="source-cfg-title">
              <input type="checkbox" class="src-enable-cb" ${enabled.has(src) ? "checked" : ""} />
              <span class="dot" style="width:8px;height:8px;border-radius:50%;background:${sourceColor(src, idx)}"></span>
              <span>${escHtml(info.label)}</span>
            </label>
            <span class="source-cfg-meta">文件 ${stat.files || 0} · 记录 ${fmtInt(stat.events || 0)}</span>
          </div>
          <div class="source-cfg-dirs">默认目录: ${escHtml((info.dirs || []).join(" | "))}</div>
          <input type="text" class="glass-input src-extra-dirs" value="${escHtml(extra)}" placeholder="追加自定义扫描目录或 sqlite 文件（多个用英文分号 ; 分隔）" />
        </div>`;
      })
      .join("");
  }

  async function saveSettingsModal() {
    const items = document.querySelectorAll("#sourcesConfigList .source-cfg-item");
    const enabled_sources = [];
    const custom_dirs = {};
    items.forEach((item) => {
      const src = item.dataset.source;
      const checked = item.querySelector(".src-enable-cb").checked;
      const extra = item.querySelector(".src-extra-dirs").value;
      if (checked) enabled_sources.push(src);
      const dirs = extra
        .split(";")
        .map((s) => s.trim())
        .filter(Boolean);
      if (dirs.length > 0) custom_dirs[src] = dirs;
    });
    await apiCall("save_settings", { enabled_sources, custom_dirs });
    document.getElementById("settingsModal").classList.add("hidden");
    await loadDashboard();
    showToast("数据源配置已更新");
  }

  // ---- CSV 导出 ----
  async function handleExportCsv() {
    const params = {
      start_date: state.startDate,
      end_date: state.endDate,
      granularity: state.granularity,
      sources: state.selectedSources,
      models: state.selectedModel ? [state.selectedModel] : [],
    };
    const res = await apiCall("export", { params, table_type: state.activeTab });
    if (res.canceled) return;
    if (res.saved) {
      showToast("已导出至: " + res.path);
      return;
    }
    if (res.csv) {
      const blob = new Blob([res.csv], { type: "text/csv;charset=utf-8;" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = res.filename || "token-usage.csv";
      a.click();
      URL.revokeObjectURL(url);
      showToast("CSV 已下载");
    }
  }

  // ---- 事件绑定与启动 ----
  function syncDateInputs() {
    document.getElementById("startDateInput").value = state.startDate;
    document.getElementById("endDateInput").value = state.endDate;
    document.querySelectorAll("#presetPills .seg-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === state.preset);
    });
  }

  function bindEvents() {
    // 液态高光跟随
    document.addEventListener("pointermove", (e) => {
      const card = e.target.closest(".glass-card");
      if (!card) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--mx", `${e.clientX - rect.left}px`);
      card.style.setProperty("--my", `${e.clientY - rect.top}px`);
    });

    // 主题切换
    document.getElementById("themeToggleBtn").addEventListener("click", () => {
      applyTheme(state.theme === "light" ? "dark" : "light", true);
    });

    // 币种切换
    document.getElementById("currencyToggle").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-currency]");
      if (!btn || btn.dataset.currency === state.currency) return;
      state.currency = btn.dataset.currency;
      await apiCall("save_pricing", { currency: state.currency });
      await loadDashboard();
    });

    // 预设时间范围
    document.getElementById("presetPills").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-preset]");
      if (!btn) return;
      state.preset = btn.dataset.preset;
      const [s, en] = computePresetRange(state.preset);
      state.startDate = s;
      state.endDate = en;
      if (state.preset === "all" || state.preset === "this_year") state.granularity = "month";
      else state.granularity = "day";
      document.querySelectorAll("#granularityPills .seg-btn").forEach((g) => {
        g.classList.toggle("active", g.dataset.gran === state.granularity);
      });
      syncDateInputs();
      loadDashboard(`正在统计「${btn.textContent.trim()}」...`);
    });

    // 自定义日期输入框
    const onDateChange = () => {
      state.preset = "custom";
      state.startDate = document.getElementById("startDateInput").value;
      state.endDate = document.getElementById("endDateInput").value;
      syncDateInputs();
      loadDashboard("正在统计自定义日期区间...");
    };
    document.getElementById("startDateInput").addEventListener("change", onDateChange);
    document.getElementById("endDateInput").addEventListener("change", onDateChange);

    // 粒度
    document.getElementById("granularityPills").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-gran]");
      if (!btn) return;
      state.granularity = btn.dataset.gran;
      document.querySelectorAll("#granularityPills .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      loadDashboard(`正在按「${btn.textContent.trim()}」聚合...`);
    });

    // 软件筛选胶囊
    document.getElementById("sourceChips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-src]");
      if (!btn) return;
      const src = btn.dataset.src;
      if (src === "__ALL__") {
        state.selectedSources = [];
      } else {
        const idx = state.selectedSources.indexOf(src);
        if (idx >= 0) state.selectedSources.splice(idx, 1);
        else state.selectedSources.push(src);
      }
      loadDashboard("正在筛选软件数据...");
    });

    document.getElementById("clearModelFilterBtn").addEventListener("click", () => {
      state.selectedModel = "";
      loadDashboard();
    });

    // 图表局部切换
    document.getElementById("trendMetricToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-metric]");
      if (!btn) return;
      state.trendMetric = btn.dataset.metric;
      document.querySelectorAll("#trendMetricToggle .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderTrendChart(getChartThemeTokens());
    });

    document.getElementById("trendStackToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-stack]");
      if (!btn) return;
      state.trendStack = btn.dataset.stack;
      document.querySelectorAll("#trendStackToggle .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      loadDashboard();
    });

    document.getElementById("trendTypeToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ctype]");
      if (!btn) return;
      state.trendType = btn.dataset.ctype;
      document.querySelectorAll("#trendTypeToggle .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderTrendChart(getChartThemeTokens());
    });

    document.getElementById("modelMetricToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-mmetric]");
      if (!btn) return;
      state.modelMetric = btn.dataset.mmetric;
      document.querySelectorAll("#modelMetricToggle .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderModelBarChart(getChartThemeTokens());
    });

    // 表格 Tab、搜索与排序
    document.getElementById("tableTabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-tab]");
      if (!btn) return;
      state.activeTab = btn.dataset.tab;
      state.sortKey = state.activeTab === "session" ? "cost_display" : "total_tokens";
      state.sortDesc = true;
      document.querySelectorAll("#tableTabs .tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderTable();
    });

    document.getElementById("sessionViewToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sview]");
      if (!btn) return;
      state.sessionViewMode = btn.dataset.sview;
      renderTable();
    });

    document.getElementById("sessionGroupFilter").addEventListener("change", (e) => {
      state.sessionGroupFilter = e.target.value;
      renderTable();
    });

    document.getElementById("sessionTableSortToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-tsort]");
      if (!btn) return;
      state.sortKey = btn.dataset.tsort;
      state.sortDesc = true;
      renderTable();
    });

    document.getElementById("tableSearchInput").addEventListener("input", (e) => {
      state.searchText = e.target.value;
      renderTable();
    });

    document.getElementById("detailTableHead").addEventListener("click", (e) => {
      const th = e.target.closest("[data-sort]");
      if (!th) return;
      const key = th.dataset.sort;
      if (state.sortKey === key) state.sortDesc = !state.sortDesc;
      else {
        state.sortKey = key;
        state.sortDesc = true;
      }
      renderTable();
    });

    document.getElementById("detailTableBody").addEventListener("click", (e) => {
      const subToggle = e.target.closest("[data-sub-toggle]");
      if (subToggle) {
        const key = subToggle.dataset.subToggle;
        state.expandedSubagents[key] = !state.expandedSubagents[key];
        renderTable();
        return;
      }
      const grpRow = e.target.closest("[data-group-toggle]");
      if (grpRow) {
        const gKey = grpRow.dataset.groupToggle;
        state.collapsedGroups[gKey] = !state.collapsedGroups[gKey];
        renderTable();
        return;
      }
      const tag = e.target.closest("[data-unpriced-model]");
      if (tag && tag.dataset.unpricedModel) {
        openPricingModal(tag.dataset.unpricedModel);
        return;
      }
      const inspectEl = e.target.closest("[data-inspect-sid]");
      if (inspectEl && inspectEl.dataset.inspectSid) {
        openSessionDetail(inspectEl.dataset.inspectSource, inspectEl.dataset.inspectSid);
      }
    });

    document.getElementById("sessionBackParentBtn").addEventListener("click", (e) => {
      const btn = e.currentTarget;
      if (btn.dataset.parentSid) {
        openSessionDetail(btn.dataset.parentSource, btn.dataset.parentSid);
      }
    });

    document.getElementById("sessionSubagentsPanel").addEventListener("click", (e) => {
      const target = e.target.closest("[data-inspect-sub-sid]");
      if (target && target.dataset.inspectSubSid) {
        openSessionDetail(target.dataset.inspectSubSource, target.dataset.inspectSubSid);
      }
    });

    // 会话问答明细弹窗事件
    document.getElementById("closeSessionModalBtn").addEventListener("click", () => {
      document.getElementById("sessionDetailModal").classList.add("hidden");
    });
    document.getElementById("sessionDetailModal").addEventListener("click", (e) => {
      if (e.target.id === "sessionDetailModal") {
        document.getElementById("sessionDetailModal").classList.add("hidden");
      }
    });
    document.getElementById("sessionModelFilter").addEventListener("change", (e) => {
      state.sessionModelFilter = e.target.value;
      renderSessionTurns();
    });
    document.getElementById("sessionTurnSearch").addEventListener("input", (e) => {
      state.sessionSearch = e.target.value;
      renderSessionTurns();
    });
    document.getElementById("sessionSortToggle").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ssort]");
      if (!btn) return;
      state.sessionSort = btn.dataset.ssort;
      document.querySelectorAll("#sessionSortToggle .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
      renderSessionTurns();
    });
    document.getElementById("sessionTurnsList").addEventListener("click", (e) => {
      const btn = e.target.closest(".turn-expand-btn");
      if (!btn) return;
      const promptEl = btn.previousElementSibling;
      if (promptEl && promptEl.classList.contains("turn-prompt")) {
        const clamped = promptEl.classList.toggle("clamped");
        btn.textContent = clamped ? "展开完整提问" : "收起";
      }
    });

    document.getElementById("exportCsvBtn").addEventListener("click", handleExportCsv);
    document.getElementById("refreshBtn").addEventListener("click", () => handleRefresh(false));

    // 单价弹窗事件
    document.getElementById("openPricingBtn").addEventListener("click", () => openPricingModal(""));
    document.getElementById("kpiCostCard").addEventListener("click", () => openPricingModal(""));
    document.getElementById("jumpPricingBtn").addEventListener("click", () => openPricingModal(""));
    document.getElementById("closePricingBtn").addEventListener("click", () => document.getElementById("pricingModal").classList.add("hidden"));
    document.getElementById("cancelPricingBtn").addEventListener("click", () => document.getElementById("pricingModal").classList.add("hidden"));
    document.getElementById("pricingSearchInput").addEventListener("input", renderPricingTable);
    document.getElementById("savePricingBtn").addEventListener("click", savePricingModal);

    document.getElementById("pricingTableBody").addEventListener("input", (e) => {
      const input = e.target.closest(".price-cell-input");
      if (!input) return;
      const tr = input.closest("tr");
      const mod = tr.dataset.model;
      if (!state.draftPricingEdits[mod]) {
        const cur = {};
        tr.querySelectorAll(".price-cell-input").forEach((el) => {
          cur[el.dataset.field] = parseFloat(el.value) || 0;
        });
        state.draftPricingEdits[mod] = cur;
      } else {
        state.draftPricingEdits[mod][input.dataset.field] = parseFloat(input.value) || 0;
      }
    });

    document.getElementById("addCustomModelBtn").addEventListener("click", () => {
      const name = document.getElementById("newModelNameInput").value.trim();
      if (!name) {
        showToast("请输入模型名称");
        return;
      }
      const entry = {
        input: parseFloat(document.getElementById("newModelIn").value) || 0,
        cache_read: parseFloat(document.getElementById("newModelCr").value) || 0,
        cache_write: parseFloat(document.getElementById("newModelCw").value) || 0,
        output: parseFloat(document.getElementById("newModelOut").value) || 0,
      };
      state.draftPricingEdits[name] = entry;
      const existing = (state.pricingData.models || []).find((m) => m.model === name);
      if (!existing) {
        state.pricingData.models.unshift({ model: name, total_tokens: 0, status: "custom", ...entry });
      }
      document.getElementById("newModelNameInput").value = "";
      renderPricingTable();
      showToast(`已加入待保存列表: ${name}`);
    });

    document.getElementById("resetPricingBtn").addEventListener("click", async () => {
      await apiCall("reset_pricing");
      await openPricingModal("");
      await loadDashboard();
      showToast("已恢复内置默认参考单价");
    });

    // 数据源弹窗事件
    document.getElementById("openSettingsBtn").addEventListener("click", openSettingsModal);
    document.getElementById("closeSettingsBtn").addEventListener("click", () => document.getElementById("settingsModal").classList.add("hidden"));
    document.getElementById("cancelSettingsBtn").addEventListener("click", () => document.getElementById("settingsModal").classList.add("hidden"));
    document.getElementById("saveSettingsBtn").addEventListener("click", saveSettingsModal);
    document.getElementById("forceRebuildBtn").addEventListener("click", async () => {
      document.getElementById("settingsModal").classList.add("hidden");
      await handleRefresh(true);
    });

    // 窗口自适应缩放
    window.addEventListener("resize", () => {
      Object.values(charts).forEach((c) => c && c.resize());
    });
  }

  let initialized = false;

  async function init() {
    if (initialized) return;
    initialized = true;
    const savedTheme = localStorage.getItem("token_prism_theme");
    if (savedTheme === "dark" || savedTheme === "light") {
      applyTheme(savedTheme, false);
    }

    const [s, en] = computePresetRange("this_month");
    state.startDate = s;
    state.endDate = en;
    syncDateInputs();
    bindEvents();

    try {
      const settings = await apiCall("get_settings");
      if (!savedTheme && settings.theme) {
        applyTheme(settings.theme, false);
      }
    } catch (_) {}

    await loadDashboard();
  }

  if (window.pywebview && window.pywebview.api) {
    init();
  } else {
    window.addEventListener("pywebviewready", init);
    // 浏览器直接访问 --web 模式时 DOMContentLoaded 后初始化
    window.addEventListener("DOMContentLoaded", () => {
      setTimeout(() => {
        if (!initialized) init();
      }, 80);
    });
  }
})();
