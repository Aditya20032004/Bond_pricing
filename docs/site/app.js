/* yubi_bond feature-site shared behavior */
(function(){
  var root = document.documentElement;
  root.classList.add('js');
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* scroll progress */
  var prog = document.getElementById('progress');
  if (prog){
    function onScroll(){
      var h = document.documentElement;
      var max = h.scrollHeight - h.clientHeight;
      prog.style.width = (max > 0 ? (h.scrollTop / max) * 100 : 0) + '%';
    }
    window.addEventListener('scroll', onScroll, {passive:true});
    onScroll();
  }

  /* nav active page */
  var file = location.pathname.split('/').pop() || 'index.html';
  document.querySelectorAll('.nav-links a').forEach(function(a){
    if (a.getAttribute('href') === file) a.classList.add('active');
  });

  /* hero curve draw (index only) */
  var line = document.getElementById('pvline');
  if (line){
    if (reduced){
      line.style.strokeDasharray = 'none';
    } else {
      line.style.strokeDasharray = '1';
      line.style.strokeDashoffset = '1';
      requestAnimationFrame(function(){
        requestAnimationFrame(function(){
          line.style.transition = 'stroke-dashoffset 1.8s cubic-bezier(.3,.6,.2,1) .3s';
          line.style.strokeDashoffset = '0';
        });
      });
    }
  }

  /* count-up */
  function fmt(v, d){
    return d > 0 ? v.toFixed(d) : Math.round(v).toLocaleString('en-US');
  }
  function runCount(el){
    if (el.dataset.done) return;
    el.dataset.done = '1';
    var target = parseFloat(el.dataset.target);
    var dec = parseInt(el.dataset.decimals || '0', 10);
    if (reduced){ el.textContent = fmt(target, dec); return; }
    var t0 = null, dur = 1200;
    function step(ts){
      if (!t0) t0 = ts;
      var p = Math.min((ts - t0) / dur, 1);
      var e = 1 - Math.pow(1 - p, 3); /* ease-out cubic */
      el.textContent = fmt(target * e, dec);
      if (p < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }

  /* timing bars */
  function runBars(scope){
    scope.querySelectorAll('.bar-row').forEach(function(row, i){
      var fill = row.querySelector('.bar-fill');
      var w = parseFloat(row.dataset.w) || 0;
      if (reduced){ fill.style.width = Math.max(w, 2) + '%'; return; }
      setTimeout(function(){ fill.style.width = Math.max(w, 2) + '%'; }, 120 * i);
    });
  }

  /* card stagger: delay only while revealing, then clear so hover stays snappy */
  var cards = document.querySelectorAll('.cards .reveal');
  cards.forEach(function(c, i){
    c.style.transitionDelay = (i * 60) + 'ms';
    c.addEventListener('transitionend', function h(){
      c.style.transitionDelay = '';
      c.removeEventListener('transitionend', h);
    });
  });

  /* reveal observer */
  var revealEls = document.querySelectorAll('.reveal');
  if (!('IntersectionObserver' in window) || reduced){
    revealEls.forEach(function(el){ el.classList.add('in'); });
    document.querySelectorAll('.count').forEach(runCount);
    var tb0 = document.getElementById('timing-bars'); if (tb0) runBars(tb0);
    return;
  }
  var io = new IntersectionObserver(function(entries){
    entries.forEach(function(en){
      if (!en.isIntersecting) return;
      var el = en.target;
      el.classList.add('in');
      el.querySelectorAll('.count').forEach(runCount);
      io.unobserve(el);
    });
  }, {threshold:.15, rootMargin:'0px 0px -40px 0px'});
  revealEls.forEach(function(el){ io.observe(el); });

  /* timing bars animate when their panel reveals */
  var barPanel = document.getElementById('timing-bars');
  if (barPanel){
    var bio = new IntersectionObserver(function(entries){
      entries.forEach(function(en){
        if (en.isIntersecting){ runBars(barPanel); bio.disconnect(); }
      });
    }, {threshold:.3});
    bio.observe(barPanel);
  }
})();