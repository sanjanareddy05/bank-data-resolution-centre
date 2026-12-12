const $ = id => document.getElementById(id);
const logout = document.createElement('button'); logout.textContent='Log out'; logout.className='secondary'; logout.onclick=()=>{localStorage.removeItem('bankAuth'); location.reload();}; document.querySelector('header')?.append(logout);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fields = {transaction_id:'Transaction ID',transaction_date:'Transaction date',ifsc:'IFSC',currency:'Currency',amount:'Amount'};
let currentRecords = [], selected = null;
let loginPromise = null;
function setDashboardVisible(visible) { document.querySelector('aside').style.visibility=visible?'visible':'hidden'; document.querySelector('main').style.visibility=visible?'visible':'hidden'; }
setDashboardVisible(false);
function login(message='') {
  if (loginPromise) return loginPromise;
  const existing=localStorage.getItem('bankAuth');
  if(existing && !message) {
    loginPromise=fetch('/api/analytics',{headers:{Authorization:'Basic '+existing},cache:'no-store'}).then(response=>{if(!response.ok) throw new Error('stale'); setDashboardVisible(true); loginPromise=null; return existing;}).catch(()=>{localStorage.removeItem('bankAuth'); loginPromise=null; return login('Your session expired. Sign in again.');});
    return loginPromise;
  }
  loginPromise = new Promise(resolve => {
    let box = $('loginBox');
    if (!box) { box=document.createElement('div'); box.id='loginBox'; box.innerHTML='<form id="loginForm"><h2>Sign in</h2><input id="loginUser" autocomplete="username" placeholder="Username" required><input id="loginPass" type="password" autocomplete="current-password" placeholder="Password" required><button class="primary">Sign in</button><p id="loginError" class="error"></p></form>'; box.style='position:fixed;inset:0;display:grid;place-items:center;background:#102b3680;z-index:10'; box.firstElementChild.style='background:white;padding:28px;border-radius:12px;display:grid;gap:12px;min-width:280px'; document.body.append(box); }
    box.hidden=false; box.style.display='grid'; const form=$('loginForm'); const error=$('loginError'); error.textContent=message;
    form.onsubmit=async e=>{e.preventDefault(); const value=btoa($('loginUser').value+':'+$('loginPass').value); const button=form.querySelector('button'); button.disabled=true; error.textContent='Signing in…';
      try { const response=await fetch('/api/analytics',{headers:{Authorization:'Basic '+value},cache:'no-store'}); if(!response.ok) throw new Error(response.status===403?'This account cannot access the dashboard.':'Invalid username or password.');
        localStorage.setItem('bankAuth',value); box.hidden=true; box.style.display='none'; setDashboardVisible(true); loginPromise=null; resolve(value);
      } catch(err) { localStorage.removeItem('bankAuth'); error.textContent=err.message; button.disabled=false; }
    };
    $('loginUser').focus();
  });
  return loginPromise;
}
async function api(url, options={}, retried=false) {
  if(!localStorage.getItem('bankAuth')) await login();
  const headers=Object.assign({}, options.headers); const token=localStorage.getItem('bankAuth');
  if(token) headers.Authorization='Basic '+token;
  const response=await fetch(url,Object.assign({},options,{headers}));
  let data={}; try { data=await response.json(); } catch (_) {}
  if(response.status===401 && !retried){ localStorage.removeItem('bankAuth'); await login('Your session expired. Sign in again.'); return api(url,options,true); }
  if(response.status===401 && retried){ localStorage.removeItem('bankAuth'); setDashboardVisible(false); await login('Your session expired. Sign in again.'); throw Error(data.error || 'Authentication failed'); }
  if(response.status===403) throw Error(data.error || 'You do not have permission for this action');
  if(!response.ok) throw Error(data.error || 'Request failed'); return data;
}
function notify(text, error=false, id='notice') {const el=$(id);el.hidden=!text;el.textContent=text;el.classList.toggle('error',error);}
function renderAnalytics(a) {
  const c=a.counts, anomalies=c.pending+c.resolved;
  const cards=[['Records ingested',a.total,'Across all imported files'],['Accepted on ingestion',c.accepted,'Passed all validation rules'],['Pending review',c.pending,'Require human correction'],['Resolved',c.resolved,anomalies?Math.round(c.resolved/anomalies*100)+'% of rejected rows resolved':'No rejected rows']];
  $('metrics').innerHTML=cards.map(([label,n,sub])=>`<div class="metric"><label>${label}</label><strong>${n}</strong><small>${sub}</small></div>`).join('');
  const causes=Object.entries(a.causes).sort((x,y)=>y[1]-x[1]);const max=Math.max(1,...causes.map(x=>x[1]));
  $('causes').innerHTML=causes.map(([k,n])=>`<div class="barline"><span>${esc(fields[k]||'Row structure')}</span><div class="track"><div class="fill" style="width:${n/max*100}%"></div></div><strong>${n}</strong></div>`).join('')||'<div class="empty">No anomalies yet</div>';
  const trend=a.trend.slice(-14);const peak=Math.max(1,...trend.map(x=>x.anomalies));
  $('trend').innerHTML=trend.length?`<div class="trendchart">${trend.map(t=>`<div class="trenditem" title="${esc(t.day)}: ${t.anomalies} rejected of ${t.total}"><strong>${t.anomalies}</strong><div class="trendbar" style="height:${t.anomalies/peak*70}%"></div><small>${esc(t.day.slice(5))}</small></div>`).join('')}</div>`:'<div class="empty">Import a CSV to see trends</div>';
  $('filesbody').innerHTML=a.files.map(f=>`<tr><td>${esc(f.name)}</td><td>${f.row_count}</td><td>${f.anomalies}</td><td>${f.pending}</td><td>${f.row_count?(f.anomalies/f.row_count*100).toFixed(1):'0.0'}%</td></tr>`).join('')||'<tr><td colspan="5" class="empty">No files imported</td></tr>';
}
async function load() {
  const [analytics, records]=await Promise.all([api('/api/analytics'),api('/api/records?status='+$('filter').value+'&limit=100&offset='+(window.recordOffset||0))]);renderAnalytics(analytics);currentRecords=records;
  $('records').innerHTML=records.map(r=>`<tr><td>${esc(r.current.transaction_id||'Missing')}</td><td>${esc(r.file_name)} · ${r.row_number}</td><td>${esc(r.current.ifsc)}</td><td>${esc(r.current.currency)}</td><td class="issue">${esc(Object.keys(r.errors).map(k=>fields[k]||'Row structure').join(', ')||'—')}</td><td><span class="pill ${r.status}">${esc(r.status)}</span></td><td><button class="link" data-record="${r.id}">${r.status==='pending'?'Review →':'View →'}</button></td></tr>`).join('')||'<tr><td colspan="7" class="empty">No matching records</td></tr>';
}
function openReview(r) {
  selected=r;$('reviewTitle').textContent=r.current.transaction_id||'Missing transaction ID';$('reviewSource').textContent=`${r.file_name} · CSV row ${r.row_number} · ${r.status}`;
  $('reviewBody').innerHTML=(r.errors._row?`<p class="issue">${esc(r.errors._row)}</p>`:'')+Object.entries(fields).map(([key,label])=>`<div class="field"><label for="f-${key}">${label}</label><input id="f-${key}" value="${esc(r.current[key])}" class="${r.errors[key]?'invalid':''}" ${r.status!=='pending'?'readonly':''}><div class="original">Original: ${esc(r.original[key]??'(missing)')}</div>${r.errors[key]?`<small>${esc(r.errors[key])}</small>`:''}<div class="suggestions">${(r.suggestions[key]||[]).map(s=>`<button type="button" data-field="${key}" data-value="${esc(s.value)}">${esc(s.value)} · ${s.score}% match</button>`).join('')}</div></div>`).join('')+`<details class="audit"><summary>Original CSV record</summary><pre>${esc(JSON.stringify(r.original,null,2))}</pre></details><div id="audit" class="audit">Loading audit history…</div>`;
  $('submit').hidden=r.status!=='pending';$('submit').textContent=r.approval_status==='pending'?'Approve proposal':'Validate & resubmit';notify('',false,'reviewNotice');if(!$('review').open)$('review').showModal();
  api('/api/audit/'+r.id).then(rows=>{if(selected?.id!==r.id)return;$('audit').innerHTML='<strong>Audit history</strong>'+ (rows.length?rows.map(a=>`<p>${esc(a.created_at)} · ${esc(a.actor)} · ${esc(a.action)}</p>`).join(''):'<p>No resubmissions yet.</p>');}).catch(e=>{$('audit').textContent=e.message;});
}
$('records').addEventListener('click',e=>{const id=e.target.dataset.record;if(id)openReview(currentRecords.find(r=>r.id===Number(id)));});
$('reviewBody').addEventListener('click',e=>{if(e.target.dataset.field)$('f-'+e.target.dataset.field).value=e.target.dataset.value;});
$('close').onclick=$('cancel').onclick=()=>$('review').close();
$('filter').onchange=()=>load().catch(e=>notify(e.message,true));
$('submit').onclick=async()=>{const id=selected.id,version=selected.version;$('submit').disabled=true;try{let result;if(selected.approval_status==='pending')result=await api('/api/approve/'+id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({version})});else{const data=Object.fromEntries(Object.keys(fields).map(k=>[k,$('f-'+k).value]));result=await api('/api/resolve/'+id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data,version})});}await load();$('review').close();notify(result.status==='resolved'?'Record approved and inserted.':'Proposal submitted for independent approval.');}catch(e){notify(e.message,true,'reviewNotice');}finally{$('submit').disabled=false;}};
$('upload').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{const r=await api('/api/ingest',{method:'POST',headers:{'Content-Type':'text/csv','X-Filename':f.name.replace(/[^\x20-\x7E]/g,'_')},body:f});notify(r.duplicate?'This file was already imported.':`Imported ${f.name}: ${r.accepted} accepted, ${r.pending} pending review.`);await load();}catch(e){notify(e.message,true);}finally{e.target.value='';}};
document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>{document.querySelectorAll('.nav').forEach(n=>n.classList.toggle('active',n===b));$(b.dataset.target).scrollIntoView({behavior:'smooth'});});
login().then(()=>load()).catch(e=>notify(e.message,true));
