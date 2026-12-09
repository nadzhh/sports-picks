"""
site_nav.py — navigation du site par usage (Wilson, 03/12/2026 : « optimiser les onglets / sous-onglets », « vas-y pour
tout ») : 4 menus au lieu de 3 menus et 14 sous-onglets.

    Aujourd'hui   la page du jour + bandeau « Hier » (picks foot / NBA en unites, les 2 bankrolls en euros)
    Matchs        [Foot | Basket]  Simulation · Analyse (Basket : matchs reels / simules) · Picks
    Bankroll IA   [Foot | Basket | Les 2]  (Les 2 : calendrier commun des deux defis)
    Bilan         [Foot | Basket | Tous]  Historique · Resultats 24 h (Basket) · Bot de nuit

Les sections existantes ne bougent pas : ce module remplace seulement les boutons de menu et la fonction spNav
(les anciens appels spNav('foot', 'footsim'), spNav('basket', 'iabank'), spNav('iabank')... restent valables).
Retour a l'ancienne interface : retirer l'appel site_nav.inject dans generate_site.py (et le bloc dans index.html),
ou repartir du tag git « interface-avant-refonte-2026-12-03 ».

Le bandeau « Hier » et les vues « Les 2 / Tous » sont calcules dans la page a partir des calendriers deja affiches
(attribut data-daily, calendar_view.py) : toujours a jour quand la veille recharge une section.
Pas de style= en ligne (optimize_html les fige en classes dans index.html).
"""

