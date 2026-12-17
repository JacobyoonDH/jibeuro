// 로그인 입력칸 회귀 검사 (카카오톡 앱 안 브라우저 흉내). 실행: node tests/ui/login_inapp.js http://localhost:8765
// 입력한 글자의 색·투명도·글꼴과, 입력칸 위에 실제로 어두운 글자 화소가 그려졌는지를 확인합니다.
const { chromium } = require('playwright');
const base = process.argv[2] || 'http://localhost:8765';
(async () => {
  const b = await chromium.launch({ args: ['--blink-settings=forceDarkModeEnabled=true'] });   // 휴대폰 강제 다크 모드 흉내
  const ctx = await b.newContext({ viewport: { width: 380, height: 820 }, isMobile: true, hasTouch: true, colorScheme: 'dark',
    userAgent: 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0 Mobile Safari/537.36;KAKAOTALK 2410900' });
  const p = await ctx.newPage();
  await p.route(/jsdelivr|dapi\.kakao|cartocdn/, (r) => r.abort());
  await p.route('**/api/meta', async (r) => { await new Promise((x) => setTimeout(x, 1500)); r.continue(); });   // 입력 중에 초기화가 끝나는 상황
  await p.goto(base + '/worker/?stay=1');   // 기본 브라우저로 넘기기는 건너뛰고 앱 안 화면 자체를 검사
  let fail = 0;
  const vals = { name: '김동대', phone: '010-1234-5678', pin: '1234' };
  for (const [n, v] of Object.entries(vals)) { await p.click(`input[name=${n}]`); await p.keyboard.type(v, { delay: 120 }); }
  await p.waitForTimeout(2500);
  for (const n of Object.keys(vals)) {
    const st = await p.$eval(`input[name=${n}]`, (el) => { const c = getComputedStyle(el); let a = el, op = 1, fx = [];
      while (a) { const s = getComputedStyle(a); op *= +s.opacity; if (s.filter !== 'none' || s.backdropFilter && s.backdropFilter !== 'none' || s.mixBlendMode !== 'normal') fx.push(a.className || a.tagName); a = a.parentElement; }
      return { color: c.webkitTextFillColor, vis: c.visibility, op, fx, value: el.value }; });
    const ok = st.color === 'rgb(29, 28, 43)' && st.vis === 'visible' && st.op === 1 && !st.fx.length && st.value === vals[n];
    const box = await (await p.$(`input[name=${n}]`)).screenshot();
    const dark = await p.evaluate(async (b64) => { const img = new Image(); img.src = 'data:image/png;base64,' + b64; await img.decode();
      const c = document.createElement('canvas'); c.width = img.width; c.height = img.height; const x = c.getContext('2d'); x.drawImage(img, 0, 0);
      const d = x.getImageData(0, 0, c.width, c.height).data; let k = 0; for (let i = 0; i < d.length; i += 4) if (d[i] + d[i + 1] + d[i + 2] < 250) k++; return k; }, box.toString('base64'));
    console.log(n, JSON.stringify(st), 'dark px', dark, ok && dark > 40 ? 'OK' : 'FAIL');
    if (!(ok && dark > 40)) fail++;
  }
  await p.screenshot({ path: 'login_inapp.png' });
  await b.close();
  process.exit(fail ? 1 : 0);
})();
