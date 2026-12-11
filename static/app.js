const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fields = {transaction_id:'Transaction ID',transaction_date:'Transaction date',ifsc:'IFSC',currency:'Currency',amount:'Amount'};
let currentRecords = [], selected = null;
async function api(url, options) {
  const response = await fetch(url, options); const data = await response.json();
  if (!response.ok) throw Error(data.error || 'Request failed'); return data;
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
  const [analytics, records]=await Promise.all([api('/api/analytics'),api('/api/records?status='+$('filter').value)]);renderAnalytics(analytics);currentRecords=records;
  $('records').innerHTML=records.map(r=>`<tr><td>${esc(r.current.transaction_id||'Missing')}</td><td>${esc(r.file_name)} · ${r.row_number}</td><td>${esc(r.current.ifsc)}</td><td>${esc(r.current.currency)}</td><td class="issue">${esc(Object.keys(r.errors).map(k=>fields[k]||'Row structure').join(', ')||'—')}</td><td><span class="pill ${r.status}">${esc(r.status)}</span></td><td><button class="link" data-record="${r.id}">${r.status==='pending'?'Review →':'View →'}</button></td></tr>`).join('')||'<tr><td colspan="7" class="empty">No matching records</td></tr>';
}
function openReview(r) {
  selected=r;$('reviewTitle').textContent=r.current.transaction_id||'Missing transaction ID';$('reviewSource').textContent=`${r.file_name} · CSV row ${r.row_number} · ${r.status}`;
  $('reviewBody').innerHTML=(r.errors._row?`<p class="issue">${esc(r.errors._row)}</p>`:'')+Object.entries(fields).map(([key,label])=>`<div class="field"><label for="f-${key}">${label}</label><input id="f-${key}" value="${esc(r.current[key])}" class="${r.errors[key]?'invalid':''}" ${r.status!=='pending'?'readonly':''}><div class="original">Original: ${esc(r.original[key]??'(missing)')}</div>${r.errors[key]?`<small>${esc(r.errors[key])}</small>`:''}<div class="suggestions">${(r.suggestions[key]||[]).map(s=>`<button type="button" data-field="${key}" data-value="${esc(s.value)}">${esc(s.value)} · ${s.score}% match</button>`).join('')}</div></div>`).join('')+`<details class="audit"><summary>Original CSV record</summary><pre>${esc(JSON.stringify(r.original,null,2))}</pre></details><div id="audit" class="audit">Loading audit history…</div>`;
  $('submit').hidden=r.status!=='pending';notify('',false,'reviewNotice');if(!$('review').open)$('review').showModal();
  api('/api/audit/'+r.id).then(rows=>{if(selected?.id!==r.id)return;$('audit').innerHTML='<strong>Audit history</strong>'+ (rows.length?rows.map(a=>`<p>${esc(a.created_at)} · ${esc(a.actor)} · ${esc(a.action)}</p>`).join(''):'<p>No resubmissions yet.</p>');}).catch(e=>{$('audit').textContent=e.message;});
}
$('records').addEventListener('click',e=>{const id=e.target.dataset.record;if(id)openReview(currentRecords.find(r=>r.id===Number(id)));});
$('reviewBody').addEventListener('click',e=>{if(e.target.dataset.field)$('f-'+e.target.dataset.field).value=e.target.dataset.value;});
$('close').onclick=$('cancel').onclick=()=>$('review').close();
$('filter').onchange=()=>load().catch(e=>notify(e.message,true));
$('submit').onclick=async()=>{const id=selected.id,version=selected.version;const data=Object.fromEntries(Object.keys(fields).map(k=>[k,$('f-'+k).value]));$('submit').disabled=true;try{const result=await api('/api/resolve/'+id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data,version})});if(result.status==='resolved'){$('review').close();notify('Record validated, resolved and inserted successfully.');await load();}else{await load();const updated=currentRecords.find(r=>r.id===id);if(updated)openReview(updated);notify('Validation failed. Review the remaining issues.',true,'reviewNotice');}}catch(e){notify(e.message,true,'reviewNotice');}finally{$('submit').disabled=false;}};
$('upload').onchange=async e=>{const f=e.target.files[0];if(!f)return;try{const r=await api('/api/ingest',{method:'POST',headers:{'Content-Type':'text/csv','X-Filename':f.name.replace(/[^\x20-\x7E]/g,'_')},body:f});notify(r.duplicate?'This file was already imported.':`Imported ${f.name}: ${r.accepted} accepted, ${r.pending} pending review.`);await load();}catch(e){notify(e.message,true);}finally{e.target.value='';}};
document.querySelectorAll('.nav').forEach(b=>b.onclick=()=>{document.querySelectorAll('.nav').forEach(n=>n.classList.toggle('active',n===b));$(b.dataset.target).scrollIntoView({behavior:'smooth'});});
load().catch(e=>notify(e.message,true));