HTML = r"""
<!-- Navigation par usage (site_nav.py, 03/12/2026) -->
<style>
.spn-seg{display:inline-flex;gap:2px;background:var(--bg,#0a0d0b);border:1px solid var(--line,#1f2a22);border-radius:9px;padding:2px;margin-right:6px}
.spn-seg .sub-tg{padding:6px 11px!important}
.spn-sep{width:1px;align-self:stretch;background:var(--line,#1f2a22);margin:4px 6px}
.spn-var{display:inline-flex;gap:2px;margin-left:6px;padding-left:8px;border-left:1px solid var(--line,#1f2a22)}
.spn-var .sub-tg{font-size:12.5px!important;padding:6px 10px!important}
#sp-hier{margin-bottom:14px}
#sp-hier .hi-t{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}
#sp-hier .hi-t h3{margin:0}
#sp-hier .hi-g{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
#sp-hier .hi-c{background:var(--chip,rgba(148,163,184,.07));border-radius:10px;padding:10px 12px;display:flex;flex-direction:column;gap:3px;min-width:0;cursor:pointer}
#sp-hier .hi-c:hover{outline:1px solid var(--line2,#2a352c)}
#sp-hier .hi-c span{font-size:12px;color:var(--mu,#9aa89e)}
#sp-hier .hi-c b{font-size:19px;font-weight:800;white-space:nowrap}
#sp-hier .hi-c small{font-size:11.5px;color:var(--mu,#9aa89e)}
.spn-both-note{font-size:12.5px;color:var(--mu,#9aa89e);margin:4px 2px 12px}
/* Aller a : raccourcis vers les cartes de la page + bouton retour en haut (Wilson, 07/12/2026) */
#sp-jump{display:none;align-items:center;gap:6px;flex-wrap:wrap;margin:-4px 0 14px}
#sp-jump.on{display:flex}
#sp-jump .spj-l{font-size:12px;color:var(--mu,#9aa89e);margin-right:2px;white-space:nowrap}
#sp-jump button{background:var(--chip,rgba(148,163,184,.07));border:1px solid var(--line,#1f2a22);color:var(--tx,#eef3ef);border-radius:999px;
  padding:5px 11px;font-size:12.5px;cursor:pointer;white-space:nowrap;font-family:inherit}
#sp-jump button:hover{border-color:var(--acc,#22c55e);color:var(--acc,#22c55e)}
.eb-card,[id^="sport-"] h2,[id^="sport-"] h3{scroll-margin-top:12px}
#sp-totop{position:fixed;left:18px;bottom:18px;z-index:10003;width:46px;height:46px;border-radius:999px;cursor:pointer;
  border:1px solid var(--line2,#2a352c);background:rgba(15,20,17,.94);color:var(--tx,#eef3ef);font-size:20px;line-height:1;
  display:none;align-items:center;justify-content:center;box-shadow:0 6px 18px rgba(0,0,0,.35);font-family:inherit}
#sp-totop.on{display:flex}
#sp-totop:hover{border-color:var(--acc,#22c55e);color:var(--acc,#22c55e)}
@media (max-width:720px){
  #sp-jump{flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;margin:-4px -10px 12px;padding:0 10px}
  #sp-jump::-webkit-scrollbar{display:none}
  #sp-jump button{padding:7px 12px;font-size:13px}
  .eb-card,[id^="sport-"] h2,[id^="sport-"] h3{scroll-margin-top:64px}
  #sp-totop{left:12px;bottom:calc(96px + env(safe-area-inset-bottom,0px));width:44px;height:44px}
  .sp-nav{grid-template-columns:repeat(4,1fr)!important}
  #sp-hier .hi-g{grid-template-columns:repeat(2,minmax(0,1fr))}
  .spn-seg{margin-right:4px}
}
</style>
<script>
(function(){
  var NAV = {
    today:  {ic: '🎯', lb: 'Aujourd’hui', items: {all: [['today', 'Aujourd’hui']]}},
    matchs: {ic: '🏟️', lb: 'Matchs', items: {
      foot:   [['footsim', 'Simulation'], ['footanalyse', 'Analyse'], ['footpicks', 'Picks']],
      basket: [['nbasim', 'Simulation'], ['analyse', 'Analyse', [['analyse', 'Matchs réels'], ['nbasimana', 'Matchs simulés']]], ['nbapicks', 'Picks']],
      hockey: [['hockeypicks', 'Picks']]}},
    bank:   {ic: '💰', lb: 'Bankroll IA', items: {
      foot: [['footbank', 'Bankroll foot']], basket: [['iabank', 'Bankroll basket']], hockey: [['hockeybank', 'Bankroll hockey']],
      both: [['bankboth', 'Les 3 bankrolls']]}},
    bilan:  {ic: '📅', lb: 'Bilan', items: {
      foot:   [['foothist2', 'Historique'], ['bot', '🤖 Bot de nuit']],
      basket: [['nbahist2', 'Historique'], ['nbares', 'Résultats 24 h'], ['bot', '🤖 Bot de nuit']],
      hockey: [['hockeyhist', 'Historique']],
      both:   [['histboth', 'Tous les picks'], ['iaduel', '🥊 Duel des IA'], ['lectures', '🔎 Lectures de Claude'], ['bot', '🤖 Bot de nuit']]}}
  };
  var SPORT_LB = {foot: '⚽ Foot', basket: '🏀 Basket', hockey: '🏒 Hockey', both: {bank: 'Σ Les 3', bilan: 'Σ Tous'}};
  // sous-onglet (ou variante) -> [menu, sport, sous-onglet parent]
  var MAP = {};
  Object.keys(NAV).forEach(function(m){ Object.keys(NAV[m].items).forEach(function(sp){
    NAV[m].items[sp].forEach(function(it){
      if(!MAP[it[0]]) MAP[it[0]] = [m, sp, it[0]];
      (it[2] || []).forEach(function(v){ if(!MAP[v[0]]) MAP[v[0]] = [m, sp, it[0]]; });
    });
  }); });
  MAP.nbasimana = ['matchs', 'basket', 'analyse'];
  var st = {main: 'today', sport: 'basket', sub: {}, vr: {}};
  try { var s0 = JSON.parse(localStorage.getItem('spNav2') || '{}'); if(s0 && s0.main) st = Object.assign(st, s0); } catch(e) {}
  function save(){ try { localStorage.setItem('spNav2', JSON.stringify(st)); } catch(e) {} }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function sportsOf(m){ return Object.keys(NAV[m].items); }

  // ── boutons du menu principal ──
  function buildMenu(){
    var nav = document.querySelector('.sp-nav'); if(!nav || nav.getAttribute('data-v2')) return;
    nav.setAttribute('data-v2', '1');
    nav.innerHTML = Object.keys(NAV).map(function(m){
      return '<button class="sport-btn" onclick="spNav(\'' + m + '\')" id="nav-' + m + '"><span class="sp-ic">' + NAV[m].ic
        + '</span> <span class="sp-lb">' + NAV[m].lb + '</span></button>';
    }).join('');
  }

  // ── navigation ──
  window.spNav = function(a, b, isVar){
    buildMenu();
    var main, sport = null, sub = b || null;
    if(NAV[a]) main = (sub && MAP[sub]) ? MAP[sub][0] : a;
    else if(a === 'foot' || a === 'basket'){            // anciens appels : spNav('foot', 'footsim')...
      sport = a; if(sub && MAP[sub]) main = MAP[sub][0]; else { main = 'matchs'; sub = null; }
    } else if(MAP[a]){ sub = a; main = MAP[a][0]; }      // spNav('iabank')
    else main = 'today';
    var target = null;
    if(sub && MAP[sub] && MAP[sub][0] === main){
      var mp = MAP[sub];
      if(!sport) sport = (sub === 'bot' && NAV[main].items[st.sport]) ? st.sport : mp[1];
      if(mp[2] !== sub || isVar){ st.vr[mp[2]] = sub; target = sub; }
      sub = mp[2];
    }
    var sps = sportsOf(main);
    if(!sport || sps.indexOf(sport) < 0) sport = sps.indexOf(st.sport) >= 0 ? st.sport : sps[0];
    var items = NAV[main].items[sport];
    if(!sub || !items.some(function(it){ return it[0] === sub; })) sub = st.sub[main + '|' + sport];
    if(!sub || !items.some(function(it){ return it[0] === sub; })) sub = items[0][0];
    var item = items.filter(function(it){ return it[0] === sub; })[0];
    if(!target) target = item[2] ? (st.vr[sub] || item[2][0][0]) : sub;
    st.main = main; if(sport !== 'all') st.sport = sport; st.sub[main + '|' + sport] = sub; save();
    window._spMain = main; window._spSub = target;
    renderBar(main, sport, items, sub, item, target);
    show(target);
    renderJump();
    document.querySelectorAll('.sp-nav .sport-btn').forEach(function(x){ x.classList.toggle('active', x.id === 'nav-' + main); });
  };
  function btn(on, js, lb){ return '<button class="sub-tg' + (on ? ' active' : '') + '" onclick="' + js + '">' + lb + '</button>'; }
  function renderBar(main, sport, items, sub, item, target){
    var bar = document.getElementById('sp-subnav'); if(!bar) return;
    var h = '', sps = sportsOf(main);
    if(sps.length > 1){
      h += '<span class="spn-seg">' + sps.map(function(sp){
        var lb = SPORT_LB[sp]; if(typeof lb === 'object') lb = lb[main];
        return btn(sp === sport, "spNavSport('" + sp + "')", lb);
      }).join('') + '</span>';
    }
    if(items.length > 1) h += items.map(function(it){ return btn(it[0] === sub, "spNav('" + main + "','" + it[0] + "')", it[1]); }).join('');
    if(item && item[2]) h += '<span class="spn-var">' + item[2].map(function(v){
      return btn(v[0] === target, "spNav('" + main + "','" + v[0] + "',1)", v[1]); }).join('') + '</span>';
    bar.innerHTML = h;
    bar.style.display = h ? 'flex' : 'none';
  }
  window.spNavSport = function(sp){ st.sport = sp; save(); spNav(st.main); };

  // ── affichage d'une section ──
  var EXTRA = ['bankboth', 'histboth'];
  // 🏒 Hockey (07/12/2026, hockey_site.py) : une section chargee a la premiere ouverture depuis hockey.html (publie par
  // la veille), deux vues comme les sections foot / basket ; rien dans index.html ni dans generate_site.
  var HK = {hockeypicks: 'picks', hockeyhist: 'hist'}, hkAt = 0;
  function hkView(){ var v = HK[window._spSub] || 'picks', el = document.getElementById('sport-hockey'); if(!el) return;
    el.querySelectorAll('.eb-view').forEach(function(x){ x.classList.toggle('on', x.getAttribute('data-view') === v); }); }
  function hkLoad(cb){
    var el = ensure('hockey'); hkAt = Date.now();
    fetch('hockey.html?t=' + Date.now(), {cache: 'no-store'}).then(function(r){ if(!r.ok) throw 0; return r.text(); })
      .then(function(h){ var m = /^<!--hockey:([^>]*)-->/.exec(h);
        if(m && m[1] !== el.getAttribute('data-v')){ el.innerHTML = h; el.setAttribute('data-v', m[1]);
          el.querySelectorAll('script').forEach(function(s){ var n = document.createElement('script'); n.textContent = s.textContent; s.parentNode.replaceChild(n, s); }); }
        hkView(); renderJump(); if(cb) cb(); })
      .catch(function(){ if(!el.innerHTML) el.innerHTML = '<div class="eb"><div class="eb-card eb-empty">Section hockey en cours de publication : réessaie dans quelques minutes.</div></div>'; });
  }
  window.spHockeyLoad = hkLoad;
  // 🥊 Duel des IA (07/12/2026, ia_duel_site.py) : fragment duel.html publie par le PC de Wilson (ia_duel.py daily)
  var duAt = 0;
  function duLoad(){
    var el = ensure('iaduel'); duAt = Date.now();
    fetch('duel.html?t=' + Date.now(), {cache: 'no-store'}).then(function(r){ if(!r.ok) throw 0; return r.text(); })
      .then(function(h){ var m = /^<!--duel:([^>]*)-->/.exec(h);
        if(m && m[1] !== el.getAttribute('data-v')){ el.innerHTML = h; el.setAttribute('data-v', m[1]); }
        renderJump(); })
      .catch(function(){ if(!el.innerHTML) el.innerHTML = '<div class="eb"><div class="eb-card eb-empty">Duel des IA en cours de publication : réessaie dans quelques minutes.</div></div>'; });
  }
  // 🔎 Lectures de Claude (09/12/2026, chat_lectures.py) : fragment lectures.html publie par le relais du chat
  var lcAt = 0;
  function lcLoad(){
    var el = ensure('lectures'); lcAt = Date.now();
    fetch('lectures.html?t=' + Date.now(), {cache: 'no-store'}).then(function(r){ if(!r.ok) throw 0; return r.text(); })
      .then(function(h){ var m = /^<!--lectures:([^>]*)-->/.exec(h);
        if(m && m[1] !== el.getAttribute('data-v')){ el.innerHTML = h; el.setAttribute('data-v', m[1]); }
        renderJump(); })
      .catch(function(){ if(!el.innerHTML) el.innerHTML = '<div class="eb"><div class="eb-card eb-empty">Aucune lecture publiée pour l’instant : elles arrivent avec les analyses approfondies du chat.</div></div>'; });
  }
  // 🏒 Bankroll IA hockey (08/12/2026, foot_bankroll sp="nhl") : nhl_bankroll.html publie par la veille, charge comme hockey.html
  var hbAt = 0;
  function hbLoad(cb){
    var el = ensure('hockeybank'); hbAt = Date.now();
    fetch('nhl_bankroll.html?t=' + Date.now(), {cache: 'no-store'}).then(function(r){ if(!r.ok) throw 0; return r.text(); })
      .then(function(h){ var m = /^<!--nhl-bank:([^>]*)-->/.exec(h);
        if(m && m[1] !== el.getAttribute('data-v')){ el.innerHTML = h; el.setAttribute('data-v', m[1]);
          el.querySelectorAll('script').forEach(function(s){ var n = document.createElement('script'); n.textContent = s.textContent; s.parentNode.replaceChild(n, s); }); }
        renderJump(); if(cb) cb(); })
      .catch(function(){ if(!el.innerHTML) el.innerHTML = '<div class="eb"><div class="eb-card eb-empty">Bankroll hockey en cours de publication : réessaie dans quelques minutes.</div></div>'; });
  }
  function hkHide(){ ['hockey', 'iaduel', 'hockeybank', 'lectures'].forEach(function(x){ var e = document.getElementById('sport-' + x); if(e) e.style.display = 'none'; }); }
  if(typeof window._hideAllSportSections === 'function' && !window._hideAllSportSections._hk){   // autres chemins (liens, recherche)
    var _h0 = window._hideAllSportSections;
    window._hideAllSportSections = function(){ hkHide(); return _h0.apply(this, arguments); };
    window._hideAllSportSections._hk = 1;
  }
  function ensure(id){
    var el = document.getElementById('sport-' + id); if(el) return el;
    el = document.createElement('div'); el.id = 'sport-' + id; el.className = 'eb';
    var ref = document.getElementById('sport-iabank') || document.getElementById('sport-today');
    if(ref && ref.parentNode) ref.parentNode.insertBefore(el, ref.nextSibling); else document.body.appendChild(el);
    el.style.display = 'none'; return el;
  }
  function show(t){
    EXTRA.concat(['hockey', 'iaduel', 'hockeybank', 'lectures']).forEach(function(x){ var e = document.getElementById('sport-' + x); if(e) e.style.display = 'none'; });
    if(t === 'iaduel'){
      if(typeof _hideAllSportSections === 'function') _hideAllSportSections();
      document.querySelectorAll('.sp-legacy').forEach(function(el){ el.style.display = 'none'; });
      var du = ensure('iaduel'); du.style.display = 'block';
      if(!du.getAttribute('data-v') || Date.now() - duAt > 120000) duLoad();
    } else if(t === 'lectures'){
      if(typeof _hideAllSportSections === 'function') _hideAllSportSections();
      document.querySelectorAll('.sp-legacy').forEach(function(el){ el.style.display = 'none'; });
      var lc = ensure('lectures'); lc.style.display = 'block';
      if(!lc.getAttribute('data-v') || Date.now() - lcAt > 120000) lcLoad();
    } else if(t === 'hockeybank'){
      if(typeof _hideAllSportSections === 'function') _hideAllSportSections();
      document.querySelectorAll('.sp-legacy').forEach(function(el){ el.style.display = 'none'; });
      var hb = ensure('hockeybank'); hb.style.display = 'block';
      if(!hb.getAttribute('data-v') || Date.now() - hbAt > 120000) hbLoad();
    } else if(HK[t]){
      if(typeof _hideAllSportSections === 'function') _hideAllSportSections();
      document.querySelectorAll('.sp-legacy').forEach(function(el){ el.style.display = 'none'; });
      var hk = ensure('hockey'); hk.style.display = 'block'; hkView();
      if(!hk.getAttribute('data-v') || Date.now() - hkAt > 120000) hkLoad();
    } else if(EXTRA.indexOf(t) >= 0){
      if(typeof _hideAllSportSections === 'function') _hideAllSportSections();
      document.querySelectorAll('.sp-legacy').forEach(function(el){ el.style.display = 'none'; });
      var el = ensure(t); el.style.display = 'block'; renderBoth(t);
    } else if(typeof spShow === 'function') spShow(t);
    if(t === 'today') renderHier();
  }
  window.spInit = function(){
    buildMenu();
    // section hockey chargee en fond (5 ko) : notification « nouveaux picks » et vue « Tous » sans ouvrir l'onglet
    setTimeout(function(){ if(!document.getElementById('sport-hockey') || !document.getElementById('sport-hockey').getAttribute('data-v')) hkLoad(); }, 2000);
    if(location.hash === '#bot'){ spNav('bilan', 'bot'); return; }
    spNav(NAV[st.main] ? st.main : 'today');
  };

  // ── calendriers : lecture des donnees posees par calendar_view.py, rendu identique ──
  var MOIS = ['janvier','février','mars','avril','mai','juin','juillet','août','septembre','octobre','novembre','décembre'];
  var JOURS = ['Lun','Mar','Mer','Jeu','Ven','Sam','Dim'];
  function cal(src){
    var el = document.querySelector('.cal[data-src="' + src + '"]'); if(!el) return null;
    try { return JSON.parse(el.getAttribute('data-daily') || '{}'); } catch(e) { return null; }
  }
  function merge(a, b){
    var o = {}; [a || {}, b || {}].forEach(function(d){ Object.keys(d).forEach(function(k){
      var v = o[k] || [0, 0]; o[k] = [v[0] + d[k][0], v[1] + d[k][1]]; }); }); return o;
  }
  function iso(d){ return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function fmt(v, unit, short){
    var s;
    if(unit === '€'){ s = short ? (Math.abs(v) >= 10 ? v.toFixed(0) : v.toFixed(1)) : v.toFixed(2); }
    else s = short ? v.toFixed(1) : v.toFixed(2);
    if(parseFloat(s) >= 0 && s.charAt(0) !== '-') s = '+' + s;
    s = s.replace('.', ',').replace('-', '−');
    return s + (short ? ' €' : ' €');   // 07/12/2026 (Wilson) : picks aussi affiches en euros, 1 u = 1 €
  }
  var CNAV = "var c=this.closest('.cal'),m=c.querySelectorAll('.cal-m'),i=[].indexOf.call(m,c.querySelector('.cal-m.on'))+D;if(i<0||i>=m.length)return;m.forEach(function(x){x.classList.remove('on')});m[i].classList.add('on');";
  function pl(n, w){ return n + ' ' + w + (n > 1 ? 's' : ''); }
  function cls(v){ return v > 0.004 ? ' eb-acc' : v < -0.004 ? ' eb-neg' : ''; }
  function calCard(daily, unit, title, sub){
    var days = Object.keys(daily).filter(function(d){ return daily[d] && daily[d][1]; }).sort();
    if(!days.length) return '<div class="eb-card"><div class="eb-empty">Pas encore de pari réglé.</div></div>';
    var today = iso(new Date()), months = [];
    // du 1er mois avec un pari jusqu'au mois en cours, meme vide
    var cy = +days[0].slice(0, 4), cm = +days[0].slice(5, 7), lastM = days[days.length - 1].slice(0, 7) > today.slice(0, 7) ? days[days.length - 1].slice(0, 7) : today.slice(0, 7);
    while(cy + '-' + ('0' + cm).slice(-2) <= lastM){ months.push(cy + '-' + ('0' + cm).slice(-2)); if(cm === 12){ cy++; cm = 1; } else cm++; }
    var out = '';
    months.forEach(function(ym, k){
      var y = +ym.slice(0, 4), m = +ym.slice(5), first = new Date(y, m - 1, 1), nd = new Date(y, m, 0).getDate();
      var dm = days.filter(function(d){ return d.slice(0, 7) === ym; });
      var tot = dm.reduce(function(a, d){ return a + daily[d][0]; }, 0);
      var w = dm.filter(function(d){ return daily[d][0] > 0.004; }).length, l = dm.filter(function(d){ return daily[d][0] < -0.004; }).length;
      var cells = new Array((first.getDay() + 6) % 7 + 1).join('<i class="cal-x"></i>');
      for(var dd = 1; dd <= nd; dd++){
        var key = ym + '-' + ('0' + dd).slice(-2), v = daily[key], c = 'cal-d' + (key === today ? ' cal-today' : '');
        if(v && v[1]){
          c += v[0] > 0.004 ? ' cal-w' : v[0] < -0.004 ? ' cal-l' : ' cal-z';
          cells += '<span class="' + c + '" title="' + esc(dd + ' ' + MOIS[m - 1] + ' : ' + fmt(v[0], unit) + ' · ' + pl(v[1], 'pari')) + '"><b>' + dd + '</b><em>' + fmt(v[0], unit, true) + '</em></span>';
        } else cells += '<span class="' + c + '"><b>' + dd + '</b></span>';
      }
      var last = k === months.length - 1;
      out += '<div class="cal-m' + (last ? ' on' : '') + '"><div class="cal-top">'
        + '<button class="cal-nav" onclick="' + CNAV.replace('+D;', '-1;') + '"' + (k === 0 ? ' disabled' : '') + ' aria-label="Mois précédent">‹</button>'
        + '<span class="cal-t">' + MOIS[m - 1].charAt(0).toUpperCase() + MOIS[m - 1].slice(1) + ' ' + y + '</span>'
        + '<button class="cal-nav" onclick="' + CNAV.replace('+D;', '+1;') + '"' + (last ? ' disabled' : '') + ' aria-label="Mois suivant">›</button>'
        + '<span class="cal-tot ' + (tot >= 0 ? 'eb-acc' : 'eb-neg') + '">' + fmt(tot, unit) + '</span></div>'
        + '<div class="cal-sub">' + (dm.length ? pl(w, 'jour') + ' gagnant' + (w > 1 ? 's' : '') + ' · ' + l + ' perdant' + (l > 1 ? 's' : '') : 'aucun pari réglé ce mois-ci') + '</div>'
        + '<div class="cal-g">' + JOURS.map(function(j){ return '<i class="cal-h">' + j + '</i>'; }).join('') + cells + '</div></div>';
    });
    return '<div class="eb-card cal"><h3 class="eb-h">' + title + (sub ? ' <small>' + sub + '</small>' : '') + '</h3>'
      + '<div class="cal-wrap"><div class="cal-ms">' + out + '</div>' + side(daily, days, unit, today) + '</div></div>';
  }
  function side(daily, days, unit, today){
    function tile(lab, v, sub){ return '<div class="cal-st"><span>' + lab + '</span><b class="cal-sv' + (v == null ? '' : cls(v)) + '">'
      + (v == null ? '–' : fmt(v, unit)) + '</b>' + (sub ? '<small>' + sub + '</small>' : '') + '</div>'; }
    function span(d0, d1){ var ks = days.filter(function(d){ return d >= d0 && d <= d1; });
      return [ks.reduce(function(a, d){ return a + daily[d][0]; }, 0), ks.length, ks.reduce(function(a, d){ return a + daily[d][1]; }, 0)]; }
    var t = new Date(), y = new Date(t.getTime() - 864e5), w7 = new Date(t.getTime() - 6 * 864e5), h = '';
    [['Aujourd’hui', today], ['Hier', iso(y)]].forEach(function(p){ var v = daily[p[1]];
      h += tile(p[0], v ? v[0] : null, v ? pl(v[1], 'pari') : 'pas de pari réglé'); });
    var s = span(iso(w7), today);
    h += tile('7 derniers jours', s[1] ? s[0] : null, s[1] ? pl(s[1], 'jour') + ' joué' + (s[1] > 1 ? 's' : '') + ' · ' + pl(s[2], 'pari') : 'rien de réglé');
    s = span(today.slice(0, 7) + '-01', today);
    var mo = MOIS[t.getMonth()];
    h += tile(mo.charAt(0).toUpperCase() + mo.slice(1), s[1] ? s[0] : null, s[1] ? pl(s[1], 'jour') + ' joué' + (s[1] > 1 ? 's' : '') : 'pas encore de jour joué');
    var best = days.slice().sort(function(a, b){ return daily[b][0] - daily[a][0]; })[0], worst = days.slice().sort(function(a, b){ return daily[a][0] - daily[b][0]; })[0];
    var lab = function(d){ return (+d.slice(8)) + ' ' + MOIS[+d.slice(5, 7) - 1]; };
    h += tile('Meilleur jour', daily[best][0], lab(best)) + tile('Pire jour', daily[worst][0], lab(worst));
    var sg = function(x){ return x > 0.004 ? 1 : x < -0.004 ? -1 : 0; }, last = sg(daily[days[days.length - 1]][0]), n = 0;
    for(var i = days.length - 1; i >= 0; i--){ if(last === 0 || sg(daily[days[i]][0]) !== last) break; n++; }
    h += '<div class="cal-st"><span>Série en cours</span><b class="cal-sv' + (last > 0 ? ' eb-acc' : last < 0 ? ' eb-neg' : '') + '">'
      + (last > 0 ? pl(n, 'jour') + ' gagnant' + (n > 1 ? 's' : '') : last < 0 ? pl(n, 'jour') + ' perdant' + (n > 1 ? 's' : '') : 'dernier jour à zéro')
      + '</b><small>jours joués d’affilée</small></div>';
    var tot = days.reduce(function(a, d){ return a + daily[d][0]; }, 0), wn = days.filter(function(d){ return daily[d][0] > 0.004; }).length;
    h += tile('Moyenne par jour joué', tot / days.length, wn + ' gagnant' + (wn > 1 ? 's' : '') + ' sur ' + days.length);
    return '<div class="cal-side">' + h + '</div>';
  }
  function setHTML(el, h){ if(el && el._h !== h){ el._h = h; el.innerHTML = h; } }
  function renderBoth(t){
    var el = document.getElementById('sport-' + t); if(!el || el.style.display === 'none') return;
    if(t === 'bankboth'){
      var f = cal('bank-foot'), b = cal('bank-nba'), hb = cal('bank-nhl');
      if(!document.getElementById('sport-hockeybank')) hbLoad(function(){ renderBoth(t); });
      setHTML(el, '<p class="spn-both-note">Les trois défis x2 additionnés, en euros : chaque jour = gain ou perte des paris réglés '
        + '(foot + basket + hockey). Le détail est dans chaque bankroll.' + (f && b && (hb || (document.getElementById('sport-hockeybank') || {getAttribute: function(){}}).getAttribute('data-v')) ? '' : ' <b>Une des bankrolls est encore en chargement.</b>') + '</p>'
        + calCard(merge(merge(f, b), hb), '€', 'Les 3 bankrolls, jour par jour', 'Bankroll IA foot + basket + hockey'));
    } else {
      var pf = cal('picks-foot'), pn = cal('picks-nba'), ph = cal('picks-nhl');
      if(!document.getElementById('sport-hockey') && window.spHockeyLoad) spHockeyLoad(function(){ renderBoth(t); });
      setHTML(el, '<p class="spn-both-note">Tous les picks envoyés (onglet Picks, Telegram), foot, NBA et hockey additionnés : 1 € par pick à la cote prise.'
        + (pf && pn ? '' : ' <b>Un des historiques est encore en chargement.</b>') + '</p>'
        + calCard(merge(merge(pf, pn), ph), 'u', 'Tous les picks, jour par jour', 'foot + NBA + hockey'));
    }
  }

  // ── « Aller à » : un raccourci par carte visible (titres h2/h3 de la section affichee) + bouton ↑ ──
  // Wilson, 07/12/2026 : « je dois trop descendre pour arriver aux défis ; un truc en haut, je clique et j'arrive
  // direct au bon endroit, et pouvoir remonter tout en haut ». Construit depuis les titres : rien a maintenir quand
  // une carte est ajoutee. Barre cachee sous 3 titres.
  var J = [];
  function label(h){
    var c = h.cloneNode(true);
    c.querySelectorAll('small,.eb-meta,button,select,input').forEach(function(x){ x.remove(); });
    var t = c.textContent.replace(/\s+/g, ' ').trim();
    return t.length > 30 ? t.slice(0, 29).trim() + '…' : t;
  }
  function renderJump(){
    var bar = document.getElementById('sp-subnav'); if(!bar || !bar.parentNode) return;
    var el = document.getElementById('sp-jump');
    if(!el){ el = document.createElement('div'); el.id = 'sp-jump'; bar.parentNode.insertBefore(el, bar.nextSibling); }
    var seen = {}, hs = [];
    document.querySelectorAll('[id^="sport-"] h2, [id^="sport-"] h3').forEach(function(h){
      if(hs.length >= 16 || h.offsetParent === null) return;
      var t = label(h); if(!t || seen[t]) return;
      seen[t] = 1; hs.push([h, t]);
    });
    J = hs.map(function(x){ return x[0]; });
    var html = hs.length < 3 ? '' : '<span class="spj-l">Aller à</span>' + hs.map(function(x, i){
      return '<button onclick="spJump(' + i + ')">' + esc(x[1]) + '</button>'; }).join('');
    setHTML(el, html);
    el.classList.toggle('on', !!html);
  }
  window.spJump = function(i){
    var h = J[i]; if(!h) return;
    var c = h.closest('.eb-card');   // la carte entiere si c'est son titre, sinon le sous-titre lui-meme
    (c && c.querySelector('h2,h3') === h ? c : h).scrollIntoView({behavior: 'smooth', block: 'start'});
  };
  var top = document.createElement('button');
  top.id = 'sp-totop'; top.textContent = '↑'; top.title = 'Remonter en haut'; top.setAttribute('aria-label', 'Remonter en haut');
  top.onclick = function(){ window.scrollTo({top: 0, behavior: 'smooth'}); };
  function onScroll(){ top.classList.toggle('on', window.scrollY > 600); }
  window.addEventListener('scroll', onScroll, {passive: true});
  function addTop(){ if(document.body && !top.parentNode){ document.body.appendChild(top); onScroll(); } }
  if(document.body) addTop(); else document.addEventListener('DOMContentLoaded', addTop);
  // vues internes (match choisi, onglets d'une carte) : les titres changent sans ajout au DOM
  document.addEventListener('click', function(){ setTimeout(renderJump, 350); }, true);

  // ── bandeau « Hier » de la page Aujourd'hui ──
  function renderHier(){
    var host = document.getElementById('sport-today'); if(!host || host.style.display === 'none') return;
    var el = document.getElementById('sp-hier');
    if(!el){ el = document.createElement('div'); el.id = 'sp-hier'; el.className = 'eb'; host.insertBefore(el, host.firstChild); }
    var t = new Date(), y = iso(new Date(t.getTime() - 864e5)), mo = iso(t).slice(0, 7);
    var src = [['picks-foot', '⚽ Picks foot', 'u', "spNav('bilan','foothist2')"], ['picks-nba', '🏀 Picks NBA', 'u', "spNav('bilan','nbahist2')"],
               ['bank-foot', '💰 Bankroll foot', '€', "spNav('bank','footbank')"], ['bank-nba', '💰 Bankroll basket', '€', "spNav('bank','iabank')"]];
    var any = false, h = src.map(function(s){
      var d = cal(s[0]), v = d && d[y], m = 0, nm = 0;
      if(d) Object.keys(d).forEach(function(k){ if(k.slice(0, 7) === mo){ m += d[k][0]; nm += 1; } });
      if(v) any = true;
      return '<div class="hi-c" onclick="' + s[3] + ';window.scrollTo(0,0)"><span>' + s[1] + '</span><b class="' + (v ? cls(v[0]).trim() : '') + '">'
        + (v ? fmt(v[0], s[2]) : '–') + '</b><small>' + (v ? pl(v[1], 'pari') : d ? 'rien de réglé hier' : 'en chargement…')
        + (d && nm ? ' · ' + MOIS[t.getMonth()] + ' ' + fmt(m, s[2]) : '') + '</small></div>';
    }).join('');
    var yd = new Date(t.getTime() - 864e5);
    setHTML(el, '<div class="eb-card"><div class="hi-t"><h3 class="eb-h">Hier · ' + yd.getDate() + ' ' + MOIS[yd.getMonth()] + '</h3>'
      + '<small class="eb-meta">picks à 1 € par pick · bankrolls en euros · touche une case pour le détail'
      + (any ? '' : ' · aucun pari réglé hier') + '</small></div><div class="hi-g">' + h + '</div></div>');
  }

  // les sections rechargees par la veille changent les calendriers : on recalcule (sans boucle : setHTML ne
  // reecrit que si le contenu change)
  var pend = false;
  new MutationObserver(function(){
    if(pend) return; pend = true;
    setTimeout(function(){ pend = false; renderHier(); EXTRA.forEach(renderBoth); renderJump(); }, 400);
  }).observe(document.documentElement, {childList: true, subtree: true});
  buildMenu();
})();
</script>
"""


def inject(html):
    """Ajoute la navigation juste avant le dernier </body> de la page."""
    k = html.rfind("</body>")
    return html[:k] + HTML + html[k:] if k >= 0 else html
