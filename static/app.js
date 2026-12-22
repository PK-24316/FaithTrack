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
  const applyOptimistic=()=>{
    btn.classList.toggle('is-done');
    const allBtns=document.querySelectorAll('.bible-book-pill');
    const doneTotal=document.querySelectorAll('.bible-book-pill.is-done').length;
    const testaments=document.querySelectorAll('.bible-testament');
    const otDone=testaments[0]?testaments[0].querySelectorAll('.bible-book-pill.is-done').length:0;
    const ntDone=testaments[1]?testaments[1].querySelectorAll('.bible-book-pill.is-done').length:0;
    const pct=Math.round((doneTotal/66)*100);
    const badge=document.getElementById('bibleTotalBadge');
    const bar=document.getElementById('bibleBooksBar');
    const ot=document.getElementById('otCount');
    const nt=document.getElementById('ntCount');
    if(badge&&allBtns.length)badge.textContent=`${doneTotal} / 66 books (${pct}%)`;
    if(bar)bar.style.width=`${pct}%`;
    if(ot)ot.textContent=String(otDone);
    if(nt)nt.textContent=String(ntDone);
  };
  if(!navigator.onLine){
    applyOptimistic();
    enqueueOfflineOp({type:'json',url:'/bible/toggle-book',payload:{book},label:`Bible book: ${book}`});
    showOfflineToast(`Saved "${book}" offline — will sync when online.`);
    return;
  }
  btn.disabled=true;
  try{
    const res=await fetch('/bible/toggle-book',{
      method:'POST',
      credentials:'same-origin',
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
      refreshSwUrl('/Bible');
    }
  }catch(e){
    applyOptimistic();
    enqueueOfflineOp({type:'json',url:'/bible/toggle-book',payload:{book},label:`Bible book: ${book}`});
    showOfflineToast(`Saved "${book}" offline — will sync when online.`);
  }finally{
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

function switchSettingsTab(tab,e){
  const panels=document.querySelectorAll('[data-settings-panel]');
  if(!panels.length)return true;
  if(e){e.preventDefault();}
  panels.forEach(p=>{p.hidden=p.getAttribute('data-settings-panel')!==tab;});
  document.querySelectorAll('[data-settings-tab]').forEach(a=>{
    a.classList.toggle('active',a.getAttribute('data-settings-tab')===tab);
  });
  try{
    const u=new URL(location.href);
    u.searchParams.set('tab',tab);
    history.replaceState(null,'',u.pathname+u.search);
  }catch(err){}
  return false;
}
(function syncInitialSettingsTab(){
  const panels=document.querySelectorAll('[data-settings-panel]');
  if(!panels.length)return;
  try{
    const tab=new URLSearchParams(location.search).get('tab');
    if(tab&&['profile','appearance','preferences','data'].includes(tab)){
      switchSettingsTab(tab);
    }
  }catch(e){}
})();

// Instant local navigation feedback (no network prefetch on hover)
document.querySelectorAll('.sidebar a, .stat-card, .footer-links a, .topbar-targets-btn, .overview-target-card').forEach(a=>{
  a.addEventListener('click',e=>{
    if(e.defaultPrevented||e.metaKey||e.ctrlKey||e.shiftKey)return;
    if(a.getAttribute('href')&&!a.getAttribute('href').startsWith('#'))startNavProgress();
  });
});

// Offline-first engine: background route warming, offline write queue, and auto-sync
const OFFLINE_QUEUE_KEY='faithtrack-offline-queue';
const CORE_APP_ROUTES=[
  '/','/Finance','/Prayer','/Fasting','/Bible','/Verses',
  '/Ministry','/Messages','/Books','/Gratitude','/Trips',
  '/targets','/targets?scope=year','/actions','/review','/insights','/averages','/search','/settings'
];
let _toastTimer=null;
let _flushingQueue=false;

function getOfflineQueue(){
  try{
    const raw=JSON.parse(localStorage.getItem(OFFLINE_QUEUE_KEY)||'[]');
    return Array.isArray(raw)?raw:[];
  }catch(e){return [];}
}
function saveOfflineQueue(list){
  try{localStorage.setItem(OFFLINE_QUEUE_KEY,JSON.stringify(list));}catch(e){}
  updateNetStatusUI();
}
function enqueueOfflineOp(op){
  const q=getOfflineQueue();
  q.push(Object.assign({id:Date.now()+'-'+Math.random().toString(36).slice(2,7),createdAt:new Date().toISOString()},op));
  saveOfflineQueue(q);
}
function showOfflineToast(msg){
  const el=document.getElementById('offlineToast');
  if(!el)return;
  el.textContent=msg;
  el.hidden=false;
  if(_toastTimer)clearTimeout(_toastTimer);
  _toastTimer=window.setTimeout(()=>{el.hidden=true;},3600);
}
function updateNetStatusUI(mode){
  const pill=document.getElementById('netStatusPill');
  if(!pill)return;
  const count=getOfflineQueue().length;
  pill.classList.remove('is-offline','is-syncing','is-synced');
  if(mode==='syncing'){
    pill.textContent=`↻ Syncing ${count||''}…`.trim();
    pill.classList.add('is-syncing');
    pill.hidden=false;
    return;
  }
  if(mode==='synced'){
    pill.textContent='✓ Synced';
    pill.classList.add('is-synced');
    pill.hidden=false;
    window.setTimeout(()=>updateNetStatusUI(),2800);
    return;
  }
  if(!navigator.onLine){
    pill.textContent=count?`● Offline · ${count} queued`:'● Offline';
    pill.classList.add('is-offline');
    pill.hidden=false;
  }else if(count>0){
    pill.textContent=`↻ Sync ${count} pending`;
    pill.classList.add('is-syncing');
    pill.hidden=false;
  }else{
    pill.hidden=true;
  }
}
function refreshSwUrl(url){
  if(navigator.serviceWorker&&navigator.serviceWorker.controller){
    navigator.serviceWorker.controller.postMessage({type:'REFRESH_URL',url});
  }
}
const CACHE_WARMED_KEY='faithtrack-cache-warmed-v12';
function warmAllAppRoutes(force){
  if(!navigator.onLine)return;
  if(!document.getElementById('site-sidebar'))return;
  try{
    if(!force&&localStorage.getItem(CACHE_WARMED_KEY)==='1')return;
    localStorage.setItem(CACHE_WARMED_KEY,'1');
  }catch(e){}
  const send=(sw)=>{
    if(sw)sw.postMessage({type:'WARM_ROUTES',urls:CORE_APP_ROUTES});
  };
  if(navigator.serviceWorker){
    if(navigator.serviceWorker.controller){
      send(navigator.serviceWorker.controller);
    }else{
      navigator.serviceWorker.ready.then(reg=>send(reg.active)).catch(()=>{});
    }
  }
}
async function manualSyncAndRefresh(){
  if(!navigator.onLine){
    showOfflineToast('You are offline — connect to the internet to sync.');
    return;
  }
  const btn=document.getElementById('manualSyncBtn');
  if(btn)btn.classList.add('is-loading');
  try{
    await flushOfflineQueue(true);
    warmAllAppRoutes(true);
    showOfflineToast('✓ Synced latest data & refreshed offline cache.');
    const u=new URL(location.href);
    u.searchParams.set('_sync','1');
    window.setTimeout(()=>location.replace(u.toString()),450);
  }finally{
    if(btn)btn.classList.remove('is-loading');
  }
}
async function flushOfflineQueue(manual){
  if(_flushingQueue)return;
  const queue=getOfflineQueue();
  if(!queue.length){
    updateNetStatusUI();
    return;
  }
  if(!navigator.onLine){
    updateNetStatusUI();
    if(manual)showOfflineToast('Still offline — your changes are safely queued.');
    return;
  }
  _flushingQueue=true;
  updateNetStatusUI('syncing');
  try{
    const ping=await fetch('/api/ping',{cache:'no-store',credentials:'same-origin'});
    if(!ping.ok)throw new Error('offline');
  }catch(e){
    _flushingQueue=false;
    updateNetStatusUI();
    if(manual)showOfflineToast('Server unreachable — changes remain queued.');
    return;
  }
  let synced=0;
  const remaining=[];
  for(let i=0;i<queue.length;i++){
    const op=queue[i];
    try{
      let res;
      if(op.type==='json'){
        res=await fetch(op.url,{
          method:'POST',
          credentials:'same-origin',
          headers:{'Content-Type':'application/json','X-Requested-With':'fetch'},
          body:JSON.stringify(op.payload||{}),
        });
      }else{
        const params=new URLSearchParams();
        (op.fields||[]).forEach(([k,v])=>params.append(k,v));
        res=await fetch(op.url,{
          method:'POST',
          credentials:'same-origin',
          headers:{'Content-Type':'application/x-www-form-urlencoded'},
          body:params.toString(),
        });
      }
      if(res&&(res.ok||res.status<500)){
        synced++;
      }else{
        remaining.push(op);
      }
    }catch(err){
      remaining.push(...queue.slice(i));
      break;
    }
  }
  saveOfflineQueue(remaining);
  _flushingQueue=false;
  if(synced>0){
    updateNetStatusUI('synced');
    showOfflineToast(`✓ Synced ${synced} offline ${synced===1?'change':'changes'} to FaithTrack.`);
    warmAllAppRoutes(true);
    if(!remaining.length&&document.querySelector('.record.is-queued')){
      window.setTimeout(()=>location.reload(),900);
    }
  }else{
    updateNetStatusUI();
  }
}
function appendOptimisticRecord(form,entries){
  const list=document.getElementById('recordList');
  if(!list)return;
  const map=Object.fromEntries(entries);
  const title=map.title||map.person||map.description||map.kind||'New record';
  const recDate=map.date||new Date().toISOString().slice(0,10);
  const dObj=new Date(recDate+'T00:00:00');
  const day=isNaN(dObj)?'--':String(dObj.getDate()).padStart(2,'0');
  const mon=isNaN(dObj)?'':dObj.toLocaleString('en',{month:'short'});
  const art=document.createElement('article');
  art.className='record is-queued';
  art.innerHTML=`<div class="record-date">${day}<small>${mon}</small></div><div class="record-info"><div class="record-title-row"><b></b><span class="status-pill status-praying">⏳ Queued offline</span></div><span></span></div>`;
  art.querySelector('b').textContent=title;
  art.querySelector('.record-info > span').textContent=`${recDate} · ${map.kind||'Entry'} · Will sync automatically when online`;
  list.prepend(art);
}

// Instant visual feedback on all POST forms + offline queueing when offline
document.querySelectorAll('form[method="post"]').forEach(form=>{
  form.addEventListener('submit',e=>{
    if(e.defaultPrevented)return;
    const actionUrl=new URL(form.getAttribute('action')||location.href,location.origin);
    const isFileForm=(form.getAttribute('enctype')||'').includes('multipart');
    const isAuthOrDanger=['/login','/register','/verify-email','/forgot-password','/settings/delete-account','/settings/reset-records'].some(p=>actionUrl.pathname.startsWith(p));

    if(!navigator.onLine&&!isFileForm&&!isAuthOrDanger){
      e.preventDefault();
      const fd=new FormData(form);
      const entries=[];
      fd.forEach((v,k)=>{if(typeof v==='string')entries.push([k,v]);});
      enqueueOfflineOp({type:'form',url:actionUrl.pathname+actionUrl.search,fields:entries});

      const rec=form.closest('.record');
      if(rec&&form.querySelector('.delete-btn')){
        rec.classList.add('is-deleting');
        window.setTimeout(()=>rec.remove(),220);
      }else if(actionUrl.pathname.includes('/toggle-implemented')){
        const btn=form.querySelector('button');
        const card=form.closest('.action-item-card, .learnings-preview');
        if(btn)btn.classList.toggle('is-done');
        if(card)card.classList.toggle('is-implemented');
      }else if(actionUrl.pathname.startsWith('/add/')){
        if(form.id==='quickAddForm')closeQuickAdd();
        else appendOptimisticRecord(form,entries);
        form.reset();
        const di=form.querySelector('input[type="date"]');
        if(di)di.value=new Date().toISOString().slice(0,10);
      }else if(form.id==='editRecordForm'){
        closeEditModal();
      }
      showOfflineToast('Saved offline — will sync automatically when you are back online.');
      return;
    }

    // Online submit: mark cache to refresh with new data after redirect
    try{localStorage.removeItem(CACHE_WARMED_KEY);}catch(err){}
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

window.addEventListener('online',()=>{
  updateNetStatusUI();
  flushOfflineQueue(false);
  warmAllAppRoutes(true);
});
window.addEventListener('offline',()=>{
  updateNetStatusUI();
  showOfflineToast('You are offline — navigation stays instant and new changes will sync later.');
});
updateNetStatusUI();

if('serviceWorker' in navigator){
  window.addEventListener('load',()=>{
    navigator.serviceWorker.register('/sw.js').then(()=>{
      flushOfflineQueue(false);
      window.setTimeout(()=>warmAllAppRoutes(false),800);
    }).catch(()=>{});
  });
}
