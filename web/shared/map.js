/* 지도 어댑터 — 화면은 아래 함수만 씁니다. 베이스맵은 카카오맵이 기본입니다.
 *   await JMap.ready(kakaoKey)    카카오 JavaScript 키가 있으면 카카오맵 SDK 를 불러옵니다.
 *                                 키가 없거나 SDK 로드에 실패하면 임시 지도(Leaflet + 공개 타일)로 대신 그립니다.
 *   const m = JMap.create(el)
 *   m.clear()
 *   m.line(path, {color, weight, dashed})
 *   m.dot(coord, kind)            kind: '' | 'blue' | 'gray' | 'temp' | 'me'
 *   m.label(coord, text, kind)    kind: '' | 'temp' | 'green' | 'dark'
 *   m.fit(paths, padding)
 *   m.circle(coord, meters)       위치 오차 원
 *   m.onClick(fn)                 지도를 누르면 fn([lat, lng])
 *   JMap.search(q, near)          장소 검색(카카오 장소 검색). 임시 지도면 [] → 화면이 자체 목록으로 대신 찾음
 */
(function () {
  const TILE = "https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png";
  const ATTR = '&copy; OpenStreetMap &copy; CARTO';

  let engine = "leaflet";

  function ready(key) {
    if (!key) return Promise.resolve("leaflet");
    return new Promise((resolve) => {
      const s = document.createElement("script");
      s.src = "https://dapi.kakao.com/v2/maps/sdk.js?autoload=false&libraries=services&appkey=" + encodeURIComponent(key);
      s.onload = () => kakao.maps.load(() => { engine = "kakao"; resolve("kakao"); });
      s.onerror = () => { console.warn("카카오맵 SDK 로드 실패 → 임시 지도 사용 (키·등록 도메인 확인)"); resolve("leaflet"); };
      document.head.appendChild(s);
      setTimeout(() => resolve(engine), 6000);
    });
  }

  function createKakao(el, opts) {
    const LL = (p) => new kakao.maps.LatLng(p[0], p[1]);
    const home = opts.center || [37.5675, 127.018];   // 동대문(DDP) 일대
    const map = new kakao.maps.Map(el, { center: LL(home), level: 5 });
    // 카카오맵은 가려진(크기 0) 상태에서 만들거나 범위를 맞추면 엉뚱한 곳(동해 등)으로 갑니다.
    // 마지막으로 보여 주려던 화면을 기억해 두고, 화면에 보일 때·크기가 바뀔 때 다시 맞춥니다.
    let last = { center: home, level: 5 };
    const visible = () => el.offsetWidth > 0 && el.offsetHeight > 0;
    const apply = () => {
      if (!visible()) return;
      map.relayout();
      if (last.bounds) { const [v, h] = last.pad; map.setBounds(last.bounds, v, h, v, h); if (map.getLevel() < 3) map.setLevel(3); }
      else { map.setLevel(last.level); map.setCenter(LL(last.center)); }
    };
    let userMoved = false;
    kakao.maps.event.addListener(map, "dragstart", () => { userMoved = true; });
    kakao.maps.event.addListener(map, "zoom_start", () => { userMoved = true; });
    if (window.ResizeObserver) {
      let w0 = 0, h0 = 0;
      new ResizeObserver(() => {
        const w = el.offsetWidth, h = el.offsetHeight;
        if (!w || !h || (w === w0 && h === h0)) return;
        const wasHidden = !w0 || !h0; w0 = w; h0 = h;
        if (wasHidden || !userMoved) apply(); else map.relayout();
      }).observe(el);
    }
    if (opts.zoomControl !== false) map.addControl(new kakao.maps.ZoomControl(), kakao.maps.ControlPosition.TOPRIGHT);
    let items = []; const movers = {};
    const add = (o) => { items.push(o); return o; };
    const overlay = (coord, html, z) => add(new kakao.maps.CustomOverlay({ map, position: LL(coord), content: html, xAnchor: 0, yAnchor: 0, zIndex: z }));
    const api = {
      map, engine: "kakao",
      clear() { items.forEach((o) => o.setMap(null)); items = []; return api; },
      line(path, o = {}) {
        if (!path || path.length < 2) return api;
        const z = o.z || 0, P = path.map(LL), op = o.opacity || 1;
        if (o.halo) add(new kakao.maps.Polyline({ map, path: P, strokeWeight: (o.weight || 5) + 16, strokeColor: o.color || "#0F9F6E", strokeOpacity: .22, zIndex: z }));
        add(new kakao.maps.Polyline({ map, path: P, strokeWeight: (o.weight || 5) + 3, strokeColor: "#FFFFFF", strokeOpacity: .9 * op, zIndex: z }));
        const main = add(new kakao.maps.Polyline({ map, path: P, strokeWeight: o.weight || 5, strokeColor: o.color || "#0F9F6E", strokeOpacity: op, strokeStyle: o.dashed ? "shortdash" : "solid", zIndex: z }));
        if (o.onClick) {   // 가는 선은 누르기 어려워서 투명한 굵은 선을 위에 깔아 누르는 범위를 넓힘
          const hit = add(new kakao.maps.Polyline({ map, path: P, strokeWeight: 18, strokeColor: "#000000", strokeOpacity: 0.01, zIndex: z + 1 }));
          [main, hit].forEach((x) => kakao.maps.event.addListener(x, "click", o.onClick));
        }
        return api;
      },
      dot(coord, kind = "") { overlay(coord, `<div class="jm-dot ${kind}"></div>`, 4); return api; },
      label(coord, text, kind = "") { overlay(coord, `<div class="jm-pin ${kind}">${text}</div>`, 6); return api; },
      fit(paths, pad = 30) {
        const pts = paths.flat().filter(Boolean); if (!pts.length) return api;
        const b = new kakao.maps.LatLngBounds(); pts.forEach((p) => b.extend(LL(p)));
        last = { bounds: b, pad: Array.isArray(pad) ? pad : [pad, pad] }; userMoved = false;
        apply(); return api;
      },
      circle(coord, m) { add(new kakao.maps.Circle({ map, center: LL(coord), radius: m, strokeWeight: 1, strokeColor: "#2F5BEA", strokeOpacity: .5, fillColor: "#2F5BEA", fillOpacity: .08 })); return api; },
      onClick(fn) { kakao.maps.event.addListener(map, "click", (e) => fn([e.latLng.getLat(), e.latLng.getLng()])); return api; },
      center(c, level = 5) { last = { center: c, level }; userMoved = false; apply(); return api; },
      // 움직이는 표시(셔틀 위치 등): 같은 key 면 자리만 옮김. clear() 와 상관없이 유지, coord 가 null 이면 숨김
      mover(key, coord, html) {
        movers[key] = movers[key] || new kakao.maps.CustomOverlay({ content: html, xAnchor: .5, yAnchor: .5, zIndex: 9 });
        const o = movers[key];
        if (!coord) { o.setMap(null); return api; }
        o.setContent(html); o.setPosition(LL(coord)); o.setMap(map); return api;
      },
      invalidate() { setTimeout(() => { if (userMoved) map.relayout(); else apply(); }, 50); return api; },
    };
    return api;
  }

  function search(q, near) {
    if (engine !== "kakao" || !(window.kakao && kakao.maps.services) || !q.trim()) return Promise.resolve([]);
    return new Promise((resolve) => {
      const ps = new kakao.maps.services.Places();
      const opt = near ? { location: new kakao.maps.LatLng(near[0], near[1]), sort: kakao.maps.services.SortBy.ACCURACY } : {};
      ps.keywordSearch(q, (data, status) => {
        if (status !== kakao.maps.services.Status.OK) return resolve([]);
        resolve(data.slice(0, 6).map((d) => ({ name: d.place_name, addr: d.road_address_name || d.address_name, coord: [+d.y, +d.x] })));
      }, opt);
    });
  }

  function create(el, opts = {}) {
    if (engine === "kakao" && window.kakao && kakao.maps) return createKakao(el, opts);
    if (!window.L) {
      el.innerHTML = '<div style="display:grid;place-items:center;height:100%;color:#8B95A1;font-size:13px">지도를 불러오지 못했어요 (오프라인)</div>';
      const noop = () => api; const api = { clear: noop, line: noop, dot: noop, label: noop, fit: noop, circle: noop, onClick: noop, invalidate: noop, mover: noop, center: noop, map: null };
      return api;
    }
    const map = L.map(el, { zoomControl: opts.zoomControl !== false, attributionControl: true, scrollWheelZoom: opts.scroll !== false })
      .setView(opts.center || [37.5675, 127.018], opts.zoom || 14);
    L.tileLayer(TILE, { maxZoom: 19, subdomains: "abcd", attribution: ATTR }).addTo(map);
    if (map.zoomControl) map.zoomControl.setPosition("topright");
    const layer = L.layerGroup().addTo(map);
    let lastFit = null, moved = false;
    map.on("dragstart", () => { moved = true; });
    const api = {
      map, engine: "leaflet",
      clear() { layer.clearLayers(); return api; },
      line(path, o = {}) {
        if (!path || path.length < 2) return api;
        const op = o.opacity || 1;
        if (o.halo) L.polyline(path, { color: o.color || "#0F9F6E", weight: (o.weight || 5) + 16, opacity: .22, interactive: false }).addTo(layer);
        L.polyline(path, { color: "#fff", weight: (o.weight || 5) + 3, opacity: .9 * op, interactive: false }).addTo(layer);
        const main = L.polyline(path, { color: o.color || "#0F9F6E", weight: o.weight || 5, opacity: op, dashArray: o.dashed ? "6 8" : null, lineCap: "round", lineJoin: "round", interactive: !!o.onClick }).addTo(layer);
        if (o.onClick) {
          const hit = L.polyline(path, { color: "#000", weight: 18, opacity: 0.01 }).addTo(layer);
          [main, hit].forEach((x) => x.on("click", o.onClick));
        }
        if (o.z > 0) main.bringToFront();
        return api;
      },
      dot(coord, kind = "") {
        L.marker(coord, { icon: L.divIcon({ className: "", html: `<div class="jm-dot ${kind}"></div>`, iconSize: [0, 0] }), interactive: false }).addTo(layer);
        return api;
      },
      label(coord, text, kind = "") {
        L.marker(coord, { icon: L.divIcon({ className: "", html: `<div class="jm-pin ${kind}">${text}</div>`, iconSize: [0, 0] }), interactive: false, zIndexOffset: 500 }).addTo(layer);
        return api;
      },
      fit(paths, pad = 30) {
        const pts = paths.flat().filter(Boolean);
        if (pts.length) { lastFit = [paths, pad]; moved = false; map.stop(); map.fitBounds(L.latLngBounds(pts), { padding: Array.isArray(pad) ? pad : [pad, pad], animate: false }); }
        return api;
      },
      circle(coord, m) { L.circle(coord, { radius: m, weight: 1, color: "#2F5BEA", opacity: .5, fillOpacity: .08, interactive: false }).addTo(layer); return api; },
      onClick(fn) { map.on("click", (e) => fn([e.latlng.lat, e.latlng.lng])); return api; },
      invalidate() { setTimeout(() => { map.invalidateSize(); if (lastFit && !moved) api.fit(...lastFit); }, 50); return api; },   // 크기가 바뀌면 마지막 맞춤을 다시(손으로 옮겼으면 그대로)
      center(c, level = 5) { map.setView(c, Math.max(10, 19 - level)); return api; },
      mover(key, coord, html) {
        movers[key] = movers[key] || L.marker(coord || [0, 0], { interactive: false, zIndexOffset: 900 });
        const o = movers[key];
        if (!coord) { o.remove(); return api; }
        o.setIcon(L.divIcon({ className: "", html: `<div style="transform:translate(-50%,-50%)">${html}</div>`, iconSize: [0, 0] })); o.setLatLng(coord); o.addTo(map); return api;
      },
    };
    const movers = {};
    return api;
  }
  window.JMap = { ready, create, search, get engine() { return engine; } };
})();
