function applyTheme(isDark){
  document.documentElement.classList.toggle('dark',isDark);
  const meta=document.querySelector('meta[name="theme-color"]');
  if(meta)meta.setAttribute('content',isDark?'#1e1e1e':'#f7f6f8');
  const current=isDark?'dark':'light';
  document.querySelectorAll('[data-theme-choice]').forEach(btn=>{
    const active=btn.getAttribute('data-theme-choice')===current;
    btn.classList.toggle('active',active);
    btn.setAttribute('aria-checked',String(active));
  });
}
function syncTheme(){
  try{
    applyTheme(localStorage.getItem('faithtrack-theme')==='dark');
  }catch(e){}
}
function setTheme(mode){
  const isDark=mode==='dark';
  applyTheme(isDark);
  try{
    localStorage.setItem('faithtrack-theme',isDark?'dark':'light');
  }catch(e){}
}
function toggleTheme(){
  setTheme(document.documentElement.classList.contains('dark')?'light':'dark');
}
syncTheme();
function applySidebarState(hidden){
  document.documentElement.classList.toggle('sidebar-hidden',hidden);
  const btn=document.querySelector('.sidebar-collapse-toggle');
  if(btn){
    btn.setAttribute('aria-pressed',String(hidden));
    btn.setAttribute('aria-label',hidden?'Show sidebar':'Hide sidebar');
    const span=btn.querySelector('span');
    if(span)span.textContent=hidden?'Show sidebar':'Hide sidebar';
  }
}
function syncSidebarState(){
  try{
    applySidebarState(localStorage.getItem('faithtrack-sidebar')==='hidden');
  }catch(e){}
}
function toggleSidebarCollapse(){
  const nextHidden=!document.documentElement.classList.contains('sidebar-hidden');
  document.documentElement.classList.add('sidebar-animating');
  applySidebarState(nextHidden);
  try{
    localStorage.setItem('faithtrack-sidebar',nextHidden?'hidden':'visible');
  }catch(e){}
  window.setTimeout(()=>document.documentElement.classList.remove('sidebar-animating'),240);
}
syncSidebarState();
window.addEventListener('storage',e=>{
  if(e.key==='faithtrack-theme')syncTheme();
  if(e.key==='faithtrack-sidebar')syncSidebarState();
});
window.addEventListener('pageshow',()=>{
  syncTheme();
  syncSidebarState();
});
function toggleSidebar(){
  const open=document.body.classList.toggle('nav-open');
  const button=document.querySelector('.mobile-menu-toggle');
  if(button){button.setAttribute('aria-expanded',String(open));button.setAttribute('aria-label',open?'Close navigation':'Open navigation');button.textContent=open?'×':'☰';}
}
function closeSidebar(){
  document.body.classList.remove('nav-open');
  const button=document.querySelector('.mobile-menu-toggle');
  if(button){button.setAttribute('aria-expanded','false');button.setAttribute('aria-label','Open navigation');button.textContent='☰';}
}
function updateFastingPreview(){
  const durEl=document.getElementById('fastingDuration');
  const unitEl=document.getElementById('fastingUnit');
  const out=document.getElementById('fastingPreview');
  if(!durEl||!unitEl||!out)return;
  const dayHrs=parseFloat(unitEl.getAttribute('data-day-hours'))||24;
  const val=parseFloat(durEl.value);
  if(!val||val<=0){
    out.textContent=`1 day = ${dayHrs} hours`;
    return;
  }
  if(unitEl.value==='days'){
    const hrs=Number((val*dayHrs).toFixed(2));
    out.textContent=`${val} ${val===1?'day':'days'} = ${hrs} ${hrs===1?'hour':'hours'}`;
  }else{
    const days=Number((val/dayHrs).toFixed(2));
    out.textContent=`${val} ${val===1?'hour':'hours'} = ${days} ${days===1?'day':'days'}`;
  }
}
function previewAvatar(input){
  const preview=document.getElementById('avatarPreview');
  const file=input&&input.files&&input.files[0];
  if(!preview||!file)return;
  const reader=new FileReader();
  reader.onload=e=>{
    const src=e.target.result;
    const img=document.createElement('img');
    img.className='avatar-img';
    img.alt='Selected profile picture';
    img.src=src;
    preview.replaceChildren(img);

    // Resize & compress avatar to a crisp 256x256 JPEG so it uploads fast & syncs cleanly across devices
    const loader=new Image();
    loader.onload=()=>{
      try{
        const size=256;
        const canvas=document.createElement('canvas');
        canvas.width=size;
        canvas.height=size;
        const ctx=canvas.getContext('2d');
        const side=Math.min(loader.width,loader.height);
        const sx=(loader.width-side)/2;
        const sy=(loader.height-side)/2;
        ctx.drawImage(loader,sx,sy,side,side,0,0,size,size);
        canvas.toBlob(blob=>{
          if(!blob||typeof DataTransfer==='undefined')return;
          const dt=new DataTransfer();
          dt.items.add(new File([blob],'avatar.jpg',{type:'image/jpeg'}));
          input.files=dt.files;
        },'image/jpeg',0.85);
      }catch(err){}
    };
    loader.src=src;
  };
  reader.readAsDataURL(file);
}
function togglePassword(btn){
  const wrap=btn&&btn.closest('.password-field');
  const input=wrap&&wrap.querySelector('input');
  if(!input)return;
  const showing=input.type==='password';
  input.type=showing?'text':'password';
  btn.textContent=showing?'Hide':'Show';
  btn.setAttribute('aria-label',showing?'Hide password':'Show password');
  btn.setAttribute('aria-pressed',String(showing));
}
function setMetric(){
  const catEl=document.getElementById('targetCategory');
  const metEl=document.getElementById('targetMetric');
  if(!catEl||!metEl)return;
  const map={Finance:'amount',Prayer:'hours',Fasting:'hours',Bible:'chapters'};
  metEl.value=map[catEl.value]||'count';
}
setMetric();
function makeFirstLetterHint(text){
  return (text||'').replace(/([A-Za-z])([A-Za-z'’-]*)/g,(_,first,rest)=>first+rest.replace(/[A-Za-z]/g,'_'));
}
let _notesRawVerse='';
let _notesHintOn=false;
function openNotesModal(btn){
  const modal=document.getElementById('notesModal');
  if(!modal||!btn)return;
  const title=document.getElementById('notesModalTitle');
  const meta=document.getElementById('notesModalMeta');
  const body=document.getElementById('notesModalBody');
  const learningsWrap=document.getElementById('notesModalLearningsWrap');
  const learningsEl=document.getElementById('notesModalLearnings');
  const foot=document.getElementById('notesModalFoot');
  const pbtn=document.getElementById('notesPracticeBtn');
  const hbtn=document.getElementById('notesHintBtn');
  if(title)title.textContent=btn.getAttribute('data-note-title')||'Notes';
  if(meta)meta.textContent=btn.getAttribute('data-note-meta')||'';
  const noteText=(btn.getAttribute('data-note-body')||'').trim();
  const learningsText=(btn.getAttribute('data-note-learnings')||'').trim();
  _notesRawVerse=noteText;
  _notesHintOn=false;
  if(body){
    body.textContent=noteText;
    body.hidden=!noteText;
    body.classList.remove('verse-blurred');
  }
  if(learningsWrap&&learningsEl){
    learningsEl.textContent=learningsText;
    learningsWrap.hidden=!learningsText;
  }
  const canPractice=btn.getAttribute('data-note-practice')==='true';
  if(foot)foot.hidden=!canPractice;
  if(pbtn)pbtn.textContent='Hide text to practice';
  if(hbtn)hbtn.textContent='First-letter hint';
  modal.hidden=false;
  document.body.style.overflow='hidden';
}
function toggleVerseHint(){
  const body=document.getElementById('notesModalBody');
  const hbtn=document.getElementById('notesHintBtn');
  const pbtn=document.getElementById('notesPracticeBtn');
  if(!body||!hbtn)return;
  _notesHintOn=!_notesHintOn;
  body.classList.remove('verse-blurred');
  body.textContent=_notesHintOn?makeFirstLetterHint(_notesRawVerse):_notesRawVerse;
  hbtn.textContent=_notesHintOn?'Show full verse':'First-letter hint';
  if(pbtn)pbtn.textContent='Hide text to practice';
}
function toggleVersePractice(){
  const body=document.getElementById('notesModalBody');
  const pbtn=document.getElementById('notesPracticeBtn');
  const hbtn=document.getElementById('notesHintBtn');
  if(!body||!pbtn)return;
  if(_notesHintOn){
    _notesHintOn=false;
    body.textContent=_notesRawVerse;
    if(hbtn)hbtn.textContent='First-letter hint';
  }
  const hidden=body.classList.toggle('verse-blurred');
  pbtn.textContent=hidden?'Reveal verse':'Hide text to practice';
}
function closeNotesModal(){
  const modal=document.getElementById('notesModal');
  if(!modal||modal.hidden)return;
  modal.hidden=true;
  document.body.style.overflow='';
}
let _activeStatusFilter='';
function setStatusFilter(status,btn){
  _activeStatusFilter=status||'';
  document.querySelectorAll('.status-filter-pill').forEach(b=>b.classList.toggle('active',b===btn));
  filterRecords();
}
function filterRecords(){
  const q=(document.getElementById('recordSearch')?.value||'').trim().toLowerCase();
  const kind=document.getElementById('recordKindFilter')?.value||'';
  const rows=document.querySelectorAll('#recordList .record');
  let visible=0;
  rows.forEach(row=>{
    const matchesKind=!kind||row.getAttribute('data-kind')===kind;
    const matchesStatus=!_activeStatusFilter||row.getAttribute('data-status')===_activeStatusFilter;
    const matchesQuery=!q||(row.getAttribute('data-search')||'').includes(q);
    const show=matchesKind&&matchesStatus&&matchesQuery;
    row.style.display=show?'':'none';
    if(show)visible++;
  });
  const empty=document.getElementById('filterEmptyState');
  if(empty)empty.hidden=visible>0;
}
function openEditModal(btn){
  const modal=document.getElementById('editRecordModal');
  const form=document.getElementById('editRecordForm');
  if(!modal||!form||!btn)return;
  form.action=btn.getAttribute('data-edit-url')||'';
  const setVal=(id,attr)=>{const el=document.getElementById(id);if(el)el.value=btn.getAttribute(attr)||'';};
  setVal('editSyncId','data-sync-id');
  setVal('editKind','data-kind');
  setVal('editDate','data-date');
  setVal('editTitle','data-title');
  setVal('editPerson','data-person');
  setVal('editAuthor','data-author');
  setVal('editBuilding','data-building');
  setVal('editDescription','data-description');
  setVal('editNotes','data-notes');
  setVal('editLearnings','data-learnings');
  setVal('editStatus','data-status');
  setVal('editTotalChapters','data-total-chapters');
  setVal('editAmount','data-amount');
  setVal('editHours','data-hours');
  setVal('editChapters','data-chapters');
  const durEl=document.getElementById('editDuration');
  const unitEl=document.getElementById('editUnit');
  if(durEl&&unitEl){
    durEl.value=btn.getAttribute('data-hours')||'';
    unitEl.value='hours';
  }
  modal.hidden=false;
  document.body.style.overflow='hidden';
}
function closeEditModal(){
  const modal=document.getElementById('editRecordModal');
  if(!modal||modal.hidden)return;
  modal.hidden=true;
  document.body.style.overflow='';
}
async function toggleBibleBook(btn){
  if(!btn)return;
  const book=btn.getAttribute('data-book');
  if(!book)return;
  btn.disabled=true;
  try{
    const res=await fetch('/bible/toggle-book',{
      method:'POST',
      headers:{'Content-Type':'application/json','X-Requested-With':'fetch'},
      body:JSON.stringify({book}),
    });
    const data=await res.json();
    if(data&&data.ok){
      btn.classList.toggle('is-done',Boolean(data.completed));
      const pct=Math.round((data.total_completed/66)*100);
      const badge=document.getElementById('bibleTotalBadge');
      const bar=document.getElementById('bibleBooksBar');
      const ot=document.getElementById('otCount');
      const nt=document.getElementById('ntCount');
      if(badge)badge.textContent=`${data.total_completed} / 66 books (${pct}%)`;
      if(bar)bar.style.width=`${pct}%`;
      if(ot)ot.textContent=String(data.ot_completed);
      if(nt)nt.textContent=String(data.nt_completed);
      if(navigator.serviceWorker&&navigator.serviceWorker.controller){
        navigator.serviceWorker.controller.postMessage('CLEAR_PAGE_CACHE');
      }
    }
  }catch(e){}finally{
    btn.disabled=false;
  }
}
let _qaKindsMap=null;
function getQuickAddKinds(){
  if(_qaKindsMap)return _qaKindsMap;
  const el=document.getElementById('quickAddKindsData');
  try{_qaKindsMap=JSON.parse(el?el.textContent:'{}');}catch(e){_qaKindsMap={};}
  return _qaKindsMap;
}
function updateQuickAddFields(){
  const catEl=document.getElementById('qaCategory');
  const form=document.getElementById('quickAddForm');
  const kindEl=document.getElementById('qaKind');
  if(!catEl||!form||!kindEl)return;
  const cat=catEl.value||'Prayer';
  form.action='/add/'+encodeURIComponent(cat);
  const kinds=getQuickAddKinds()[cat]||[cat];
  kindEl.replaceChildren(...kinds.map(k=>{const o=document.createElement('option');o.value=k;o.textContent=k;return o;}));

  const show=(id,vis,reqInputId,req)=>{
    const w=document.getElementById(id);
    if(w)w.hidden=!vis;
    if(reqInputId){
      const inp=document.getElementById(reqInputId);
      if(inp){inp.required=Boolean(vis&&req);if(!vis)inp.value='';}
    }
  };
  show('qaAmountWrap',cat==='Finance','qaAmount',true);
  show('qaHoursWrap',cat==='Prayer','qaHours',true);
  show('qaFastingWrap',cat==='Fasting','qaDuration',true);
  show('qaChaptersWrap',cat==='Bible'||cat==='Books','qaChapters',cat==='Bible');
  show('qaTitleWrap',['Verses','Messages','Books','Gratitude','Trips'].includes(cat),'qaTitle',true);
  show('qaPersonWrap',cat==='Ministry'||cat==='Finance','qaPerson',false);
  show('qaBuildingWrap',cat==='Ministry'||cat==='Trips','qaBuilding',false);
  show('qaDescWrap',['Prayer','Fasting','Bible','Trips'].includes(cat),'qaDesc',false);
  show('qaNotesWrap',cat!=='Finance'&&cat!=='Ministry','qaNotes',cat==='Verses');
  show('qaLearningsWrap',['Trips','Messages','Books'].includes(cat),'qaLearnings',false);

  const statusWrap=document.getElementById('qaStatusWrap');
  const statusEl=document.getElementById('qaStatus');
  const statusLbl=document.getElementById('qaStatusLabel');
  if(statusWrap&&statusEl){
    if(cat==='Prayer'){
      statusWrap.hidden=false;
      if(statusLbl)statusLbl.textContent='Prayer status';
      statusEl.replaceChildren(...[['','General prayer'],['praying','Praying (ongoing request)'],['answered','Answered']].map(([v,t])=>{const o=document.createElement('option');o.value=v;o.textContent=t;return o;}));
    }else if(cat==='Books'){
      statusWrap.hidden=false;
      if(statusLbl)statusLbl.textContent='Reading status';
      statusEl.replaceChildren(...[['reading','Currently reading'],['finished','Finished']].map(([v,t])=>{const o=document.createElement('option');o.value=v;o.textContent=t;return o;}));
    }else{
      statusWrap.hidden=true;
      statusEl.replaceChildren();
    }
  }

  const titleLbl=document.getElementById('qaTitleLabel');
  const titleInp=document.getElementById('qaTitle');
  const bldLbl=document.getElementById('qaBuildingLabel');
  const notesLbl=document.getElementById('qaNotesLabel');
  if(titleLbl&&titleInp){
    const map={
      Verses:['Scripture reference','e.g. Psalm 119:11'],
      Messages:['Message title','Message title'],
      Books:['Book title','Book title'],
      Gratitude:['What are you grateful for?','e.g. Answered prayer, peace today'],
      Trips:['Trip / event name','e.g. Cape Town Conference'],
    };
    const pair=map[cat]||['Title',''];
    titleLbl.textContent=pair[0];
    titleInp.placeholder=pair[1];
  }
  if(bldLbl)bldLbl.textContent=cat==='Trips'?'Destination / place':'Building / details';
  if(notesLbl)notesLbl.textContent=cat==='Verses'?'Verse text':(cat==='Gratitude'?'Notes / testimony':'Notes');
}
function openQuickAdd(defaultCat){
  const modal=document.getElementById('quickAddModal');
  const catEl=document.getElementById('qaCategory');
  const dateEl=document.getElementById('qaDate');
  if(!modal)return;
  if(dateEl&&!dateEl.value)dateEl.value=new Date().toISOString().slice(0,10);
  if(catEl&&defaultCat)catEl.value=defaultCat;
  updateQuickAddFields();
  modal.hidden=false;
  document.body.style.overflow='hidden';
}
function closeQuickAdd(){
  const modal=document.getElementById('quickAddModal');
  if(!modal||modal.hidden)return;
  modal.hidden=true;
  document.body.style.overflow='';
}
let verseDeckCards=[];
let verseDeckIndex=0;
let verseDeckHintOn=false;
function renderVerseDeckCard(){
  if(!verseDeckCards.length)return;
  const card=verseDeckCards[verseDeckIndex];
  const counter=document.getElementById('deckCounter');
  const ref=document.getElementById('deckCardRef');
  const body=document.getElementById('deckCardBody');
  const btn=document.getElementById('deckRevealBtn');
  const hbtn=document.getElementById('deckHintBtn');
  verseDeckHintOn=false;
  if(counter)counter.textContent=`CARD ${verseDeckIndex+1} OF ${verseDeckCards.length} · ${card.translation||'KJV'} · ${card.date||''}`;
  if(ref)ref.textContent=card.reference||'Verse';
  if(body){body.textContent=card.text||'';body.classList.add('verse-blurred');}
  if(btn)btn.textContent='Reveal verse';
  if(hbtn)hbtn.textContent='First-letter hint';
}
function toggleDeckHint(){
  if(!verseDeckCards.length)return;
  const card=verseDeckCards[verseDeckIndex];
  const body=document.getElementById('deckCardBody');
  const btn=document.getElementById('deckRevealBtn');
  const hbtn=document.getElementById('deckHintBtn');
  if(!body||!hbtn)return;
  verseDeckHintOn=!verseDeckHintOn;
  if(verseDeckHintOn){
    body.textContent=makeFirstLetterHint(card.text||'');
    body.classList.remove('verse-blurred');
    hbtn.textContent='Hide hint';
    if(btn)btn.textContent='Reveal verse';
  }else{
    body.textContent=card.text||'';
    body.classList.add('verse-blurred');
    hbtn.textContent='First-letter hint';
    if(btn)btn.textContent='Reveal verse';
  }
}
function openVerseDeck(){
  const modal=document.getElementById('verseDeckModal');
  const dataEl=document.getElementById('verseDeckData');
  if(!modal||!dataEl)return;
  try{verseDeckCards=JSON.parse(dataEl.textContent||'[]');}catch(e){verseDeckCards=[];}
  if(!verseDeckCards.length)return;
  verseDeckIndex=0;
  renderVerseDeckCard();
  modal.hidden=false;
  document.body.style.overflow='hidden';
}
function closeVerseDeck(){
  const modal=document.getElementById('verseDeckModal');
  if(!modal||modal.hidden)return;
  modal.hidden=true;
  document.body.style.overflow='';
}
function stepVerseDeck(delta){
  if(!verseDeckCards.length)return;
  verseDeckIndex=(verseDeckIndex+delta+verseDeckCards.length)%verseDeckCards.length;
  renderVerseDeckCard();
}
function shuffleVerseDeck(){
  for(let i=verseDeckCards.length-1;i>0;i--){
    const j=Math.floor(Math.random()*(i+1));
    [verseDeckCards[i],verseDeckCards[j]]=[verseDeckCards[j],verseDeckCards[i]];
  }
  verseDeckIndex=0;
  renderVerseDeckCard();
}
function toggleDeckReveal(){
  const body=document.getElementById('deckCardBody');
  const btn=document.getElementById('deckRevealBtn');
  const hbtn=document.getElementById('deckHintBtn');
  if(!body||!btn)return;
  const card=verseDeckCards[verseDeckIndex];
  if(verseDeckHintOn&&card){
    verseDeckHintOn=false;
    body.textContent=card.text||'';
    body.classList.remove('verse-blurred');
    btn.textContent='Hide text';
    if(hbtn)hbtn.textContent='First-letter hint';
    return;
  }
  const hidden=body.classList.toggle('verse-blurred');
  btn.textContent=hidden?'Reveal verse':'Hide text';
}
function handleAuthSubmit(form){
  const btn=form&&form.querySelector('.auth-submit-btn');
  const status=document.getElementById('authStatus');
  if(btn){
    btn.disabled=true;
    btn.classList.add('is-loading');
    const txt=btn.getAttribute('data-loading-text');
    if(txt)btn.textContent=txt;
  }
  if(status)status.hidden=false;
}
let introTimer=null;
function dismissIntro(){
  const splash=document.getElementById('introSplash');
  if(introTimer){clearTimeout(introTimer);introTimer=null;}
  try{sessionStorage.setItem('faithtrack-entered','1');}catch(e){}
  if(!splash)return;
  splash.classList.add('is-leaving');
  window.setTimeout(()=>{
    document.documentElement.classList.add('intro-done');
    splash.classList.remove('is-leaving');
  },480);
}
function startIntroTimer(){
  if(introTimer)clearTimeout(introTimer);
  const splash=document.getElementById('introSplash');
  if(!splash||document.documentElement.classList.contains('intro-done'))return;
  try{sessionStorage.setItem('faithtrack-entered','1');}catch(e){}
  introTimer=window.setTimeout(dismissIntro,3200);
}
startIntroTimer();

document.addEventListener('keydown',e=>{
  if(e.key==='Escape'){
    closeSidebar();
    closeNotesModal();
    closeEditModal();
    closeQuickAdd();
    closeVerseDeck();
    dismissIntro();
  }
});
document.querySelectorAll('.sidebar a').forEach(a=>a.addEventListener('click',closeSidebar));
(function initNavGroups(){
  const groups=document.querySelectorAll('.side-group[data-nav-group]');
  if(!groups.length)return;
  let saved=null;
  try{saved=JSON.parse(localStorage.getItem('faithtrack-nav-groups')||'null');}catch(e){}
  groups.forEach(det=>{
    const key=det.getAttribute('data-nav-group');
    const hasActive=Boolean(det.querySelector('a.is-active'));
    if(hasActive){
      det.open=true;
    }else if(saved&&typeof saved[key]==='boolean'){
      det.open=saved[key];
    }
    det.addEventListener('toggle',()=>{
      const state={};
      groups.forEach(g=>{state[g.getAttribute('data-nav-group')]=g.open;});
      try{localStorage.setItem('faithtrack-nav-groups',JSON.stringify(state));}catch(e){}
    });
  });
})();
const dateInput=document.getElementById('entryDate');
if(dateInput&&!dateInput.value)dateInput.value=new Date().toISOString().slice(0,10);

function startNavProgress(){
  const bar=document.getElementById('navProgress');
  if(bar)bar.classList.add('is-active');
}
window.addEventListener('pageshow',()=>{
  const bar=document.getElementById('navProgress');
  if(bar)bar.classList.remove('is-active');
});

// Prefetch internal navigation links on hover / touchstart to warm the Service Worker cache
const _prefetchedUrls=new Set();
function prefetchLink(a){
  if(!a||!a.href)return;
  try{
    const u=new URL(a.href,location.origin);
    if(u.origin!==location.origin)return;
    if(u.pathname.startsWith('/logout')||u.pathname.startsWith('/settings/export'))return;
    const key=u.pathname+u.search;
    if(_prefetchedUrls.has(key))return;
    _prefetchedUrls.add(key);
    fetch(key,{credentials:'same-origin',headers:{'Accept':'text/html'}}).catch(()=>{});
  }catch(e){}
}
document.querySelectorAll('.sidebar a, .stat-card, .settings-tab, .footer-links a, .topbar-targets-btn, .overview-target-card').forEach(a=>{
  a.addEventListener('pointerenter',()=>prefetchLink(a),{passive:true});
  a.addEventListener('touchstart',()=>prefetchLink(a),{passive:true});
  a.addEventListener('click',e=>{
    if(e.defaultPrevented||e.metaKey||e.ctrlKey||e.shiftKey)return;
    if(a.getAttribute('href')&&!a.getAttribute('href').startsWith('#'))startNavProgress();
  });
});

// Instant visual feedback on all POST forms + optimistic fade-out on record deletion
document.querySelectorAll('form[method="post"]').forEach(form=>{
  form.addEventListener('submit',e=>{
    if(e.defaultPrevented)return;
    if(navigator.serviceWorker&&navigator.serviceWorker.controller){
      navigator.serviceWorker.controller.postMessage('CLEAR_PAGE_CACHE');
    }
    startNavProgress();
    const rec=form.closest('.record');
    if(rec&&form.querySelector('.delete-btn')){
      rec.classList.add('is-deleting');
    }
    const submitBtn=form.querySelector('button[type="submit"], button:not([type])');
    if(submitBtn&&!submitBtn.classList.contains('delete-btn')&&!submitBtn.classList.contains('chip-remove')){
      submitBtn.classList.add('is-loading');
    }
  });
});

if('serviceWorker' in navigator){
  window.addEventListener('load',()=>{
    navigator.serviceWorker.register('/sw.js').catch(()=>{});
  });
}
