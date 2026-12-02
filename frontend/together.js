/* AgroTwin together: neighbour groups that plan together, and a seed exchange.
 * Talks to /api/groups/* and /api/seeds* (backend/community.py). Arabic and English, phone friendly. */
const TogetherUI = (() => {
  const T = { tab: "groups", group: null, coord: null, seeds: null };
  const q = (s) => document.querySelector(s);
  const AR = () => S.lang === "ar";
  const L = (en, ar) => (AR() ? ar : en);
  const CROPNAME = (c) => cname(c);
  const status = (k) => {
    const m = { swap_now: ["Swap it now", "بدّلها دلوقتي", "bad"], good_for_next: ["Good for next sowing", "تنفع للزراعة الجاية", "ok"],
      keeps: ["Keeps another year", "تعيش سنة كمان", "ok"], test_first: ["Test it first", "اختبرها الأول", "warn"] }[k] || ["", "", ""];
    return [L(m[0], m[1]), m[2]];
  };

  function build() {
    if (q("#together")) return;
    document.body.insertAdjacentHTML("beforeend", `
      <section id="together" class="together hidden" aria-label="Together">
        <header class="tg-h">
          <nav class="tg-tabs" role="tablist">
            <button data-tab="groups" role="tab"></button>
            <button data-tab="seeds" role="tab"></button>
          </nav>
          <span class="tg-store meta"></span>
          <button class="pm-x tg-x" aria-label="close">×</button>
        </header>
        <div class="tg-body"></div>
      </section>`);
    q("#together .tg-x").onclick = () => toggle(false);
    q("#together .tg-tabs").onclick = (e) => { const t = e.target.closest("button"); if (t) show(t.dataset.tab); };
    api("/api/community/status").then((s) => {
      q("#together .tg-store").textContent = s.shared ? "" : L("Posts are not shared with other visitors yet (storage not connected).", "المنشورات لسه مش بتتشارك مع باقي الزوار (التخزين مش متوصل).");
    }).catch(() => {});
  }
  function labels() {
    if (!q("#together")) return;
    const [g, s] = q("#together").querySelectorAll(".tg-tabs button");
    g.textContent = L("Neighbours: plan together", "الجيران: نخطط سوا");
    s.textContent = L("Seed exchange", "تبادل التقاوي");
    if (!q("#together").classList.contains("hidden")) show(T.tab);
  }
  function toggle(on, tab) {
    build();
    const el = q("#together");
    const open = on ?? el.classList.contains("hidden");
    el.classList.toggle("hidden", !open);
    if (open) { labels(); show(tab || T.tab); }
  }
  function show(tab) {
    T.tab = tab;
    q("#together").querySelectorAll(".tg-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === tab));
    if (tab === "groups") renderGroups(); else renderSeeds();
  }
  const here = () => (S.site ? { lat: S.site.plat ?? S.site.lat, lon: S.site.plon ?? S.site.lon } : null);
  const cropOpts = (season, sel) => Object.entries(S.crops || {}).filter(([, c]) => !season || c.season === season)
    .map(([k]) => `<option value="${k}" ${k === sel ? "selected" : ""}>${esc(CROPNAME(k))}</option>`).join("");
  const err = (box, e) => { box.innerHTML = `<div class="tg-err">${esc(e.message || e)}</div>`; };

  // ------------------------------------------------------------------ neighbours
  function renderGroups() {
    const body = q("#together .tg-body");
    const code = T.group && T.group.code;
    if (!code) {
      body.innerHTML = `
        <div class="tg-intro">
          <h2>${L("Plan with your neighbours", "خطّط مع جيرانك")}</h2>
          <p>${L("When everyone on a canal irrigates the same week, the water runs short. When everyone plants the same vegetable, its price collapses. Join your neighbours in one group and AgroTwin plans the farms together: it staggers sowing so the canal's busiest week is lower, and spreads crops so no single vegetable floods the market. Nobody is asked to give up more than a few points of their own best plan.",
            "لما كل اللي على الترعة يروّوا في نفس الأسبوع، المية بتقل. ولما الكل يزرع نفس الخضار، سعره بينهار. اعمل مجموعة مع جيرانك وأجروتوين يخطط للأراضي مع بعض: يوزّع مواعيد الزراعة عشان أصعب أسبوع على الترعة يخف، ويوزّع المحاصيل عشان محصول واحد ما يغرقش السوق. ومحدش بيتنازل عن أكتر من كام نقطة من أحسن خطة ليه.")}</p>
        </div>
        <div class="tg-two">
          <form class="tg-card" id="tg-new"><h3>${L("Start a group", "اعمل مجموعة جديدة")}</h3>
            <label>${L("Group name", "اسم المجموعة")}<input name="name" required maxlength="60" placeholder="${L("e.g. Bahr Shebin canal, Sidi Salem", "مثلًا: ترعة بحر شبين، سيدي سالم")}"></label>
            <label>${L("Canal (optional)", "الترعة (اختياري)")}<input name="canal" maxlength="60"></label>
            <button class="solid">${L("Create and get a code", "اعملها وخد الكود")}</button></form>
          <form class="tg-card" id="tg-join"><h3>${L("Join with a code", "ادخل بكود")}</h3>
            <label>${L("6-digit code from a neighbour", "الكود (٦ أرقام) من جارك")}<input name="code" inputmode="numeric" pattern="[0-9]{6}" required></label>
            <button class="solid">${L("Open the group", "افتح المجموعة")}</button></form>
        </div>
        <div class="tg-out"></div>
        <p class="meta">${L("Try the demo canal (five farms near Kafr El-Sheikh) in Advanced mode → Canal.", "جرّب الترعة التجريبية (٥ مزارع قرب كفر الشيخ) من الوضع المتقدم ← الترعة.")}</p>`;
      q("#tg-new").onsubmit = async (e) => {
        e.preventDefault(); const f = new FormData(e.target);
        try { T.group = await api("/api/groups", { method: "POST", body: JSON.stringify({ name: f.get("name"), canal: f.get("canal") || null }) }); remember(); renderGroups(); }
        catch (x) { err(q("#together .tg-out"), x); }
      };
      q("#tg-join").onsubmit = async (e) => { e.preventDefault(); openGroup(new FormData(e.target).get("code")); };
      return;
    }
    const g = T.group, link = `${location.origin}/?group=${g.code}`;
    const share = encodeURIComponent(L(`Join our AgroTwin group "${g.name}" to plan our fields together. Code: ${g.code} ${link}`,
      `انضم لمجموعتنا "${g.name}" على أجروتوين عشان نخطط أراضينا مع بعض. الكود: ${g.code} ${link}`));
    const p = here();
    body.innerHTML = `
      <div class="tg-grouphead">
        <div><div class="kicker">${L("Neighbour group", "مجموعة الجيران")}${g.canal ? " · " + esc(g.canal) : ""}</div><h2>${esc(g.name)}</h2>
          <div class="meta">${digits(g.members.length)} ${L("farms", "مزرعة")} · ${digits(fmt(g.total_feddan, 2))} ${L("feddans", "فدان")}</div></div>
        <div class="tg-code"><span>${L("Code", "الكود")}</span><b>${digits(g.code)}</b>
          <a class="btn" target="_blank" rel="noopener" href="https://wa.me/?text=${share}">${L("Share on WhatsApp", "ابعته على واتساب")}</a>
          <button class="txt small" id="tg-leave-view">${L("Close group", "اقفل المجموعة")}</button></div>
      </div>
      <div class="tg-two">
        <div class="tg-card"><h3>${L("Farms in the group", "المزارع في المجموعة")}</h3>
          <ul class="tg-members">${g.members.map((m) => `<li><b>${esc(m.name)}</b> · ${digits(fmt(m.area_feddan, 2))} ${L("fed.", "فدان")} · ${esc(CROPNAME(m.existing[0]))} / ${esc(CROPNAME(m.existing[1]))}
            <button class="ghost small" data-leave="${m.id}" title="${L("Remove (needs your PIN)", "شيل (محتاج الرقم السري)")}">✕</button></li>`).join("") || `<li class="meta">${L("No farms yet. Add yours.", "لسه مفيش مزارع. ضيف أرضك.")}</li>`}</ul></div>
        <form class="tg-card" id="tg-add"><h3>${L("Add my field", "ضيف أرضي")}</h3>
          ${p ? `<div class="meta">${L("Location: the field selected on the map", "المكان: الأرض المختارة على الخريطة")} (${digits(p.lat.toFixed(4))}, ${digits(p.lon.toFixed(4))})</div>`
              : `<div class="tg-err">${L("First tap your field on the map, then come back here.", "دوس على أرضك في الخريطة الأول، وبعدين ارجع هنا.")}</div>`}
          <label>${L("Name others will see", "الاسم اللي هيظهر للناس")}<input name="name" required maxlength="40"></label>
          <label>${L("Area (feddans)", "المساحة (فدان)")}<input name="area" type="number" min="0.05" max="500" step="0.05" required value="1"></label>
          <div class="tg-row"><label>${L("Winter crop now", "محصول الشتا")}<select name="w">${cropOpts("winter", $("#ex-w").value)}<option value="fallow">${esc(CROPNAME("fallow"))}</option></select></label>
            <label>${L("Summer crop now", "محصول الصيف")}<select name="s">${cropOpts("summer", $("#ex-s").value)}<option value="fallow">${esc(CROPNAME("fallow"))}</option></select></label></div>
          <label>${L("PIN (4–8 digits, to remove your farm later)", "رقم سري (٤–٨ أرقام، عشان تشيل أرضك بعدين)")}<input name="pin" inputmode="numeric" pattern="[0-9]{4,8}" required></label>
          <label class="tg-check hidden"><input type="checkbox" name="override"> ${L("This is my field even though the satellites disagree", "دي أرضي حتى لو الأقمار الصناعية مش موافقة")}</label>
          <button class="solid" ${p ? "" : "disabled"}>${L("Add my field", "ضيف أرضي")}</button><div class="tg-add-out"></div></form>
      </div>
      <div class="tg-card tg-plan"><div class="tg-row tg-planbar"><h3>${L("Plan together", "خطّط مع بعض")}</h3>
        <label class="inline">${L("Each farm may give up at most", "أقصى تنازل لكل مزرعة")} <select id="tg-tol">${[5, 10, 15, 20].map((v) => `<option value="${v}" ${v === 10 ? "selected" : ""}>${digits(v)} ${L("points", "نقطة")}</option>`).join("")}</select></label>
        <button class="solid" id="tg-coord" ${g.members.length < 2 ? "disabled" : ""}>${L("Plan our farms together", "خطّط لأراضينا مع بعض")}</button></div>
        ${g.members.length < 2 ? `<p class="meta">${L("Needs at least two farms.", "محتاج مزرعتين على الأقل.")}</p>` : ""}
        <div id="tg-coord-out"></div></div>`;
    q("#tg-leave-view").onclick = () => { T.group = null; T.coord = null; forget(); renderGroups(); };
    body.querySelectorAll("[data-leave]").forEach((b) => (b.onclick = async () => {
      const pin = prompt(L("Your PIN to remove this farm:", "الرقم السري عشان تشيل المزرعة دي:")); if (!pin) return;
      try { await api(`/api/groups/${g.code}/members/${b.dataset.leave}/leave`, { method: "POST", body: JSON.stringify({ pin }) }); openGroup(g.code); }
      catch (x) { toast(x.message); }
    }));
    q("#tg-add").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target), out = q("#tg-add .tg-add-out");
      out.innerHTML = `<div class="meta">${L("Checking your field from space…", "بنتأكد من أرضك من الفضاء…")}</div>`;
      try {
        await api(`/api/groups/${g.code}/members`, { method: "POST", body: JSON.stringify({ name: f.get("name"), lat: p.lat, lon: p.lon,
          area_feddan: +f.get("area"), existing: [f.get("w"), f.get("s")], pin: f.get("pin"), override_land: !!f.get("override") }) });
        toast(L("Your field was added", "أرضك اتضافت")); openGroup(g.code);
      } catch (x) {
        if (x.status === 409 && x.detail && x.detail.land) { out.innerHTML = landHTML(x.detail.land, { full: true }); q("#tg-add .tg-check").classList.remove("hidden"); }
        else err(out, x);
      }
    };
    q("#tg-coord").onclick = coordinate;
    if (T.coord) drawCoord(T.coord);
  }
  async function openGroup(code) {
    code = String(code || "").replace(/\D/g, "");
    try { T.group = await api(`/api/groups/${code}`); T.coord = null; remember(); renderGroups(); }
    catch (x) { const o = q("#together .tg-out"); if (o) err(o, x); else toast(x.message); }
  }
  function remember() { try { localStorage.setItem("agrotwin.group", T.group.code); } catch {} }
  function forget() { try { localStorage.removeItem("agrotwin.group"); } catch {} }

  async function coordinate() {
    const out = q("#tg-coord-out");
    out.innerHTML = `<div class="meta">${L("Replaying 32 years of NASA weather for every farm…", "بنعيد ٣٢ سنة طقس ناسا لكل مزرعة…")}</div>`;
    try { T.coord = await api(`/api/groups/${T.group.code}/coordinate`, { method: "POST", body: JSON.stringify({ tolerance: +q("#tg-tol").value }) }); drawCoord(T.coord); }
    catch (x) { err(out, x); }
  }
  function drawCoord(r) {
    const out = q("#tg-coord-out"); if (!out) return;
    const pk = r.peak_week_m3, cut = pk.current ? Math.round(100 * (1 - pk.coordinated / pk.current)) : 0;
    const worst = (c) => { let best = ["", 0, ""]; for (const [se, d] of Object.entries(c)) for (const [k, v] of Object.entries(d)) if (r.market.perishable.includes(k) && v > best[1]) best = [k, v, se]; return best; };
    const [wa, va] = worst(r.market.each_alone), [wc, vc] = worst(r.market.coordinated);
    const mkt = va ? L(`Alone, ${Math.round(va * 100)}% of the group's land would be ${CROPNAME(wa).toLowerCase()} in one season; planned together, the most crowded vegetable is ${vc ? Math.round(vc * 100) + "% " + CROPNAME(wc).toLowerCase() : "none"}.`,
      `لو كل واحد لوحده، ${digits(Math.round(va * 100))}٪ من أرض المجموعة هتبقى ${CROPNAME(wa)} في موسم واحد؛ مع بعض، أكتر خضار متزحم ${vc ? digits(Math.round(vc * 100)) + "٪ " + CROPNAME(wc) : "مفيش"}.`)
      : L("No vegetable crowds the market in this group.", "مفيش خضار هيزحم السوق في المجموعة دي.");
    out.innerHTML = `
      <div class="pm-figs tg-figs">
        <div><b>${digits(fmt(pk.current))} → ${digits(fmt(pk.coordinated))}</b><span>${L("m³ in the canal's busiest week (now → together)", "م³ في أصعب أسبوع على الترعة (دلوقتي ← مع بعض)")}</span></div>
        <div><b class="${cut > 0 ? "up" : ""}">${cut > 0 ? "−" : ""}${digits(Math.abs(cut))}%</b><span>${L("busiest week", "أصعب أسبوع")}</span></div>
        <div><b>${digits(fmt(Math.max(...r.farms.map((f) => f.coordinated.gives_up)), 1))}</b><span>${L("most points any farm gives up", "أكتر نقط اتنازلت عنها مزرعة")}</span></div>
      </div>
      <p class="tg-mkt">${esc(mkt)}${r.market.cap_met ? "" : ` <span class="tg-warn">${esc(r.market.hint[AR() ? "ar" : "en"])}</span>`}</p>
      <table class="tg-table"><thead><tr><th>${L("Farm", "المزرعة")}</th><th>${L("Best alone", "الأحسن لوحده")}</th><th>${L("Together", "مع بعض")}</th><th>${L("Sow summer crop", "زراعة الصيفي")}</th><th>${L("Gives up", "يتنازل")}</th></tr></thead>
      <tbody>${r.farms.map((f) => `<tr><td><b>${esc(f.name)}</b><br><small>${digits(fmt(f.area_feddan, 2))} ${L("fed.", "فدان")}</small></td>
        <td>${esc(f.own_best.label[AR() ? "ar" : "en"])}</td><td><b>${esc(f.coordinated.label[AR() ? "ar" : "en"])}</b></td>
        <td>${f.coordinated.summer_sowing ? `${esc(CROPNAME(f.coordinated.summer_sowing.crop))}: ${digits(f.coordinated.summer_sowing.date)}${f.coordinated.summer_sowing.shift_days ? ` <small>(${f.coordinated.summer_sowing.shift_days > 0 ? "+" : ""}${digits(f.coordinated.summer_sowing.shift_days)} ${L("days", "يوم")})</small>` : ""}` : "–"}</td>
        <td>${digits(fmt(f.coordinated.gives_up, 1))}</td></tr>`).join("")}</tbody></table>
      <div id="tg-chart" class="tg-chart"></div>
      <p class="meta">${esc(r.method)}. <span class="chip-num" data-src="${esc(r.source)}">${t("source")}</span></p>`;
    if (window.Plotly) {
      const x = r.weekly_m3.current.map((_, i) => i);
      Plotly.newPlot("tg-chart", [
        { x, y: r.weekly_m3.current, name: L("now", "دلوقتي"), line: { color: "#b5562a" } },
        { x, y: r.weekly_m3.each_alone, name: L("each alone", "كل واحد لوحده"), line: { color: "#c9972b", dash: "dot" } },
        { x, y: r.weekly_m3.coordinated, name: L("together", "مع بعض"), line: { color: "#26563c", width: 3 } }],
        { height: 240, margin: { l: 50, r: 10, t: 10, b: 36 }, legend: { orientation: "h", y: 1.12 }, xaxis: { title: L("weeks from 1 October", "أسابيع من ١ أكتوبر") },
          yaxis: { title: L("canal water, m³/week", "مية الترعة، م³/أسبوع") }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)" },
        { displayModeBar: false, responsive: true });
    }
  }

  // ------------------------------------------------------------------ seed exchange
  function renderSeeds() {
    const body = q("#together .tg-body"), p = here();
    const month = new Date().toISOString().slice(0, 7);
    body.innerHTML = `
      <div class="tg-intro"><h2>${L("Seed exchange", "تبادل التقاوي")}</h2>
        <p>${L("Have seed you will not sow before it goes bad? Swap it with a neighbour who needs it now, and take what you need for your own season. AgroTwin tells you how long each seed keeps and finds swaps near you.",
          "عندك تقاوي مش هتزرعها قبل ما تبوظ؟ بدّلها مع جار محتاجها دلوقتي، وخد اللي انت محتاجه لموسمك. أجروتوين بيقولك كل تقاوي تعيش قد إيه ويلاقيلك تبديل قريب منك.")}</p></div>
      ${p ? "" : `<div class="tg-err">${L("Tap your field on the map first: listings are shown by distance from it.", "دوس على أرضك في الخريطة الأول: الإعلانات بتظهر حسب المسافة منها.")}</div>`}
      <div class="tg-two">
        <form class="tg-card" id="sd-form"><h3>${L("Post seed", "انشر تقاوي")}</h3>
          <div class="seg tg-kind"><button type="button" data-k="offer" class="on">${L("I have seed", "عندي تقاوي")}</button><button type="button" data-k="want">${L("I need seed", "محتاج تقاوي")}</button></div>
          <div class="tg-row"><label>${L("Crop", "المحصول")}<select name="crop">${cropOpts(null)}</select></label>
            <label>${L("Quantity (kg)", "الكمية (كيلو)")}<input name="qty" type="number" min="0.1" step="0.1" required value="10"></label></div>
          <label>${L("Variety (optional)", "الصنف (اختياري)")}<input name="variety" maxlength="40" placeholder="${L("e.g. Giza 171", "مثلًا: جيزة ١٧١")}"></label>
          <div class="tg-offer">
            <div class="tg-row"><label>${L("Harvested in", "اتحصدت في")}<input name="harvested" type="month" max="${month}" value="${month}"></label>
              <label>${L("Stored", "متخزنة")}<select name="storage"><option value="cool_dry">${L("cool and dry", "مكان بارد وناشف")}</option><option value="normal" selected>${L("normal room", "أوضة عادية")}</option><option value="hot_humid">${L("hot or damp", "مكان حر أو رطب")}</option></select></label></div>
            <label>${L("Germination test % (optional)", "نسبة الإنبات ٪ (اختياري)")}<input name="germ" type="number" min="0" max="100"></label>
            <div class="sd-viab"></div>
            <label>${L("I'd take in exchange", "عايز بدالها")}<select name="wants" multiple size="3">${cropOpts(null)}</select></label>
            <label>${L("Terms", "الشروط")}<select name="terms"><option value="swap">${L("swap", "تبديل")}</option><option value="free">${L("free", "ببلاش")}</option><option value="sell">${L("sell", "بيع")}</option></select></label>
          </div>
          <div class="tg-row"><label>${L("Name others will see", "الاسم اللي هيظهر")}<input name="nick" maxlength="30" required></label>
            <label>${L("PIN to delete later", "رقم سري للمسح")}<input name="pin" inputmode="numeric" pattern="[0-9]{4,8}" required></label></div>
          <label>${L("WhatsApp number (optional, with country code)", "رقم الواتساب (اختياري، بكود الدولة)")}<input name="wa" inputmode="tel" placeholder="2010…"></label>
          <label class="tg-check"><input type="checkbox" name="consent"> ${L("Show my WhatsApp number on this post", "اعرض رقم الواتساب بتاعي في الإعلان")}</label>
          <button class="solid" ${p ? "" : "disabled"}>${L("Post", "انشر")}</button><div class="sd-out"></div>
          <p class="meta">${L("Your location is shown only to about 1 km.", "مكانك بيظهر بشكل تقريبي (حوالي ١ كيلو).")}</p></form>
        <div class="tg-card"><div class="tg-row"><h3>${L("Near you", "قريب منك")}</h3>
          <label class="inline">${L("within", "في حدود")} <select id="sd-r">${[10, 30, 60, 150].map((v) => `<option value="${v}" ${v === 60 ? "selected" : ""}>${digits(v)} ${L("km", "كم")}</option>`).join("")}</select></label>
          <label class="inline"><select id="sd-c"><option value="">${L("all crops", "كل المحاصيل")}</option>${cropOpts(null)}</select></label></div>
          <div class="sd-matches"></div><ul class="sd-list"></ul></div>
      </div>`;
    let kind = "offer";
    body.querySelectorAll(".tg-kind button").forEach((b) => (b.onclick = () => {
      kind = b.dataset.k; body.querySelectorAll(".tg-kind button").forEach((x) => x.classList.toggle("on", x === b));
      body.querySelector(".tg-offer").classList.toggle("hidden", kind !== "offer");
    }));
    const form = q("#sd-form");
    const preview = async () => {
      const f = new FormData(form); if (kind !== "offer" || !f.get("harvested")) return;
      try {
        const v = await api(`/api/seeds/viability?crop=${f.get("crop")}&harvested=${f.get("harvested")}&storage=${f.get("storage")}${f.get("germ") ? "&germination_pct=" + f.get("germ") : ""}`);
        const [txt, cls] = status(v.status);
        form.querySelector(".sd-viab").innerHTML = `<div class="sd-badge ${cls}">${esc(txt)}</div><div class="meta">${L("Keeps until about", "تعيش لحد حوالي")} ${digits(v.good_until)} · ${L("next sowing", "الزراعة الجاية")} ${digits(v.next_sowing)} <span class="chip-num" data-src="${esc(v.source + "; " + v.storage_source)}">${t("source")}</span></div>`;
      } catch { form.querySelector(".sd-viab").innerHTML = ""; }
    };
    ["crop", "harvested", "storage", "germ"].forEach((n) => (form.elements[n].onchange = preview));
    preview();
    form.onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(form), out = form.querySelector(".sd-out");
      const wants = [...form.elements.wants.selectedOptions].map((o) => o.value);
      try {
        await api("/api/seeds", { method: "POST", body: JSON.stringify({ kind, crop: f.get("crop"), qty_kg: +f.get("qty"), variety: f.get("variety"),
          harvested: kind === "offer" ? f.get("harvested") : null, storage: f.get("storage"), germination_pct: f.get("germ") || null, wants,
          terms: f.get("terms"), nickname: f.get("nick"), pin: f.get("pin"), whatsapp: f.get("wa"), consent_contact: !!f.get("consent"), lat: p.lat, lon: p.lon }) });
        out.innerHTML = ""; toast(L("Posted", "اتنشر")); loadSeeds();
      } catch (x) { err(out, x); }
    };
    q("#sd-r").onchange = loadSeeds; q("#sd-c").onchange = loadSeeds;
    loadSeeds();
  }
  async function loadSeeds() {
    const p = here(), list = q("#together .sd-list"); if (!list) return;
    if (!p) { list.innerHTML = ""; return; }
    try { T.seeds = await api(`/api/seeds?lat=${p.lat}&lon=${p.lon}&radius_km=${q("#sd-r").value}${q("#sd-c").value ? "&crop=" + q("#sd-c").value : ""}`); }
    catch (x) { err(list, x); return; }
    const byId = Object.fromEntries(T.seeds.listings.map((x) => [x.id, x]));
    q("#together .sd-matches").innerHTML = T.seeds.matches.length ? `<div class="sd-match-h">${L("Matches", "تبديلات مناسبة")}</div>` + T.seeds.matches.slice(0, 6).map((m) =>
      m.type === "two_way_swap" ? `<div class="sd-match">⇄ ${esc(byId[m.a]?.nickname || "")} (${esc(CROPNAME(m.crops[0]))}) ↔ ${esc(byId[m.b]?.nickname || "")} (${esc(CROPNAME(m.crops[1]))}) · ${digits(m.km)} ${L("km apart", "كم بينهم")}</div>`
        : `<div class="sd-match">→ ${esc(byId[m.offer]?.nickname || "")} ${L("has", "عنده")} ${esc(CROPNAME(m.crop))}; ${esc(byId[m.want]?.nickname || "")} ${L("needs it", "محتاجه")} · ${digits(m.km)} ${L("km", "كم")}</div>`).join("") : "";
    list.innerHTML = T.seeds.listings.map((x) => {
      const v = x.viability, [txt, cls] = v ? status(v.status) : [L("Wanted", "مطلوب"), "want"];
      return `<li class="sd-item"><div class="sd-top"><span class="sd-badge ${cls}">${esc(txt)}</span><b>${esc(x.crop_name[AR() ? "ar" : "en"])}</b>${x.variety ? " · " + esc(x.variety) : ""}
        <span class="meta">${digits(fmt(x.qty_kg, 1))} ${L("kg", "كيلو")} · ${digits(x.distance_km)} ${L("km", "كم")}${x.governorate ? " · " + esc(AR() ? x.governorate_ar : x.governorate) : ""}</span></div>
        <div class="meta">${esc(x.nickname)} · ${x.kind === "offer" ? `${L("harvested", "اتحصدت")} ${digits(x.harvested)} · ${L("good until about", "تعيش لحد")} ${digits(v.good_until)} · ${L("next sowing", "الزراعة الجاية")} ${digits(v.next_sowing)}`
          : `${L("needed by", "مطلوبة قبل")} ${digits(x.needed_by)}`}${x.wants && x.wants.length ? ` · ${L("wants", "عايز")} ${x.wants.map((c) => esc(CROPNAME(c))).join("، ")}` : ""} · ${esc({ swap: L("swap", "تبديل"), free: L("free", "ببلاش"), sell: L("sell", "بيع") }[x.terms] || "")}</div>
        ${x.note ? `<div class="meta">${esc(x.note)}</div>` : ""}
        <div class="sd-act">${x.whatsapp_link ? `<a class="btn" target="_blank" rel="noopener" href="${esc(x.whatsapp_link)}">${L("WhatsApp", "واتساب")}</a>` : ""}<button class="ghost small" data-del="${x.id}">${L("Delete (PIN)", "امسح (بالرقم السري)")}</button></div></li>`;
    }).join("") || `<li class="meta">${L("No seed posted near you yet. Be the first.", "لسه محدش نشر تقاوي قريب منك. كن أول واحد.")}</li>`;
    list.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
      const pin = prompt(L("PIN of this post:", "الرقم السري للإعلان:")); if (!pin) return;
      try { await api(`/api/seeds/${b.dataset.del}/delete`, { method: "POST", body: JSON.stringify({ pin }) }); loadSeeds(); } catch (x) { toast(x.message); }
    }));
  }

  function init() {
    build();
    const u = new URLSearchParams(location.search);
    const code = u.get("group") || (() => { try { return localStorage.getItem("agrotwin.group"); } catch { return null; } })();
    if (u.get("group")) { toggle(true, "groups"); openGroup(code); }
    else if (code) openGroup(code);
  }
  return { toggle, labels, init, openGroup };
})();
