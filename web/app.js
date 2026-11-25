const $ = s => document.querySelector(s);
let page = 1, selected = null, selectedThread = null, totalPages = 1, pendingReplyAttempt = null;
const labels = {client:'Client',facture:'Facture','rendez-vous':'Rendez-vous',newsletter:'Newsletter','spam probable':'Spam probable',autre:'Autre',to_process:'À traiter',draft_ready:'Brouillon prêt',replied:'Répondu',ignored:'Ignoré'};

async function api(path, opts = {}) {
  const response = await fetch('/api' + path, opts);
  const data = await response.json();
  if (!response.ok) throw Error(data.error || 'Erreur API');
  return data;
}
function esc(value = '') {
  return String(value).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
}
function when(value) { return new Date(value).toLocaleString('fr-FR', {day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}); }
function localDay(date = new Date()) { return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`; }
$('#summary-date').value = localDay();

async function loadSummary() {
  const date = $('#summary-date').value || localDay();
  const params = new URLSearchParams({date, tz_offset:new Date().getTimezoneOffset()});
  const data = await api('/summary?' + params);
  $('#total-count').textContent = data.total;
  $('#pending-count').textContent = data.pending;
  $('#nav-count').textContent = data.pending;
  const formattedDate = new Date(date + 'T12:00:00').toLocaleDateString('fr-FR',{day:'numeric',month:'long',year:'numeric'});
  $('#summary-text').textContent = data.total ? `${data.total} messages reçus le ${formattedDate}, dont ${data.pending} à traiter. Voici les messages qui méritent votre attention en premier.` : `Aucun message reçu le ${formattedDate}.`;
  $('#priority-list').innerHTML = data.top.length ? data.top.map((message, index) => `<div class="priority-item"><span class="priority-num">0${index+1}</span><span class="priority-subject">${esc(message.subject)}</span><span class="priority-reason">${esc(message.reason || message.action || 'À vérifier')}</span></div>`).join('') : '<div class="priority-item">Rien à traiter pour cette date.</div>';
}
async function loadEmails() {
  const params = new URLSearchParams({page, limit:10,tz_offset:new Date().getTimezoneOffset()});
  for (const [key, id] of [['q','search'],['sender','sender-filter'],['date_from','date-from'],['date_to','date-to'],['category','category'],['status','status'],['priority','priority']]) if ($('#'+id).value) params.set(key, $('#'+id).value);
  const data = await api('/emails?' + params);
  totalPages = Math.max(1, Math.ceil(data.total / data.limit));
  $('#result-count').textContent = `${data.total} message${data.total===1?'':'s'}`;
  $('#page-label').textContent = `Page ${page} sur ${totalPages}`;
  $('#prev').disabled = page <= 1; $('#next').disabled = page >= totalPages;
  $('#emails').innerHTML = data.items.length ? data.items.map(message => `<tr data-id="${message.id}" data-thread="${esc(message.thread_id)}"><td><div class="sender"><span class="sender-icon">${esc(message.sender.slice(0,1).toUpperCase())}</span>${esc(message.sender.split('<')[0].trim())}</div></td><td><div class="subject">${esc(message.subject)}</div><div class="muted">${esc(message.summary)}</div></td><td><span class="pill ${message.category==='spam probable'?'spam':esc(message.category)}">${labels[message.category]||esc(message.category)}</span></td><td class="priority">${'●'.repeat(4-message.priority)}${'○'.repeat(message.priority-1)} <span class="muted">${message.priority===1?'Haute':message.priority===2?'Moyenne':'Basse'}</span></td><td>${when(message.received_at)}</td><td><span class="status ${esc(message.status)}">${labels[message.status]||esc(message.status)}</span></td></tr>`).join('') : '<tr><td colspan="6" class="empty">Aucun message ne correspond à ces filtres.</td></tr>';
  document.querySelectorAll('#emails tr[data-id]').forEach(row => row.onclick = () => openThread(row.dataset.id, row.dataset.thread));
}
function renderThread(data) {
  const events = [
    ...data.messages.map(message => ({kind:'message', at:message.received_at, value:message})),
    ...data.replies.map(reply => ({kind:'reply', at:reply.created_at, value:reply}))
  ].sort((a,b) => new Date(a.at) - new Date(b.at));
  $('#thread-content').innerHTML = events.map(event => event.kind === 'message'
    ? `<article class="message-card"><div class="message-top"><div><strong>${esc(event.value.sender)}</strong><div class="message-meta">Reçu · ${when(event.value.received_at)}</div></div><span>${esc(event.value.category)}</span></div><h3>${esc(event.value.subject)}</h3><p class="message-body">${esc(event.value.body)}</p></article>`
    : `<article class="message-card sent-reply"><div class="message-top"><strong>Votre réponse</strong><span>${esc(event.value.state)}</span></div><div class="message-meta">${when(event.value.created_at)}</div><p class="message-body">${esc(event.value.body)}</p></article>`).join('');
}
async function openThread(id, thread) {
  selected = id; selectedThread = thread;
  const data = await api('/threads/' + encodeURIComponent(thread));
  renderThread(data);
  const unresolvedSend = data.replies.some(reply => reply.state === 'sending' || reply.state === 'queued');
  $('#send').disabled = unresolvedSend;
  const failed = data.replies.find(reply => reply.state === 'failed');
  $('#retry-send').hidden = !failed;
  if(failed) $('#retry-send').dataset.replyId = failed.id;
  if(unresolvedSend) $('#send-state').textContent='Un envoi est en cours ou son état est incertain. N’envoyez pas une nouvelle copie avant vérification.';
  const draft = data.drafts.find(item => Number(item.email_id) === Number(id));
  $('#reply').value = draft ? draft.body : '';
  $('#tone').value = draft ? draft.tone : 'neutral';
  if(!unresolvedSend && !failed) $('#send-state').textContent = draft ? `Brouillon enregistré · ${when(draft.updated_at)}` : '';
  $('#detail').showModal();
}

let timer;
['search','sender-filter','date-from','date-to','category','status','priority'].forEach(id => $('#'+id).addEventListener(['search','sender-filter'].includes(id)?'input':'change', () => { clearTimeout(timer); timer=setTimeout(() => { page=1; loadEmails().catch(error => { $('#result-count').textContent=error.message; }); }, ['search','sender-filter'].includes(id)?250:0); }));
$('#summary-date').addEventListener('change', () => loadSummary().catch(error => { $('#summary-text').textContent=error.message; }));
$('#prev').onclick = () => { if(page>1){page--;loadEmails();} };
$('#next').onclick = () => { if(page<totalPages){page++;loadEmails();} };
$('#refresh').onclick = () => { loadSummary().catch(error => { $('#summary-text').textContent=error.message; }); loadEmails().catch(error => { $('#result-count').textContent=error.message; }); };
$('#close').onclick = $('#close-x').onclick = () => $('#detail').close();
$('#compose').onclick = () => alert('La composition autonome sera ajoutée dans une prochaine étape. Ouvrez un e-mail pour répondre dans son fil.');

$('#classify').onclick = async () => {
  if(!selected) return;
  $('#classify').disabled = true;
  $('#send-state').textContent = 'Classification en cours…';
  try {
    const data = await api(`/emails/${selected}/classify`, {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
    const c = data.classification;
    $('#send-state').textContent = c.needs_review
      ? `Sortie IA invalide après nouvelle tentative · À vérifier · ${c.error || ''}`
      : `Classé : ${labels[c.category] || c.category} · priorité ${c.priority} · ${c.summary} Action : ${c.action}`;
    await loadEmails(); await loadSummary();
  } catch(error) { $('#send-state').textContent = error.message; }
  finally { $('#classify').disabled = false; }
};

$('#make-draft').onclick = async () => {
  if(!selected) return;
  $('#make-draft').disabled = true;
  try {
    const data = await api(`/emails/${selected}/draft`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tone:$('#tone').value})});
    $('#reply').value = data.draft;
    $('#send-state').textContent = data.generated_by === 'ai' ? 'Brouillon IA enregistré — relisez et modifiez-le avant envoi.' : 'Brouillon de démonstration enregistré — modifiez-le avant envoi.';
    await loadEmails();
  } catch(error) { $('#send-state').textContent = error.message; }
  finally { $('#make-draft').disabled = false; }
};
$('#save-draft').onclick = async () => {
  if(!selected || !$('#reply').value.trim()) { $('#send-state').textContent='Saisissez une réponse avant de l’enregistrer.'; return; }
  $('#save-draft').disabled = true;
  try {
    const data = await api(`/emails/${selected}/draft`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({body:$('#reply').value,tone:$('#tone').value})});
    $('#send-state').textContent = `Brouillon enregistré · ${when(data.draft_record.updated_at)}`;
    await loadEmails();
  } catch(error) { $('#send-state').textContent = error.message; }
  finally { $('#save-draft').disabled = false; }
};
$('#send').onclick = async () => {
  if(!selected || !$('#reply').value.trim()) return;
  const body = $('#reply').value;
  if(!pendingReplyAttempt || pendingReplyAttempt.emailId !== selected || pendingReplyAttempt.body !== body) {
    pendingReplyAttempt = {emailId:selected, body, key:crypto.randomUUID()};
  }
  $('#send').disabled = true; $('#retry-send').hidden=true; $('#send-state').textContent='Envoi en cours…';
  try {
    const started = await api(`/emails/${selected}/reply`, {method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':pendingReplyAttempt.key},body:JSON.stringify({body})});
    const final = await waitForReply(started.reply.id);
    if (final.state === 'sent') {
      pendingReplyAttempt = null;
      $('#send-state').textContent='Réponse envoyée dans Gmail.';
    } else if (final.state === 'failed') {
      $('#send-state').textContent='Échec confirmé : '+(final.last_error || 'Gmail n’a pas accepté la réponse.');
      $('#retry-send').dataset.replyId = started.reply.id; $('#retry-send').hidden=false;
    } else {
      $('#send-state').textContent='Envoi toujours en cours. Vérifiez Gmail avant toute autre action; le statut est incertain et une nouvelle tentative pourrait envoyer un doublon.';
      $('#send').disabled=true;
    }
    renderThread(await api('/threads/' + encodeURIComponent(selectedThread)));
    if(final.state === 'sent') $('#reply').value=''; await loadSummary(); await loadEmails();
  } catch(error) { $('#send-state').textContent='Échec : '+error.message; }
  finally { if($('#send-state').textContent.indexOf('statut est incertain')===-1) $('#send').disabled=false; }
};

async function waitForReply(replyId) {
  let result;
  for(let attempt=0; attempt<12; attempt++) {
    result = (await api(`/replies/${replyId}`)).reply;
    if(['sent','failed'].includes(result.state)) return result;
    await new Promise(resolve => setTimeout(resolve, 1500));
  }
  return result;
}

$('#retry-send').onclick = async () => {
  const id = $('#retry-send').dataset.replyId;
  $('#retry-send').disabled=true; $('#send-state').textContent='Nouvelle tentative en cours…';
  try {
    const started = await api(`/replies/${id}/retry`, {method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
    const final = await waitForReply(started.reply.id);
    if(final.state==='sent') { $('#send-state').textContent='Réponse envoyée dans Gmail.'; $('#reply').value=''; $('#retry-send').hidden=true; }
    else if(final.state==='failed') { $('#send-state').textContent='Échec confirmé : '+(final.last_error||'Gmail n’a pas accepté la réponse.'); }
    else { $('#send-state').textContent='Envoi toujours en cours. Vérifiez Gmail avant toute autre action.'; }
    renderThread(await api('/threads/' + encodeURIComponent(selectedThread)));
    await loadEmails(); await loadSummary();
  } catch(error) { $('#send-state').textContent=error.message; }
  finally { $('#retry-send').disabled=false; }
};

function showWorkspace(user) { $('#login-panel').hidden=true; $('#app-shell').hidden=false; $('#account-name').textContent=user.username; Promise.all([loadSummary(),loadEmails()]).catch(error => { $('#summary-text').textContent='Impossible de joindre le backend : '+error.message; }); }
function showLogin() { $('#app-shell').hidden=true; $('#login-panel').hidden=false; }
$('#login-form').addEventListener('submit', async event => {
  event.preventDefault(); const button=event.currentTarget.querySelector('button[type="submit"]'); button.disabled=true; $('#login-error').textContent='';
  try { const user=await api('/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:$('#username').value,password:$('#password').value})}); $('#password').value=''; showWorkspace(user); }
  catch(error) { $('#login-error').textContent=error.message; }
  finally { button.disabled=false; }
});
$('#logout').onclick = async () => { try { await api('/auth/logout',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}); } finally { showLogin(); $('#password').value=''; } };
api('/auth/me').then(showWorkspace).catch(showLogin);
