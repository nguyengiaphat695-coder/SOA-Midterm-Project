'use strict';
let token = sessionStorage.getItem('ibanking_token') || '';
let user = null, currentTx = null, page = 1, pageCount = 1, epoch = 0;
let timer = null, lookupTimer = null, lookupSequence = 0, poll = null;
let loggingIn = false, confirming = false, verifying = false;
const creating = new Set();
const el = id => document.getElementById(id);
const money = n => Number(n).toLocaleString('vi-VN') + ' đ';
const escapeHtml = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const show = id => el(id).classList.remove('hidden');
const hide = id => el(id).classList.add('hidden');
const date = value => value ? new Date(value).toLocaleString('vi-VN') : '—';
const statusNames = {INIT:'Đang khởi tạo', PENDING_CONFIRM:'Chờ xác nhận', OTP_SENT:'Chờ OTP', PROCESSING:'Đang xử lý', SUCCESS:'Thành công', FAILED:'Thất bại', EXPIRED:'Hết hạn', REVIEW:'Cần kiểm tra giao dịch', UNPAID:'Chưa thanh toán', PENDING_PAYMENT:'Đang chờ thanh toán', PAID:'Đã thanh toán'};
class StaleSession extends Error {}
function checkSession(session) { if (session !== epoch) throw new StaleSession(); }
function alertMsg(message, success=true) {
  el('alert').textContent=message; el('alert').classList.toggle('error',!success); show('alert');
}
function dialogError(id, message) { el(id).textContent=message; show(id); }
async function api(path, {method='GET', body, auth=true, headers={}, session=epoch}={}) {
  checkSession(session);
  const h={...headers};
  if(body!==undefined) h['Content-Type']='application/json';
  if(auth&&token) h.Authorization=`Bearer ${token}`;
  let response;
  try { response=await fetch(path,{method,headers:h,body:body===undefined?undefined:JSON.stringify(body)}); }
  catch { checkSession(session); throw new Error('Mất kết nối. Hãy xem lịch sử hoặc thử lại cùng yêu cầu trước khi tạo thanh toán khác.'); }
  checkSession(session);
  const data=await response.json().catch(()=>({}));
  checkSession(session);
  if(!response.ok) {
    const error=new Error(typeof data.detail==='string'?data.detail:`Dữ liệu không hợp lệ hoặc dịch vụ gặp lỗi (HTTP ${response.status}).`);
    error.status=response.status;
    if(response.status===401&&auth) {logout(false); alertMsg('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.',false); throw new StaleSession();}
    throw error;
  }
  return data;
}
function clearDialogs() {
  clearInterval(timer); timer=null;
  for(const id of ['confirm-modal','otp-modal','detail-modal','confirm-error','otp-error']) hide(id);
}
function remember(tx) {
  if(!user||tx.payerId!==user.id) throw new StaleSession();
  currentTx=tx; sessionStorage.setItem('ibanking_tx',tx.transactionId);
}
function forget(tx=currentTx) {
  if(tx?.tuitionFeeId&&user) sessionStorage.removeItem(`ibanking_key_${user.id}_${tx.tuitionFeeId}`);
  currentTx=null; sessionStorage.removeItem('ibanking_tx'); clearInterval(timer); poll=null;
}
async function refreshProfile(session=epoch) {
  const r=await api('/api/v1/users/me',{session}); checkSession(session);
  user=r; el('user-name').textContent=r.fullName; el('user-email').textContent=r.email;
  el('user-phone').textContent='Điện thoại: '+r.phone; el('user-balance').textContent='Số dư: '+money(r.balance);
  show('user-box'); show('tuition-panel'); show('history-panel'); hide('login-panel');
}
async function login() {
  if(loggingIn) return;
  loggingIn=true; let session=epoch; el('login-btn').disabled=true;
  try {
    const data=await api('/api/v1/auth/login',{method:'POST',auth:false,session,
      body:{username:el('username').value.trim(),password:el('password').value}});
    checkSession(session); session=++epoch;
    token=data.accessToken; sessionStorage.setItem('ibanking_token',token); page=1;
    el('password').value='';
    await refreshProfile(session); await loadHistory(session); await restorePending(session);
    checkSession(session); alertMsg('Đăng nhập thành công.');
  } catch(error) { if(!(error instanceof StaleSession)&&session===epoch) alertMsg(error.message,false); }
  finally { if(session===epoch) {loggingIn=false; el('login-btn').disabled=false;} }
}
function scheduleLookup() {
  clearTimeout(lookupTimer); lookupSequence++; el('search-btn').disabled=false;
  el('fees-body').replaceChildren(); hide('student-info');
  if(!el('mssv').value.trim()) {el('lookup-note').textContent='Nhập MSSV để tự động tra cứu.'; return;}
  el('lookup-note').textContent='Đang chờ nhập xong MSSV…';
  lookupTimer=setTimeout(()=>searchTuition(),450);
}
async function searchTuition(session=epoch) {
  clearTimeout(lookupTimer);
  const mssv=el('mssv').value.trim(), request=++lookupSequence;
  if(!mssv||!token) return;
  el('search-btn').disabled=true; el('lookup-note').textContent='Đang tra cứu…';
  try {
    const data=await api('/api/v1/tuitions/'+encodeURIComponent(mssv),{session});
    checkSession(session); if(request!==lookupSequence) return;
    el('student-info').innerHTML=`<strong>Sinh viên:</strong> ${escapeHtml(data.student.full_name)} • <strong>MSSV:</strong> ${escapeHtml(data.student.student_code)}`;
    show('student-info'); const tbody=el('fees-body'); tbody.replaceChildren();
    for(const fee of data.tuitionFees) {
      const tr=document.createElement('tr');
      tr.innerHTML=`<td>${escapeHtml(fee.semester)}</td><td>${money(fee.amount)}</td><td>${escapeHtml(statusNames[fee.status]||fee.status)}</td><td></td>`;
      if(fee.status==='UNPAID') {
        const button=document.createElement('button'); button.className='small'; button.textContent='Thanh toán';
        button.disabled=fee.amount>user.balance||creating.has(fee.id);
        if(fee.amount>user.balance) button.title='Số dư không đủ';
        button.onclick=()=>createPayment(fee.id,button); tr.lastChild.appendChild(button);
      } else tr.lastChild.textContent=fee.status==='PAID'?'Hoàn tất':'Đang có giao dịch thanh toán';
      tbody.appendChild(tr);
    }
    if(!data.tuitionFees.length) tbody.innerHTML='<tr><td colspan="4">Sinh viên chưa có khoản học phí.</td></tr>';
    el('lookup-note').textContent='Đã cập nhật thông tin học phí.';
  } catch(error) {
    if(error instanceof StaleSession||session!==epoch||request!==lookupSequence) return;
    el('fees-body').replaceChildren(); hide('student-info'); el('lookup-note').textContent=error.message;
  } finally { if(session===epoch&&request===lookupSequence) el('search-btn').disabled=false; }
}
function updateConfirmButton() {
  el('send-otp-btn').disabled=confirming||!currentTx||currentTx.status!=='PENDING_CONFIRM'||
    !user||currentTx.payerId!==user.id||!user.fullName||!user.phone||!user.email||
    !el('terms-check').checked||Date.now()>=new Date(currentTx.expiresAt).getTime()||user.balance<currentTx.amount;
}
function openConfirm(tx) {
  clearDialogs(); remember(tx);
  el('confirm-summary').innerHTML=`<span>Người nộp:</span><strong>${escapeHtml(user.fullName)}</strong><span>Điện thoại:</span><strong>${escapeHtml(user.phone)}</strong><span>Email:</span><strong>${escapeHtml(user.email)}</strong><span>Sinh viên:</span><strong>${escapeHtml(tx.studentName)}</strong><span>MSSV:</span><strong>${escapeHtml(tx.mssv)}</strong><span>Học kỳ:</span><strong>${escapeHtml(tx.semester)}</strong><span>Số tiền:</span><strong>${money(tx.amount)}</strong><span>Số dư:</span><strong>${money(user.balance)}</strong><span>Hạn xác nhận:</span><strong>${escapeHtml(date(tx.expiresAt))}</strong>`;
  el('terms-check').checked=false; updateConfirmButton(); show('confirm-modal');
  timer=setInterval(()=>{
    updateConfirmButton();
    if(Date.now()>=new Date(tx.expiresAt).getTime()) {
      dialogError('confirm-error','Giao dịch đã hết hạn xác nhận. Hãy đóng hộp thoại và tra cứu lại.');
      clearInterval(timer);
    }
  },1000);
}
async function createPayment(tuitionFeeId,button) {
  if(!user||creating.has(tuitionFeeId)) return;
  const session=epoch, payer=user.id, keyName=`ibanking_key_${payer}_${tuitionFeeId}`;
  creating.add(tuitionFeeId); if(button) button.disabled=true;
  let key=sessionStorage.getItem(keyName);
  if(!key) {key=crypto.randomUUID(); sessionStorage.setItem(keyName,key);}
  try {
    await refreshProfile(session); checkSession(session);
    const tx=await api('/api/v1/payments',{method:'POST',session,headers:{'Idempotency-Key':key},body:{tuitionFeeId}});
    checkSession(session); await resumeTx(tx,session);
  } catch(error) {
    if(error instanceof StaleSession||session!==epoch) return;
    if([400,404,409,410,422].includes(error.status)) sessionStorage.removeItem(keyName);
    alertMsg(error.message,false);
  } finally {
    if(session===epoch) {creating.delete(tuitionFeeId); if(button) button.disabled=false; await loadHistory(session);}
  }
}
function updateVerifyButton() {
  el('verify-btn').disabled=verifying||!currentTx||!user||currentTx.payerId!==user.id||
    currentTx.status!=='OTP_SENT'||!currentTx.otpSentAt||user.balance<currentTx.amount||
    Date.now()>=new Date(currentTx.otpExpiresAt).getTime()||!(/^[0-9]{6}$/.test(el('otp-input').value.trim()));
}
function openOtp(tx) {
  clearDialogs(); remember(tx); el('otp-summary').textContent=`${tx.studentName} (${tx.mssv}) • ${money(tx.amount)}`; el('otp-target').textContent=user.email; el('otp-input').value=''; show('otp-modal');
  const tick=()=>{
    const remaining=Math.max(0,Math.ceil((new Date(tx.otpExpiresAt).getTime()-Date.now())/1000));
    el('otp-countdown').textContent=remaining?`Còn ${Math.floor(remaining/60)}:${String(remaining%60).padStart(2,'0')} để xác thực.`:'OTP đã hết hạn.';
    updateVerifyButton();
    if(remaining&&user&&user.balance<tx.amount) dialogError('otp-error','Số dư hiện tại không đủ để thanh toán khoản học phí này.');
    if(!remaining) {dialogError('otp-error','OTP đã hết hạn. Hãy đóng hộp thoại và tra cứu lại.'); clearInterval(timer);}
  };
  tick(); timer=setInterval(tick,1000);
}
async function sendOtp() {
  updateConfirmButton();
  if(confirming||el('send-otp-btn').disabled||!currentTx) return;
  const session=epoch, id=currentTx.transactionId; confirming=true; updateConfirmButton(); hide('confirm-error');
  try {
    await api(`/api/v1/payments/${id}/confirm`,{method:'POST',session,body:{acceptTerms:true}});
    const tx=await api('/api/v1/payments/'+id,{session}); checkSession(session);
    if(currentTx?.transactionId!==id) return;
    await resumeTx(tx,session); alertMsg('OTP đã được gửi tới email người nộp.');
  } catch(error) {
    if(error instanceof StaleSession||session!==epoch) return;
    if(currentTx?.transactionId===id) dialogError('confirm-error',error.message);
    // A 503 can mean the durable delivery task is waiting for SMTP recovery.
    try {
      const tx=await api('/api/v1/payments/'+id,{session});
      if(currentTx?.transactionId===id&&tx.status!=='PENDING_CONFIRM') await resumeTx(tx,session);
    } catch(inner) {if(inner instanceof StaleSession) return;}
  } finally {if(session===epoch) {confirming=false; updateConfirmButton();}}
}
async function refreshAll(session=epoch) {
  await refreshProfile(session); await loadHistory(session); checkSession(session);
  if(el('mssv').value.trim()) await searchTuition(session);
}
function showDetails(tx) {
  clearDialogs();
  const reason=tx.failureReason||(tx.releasePending&&['FAILED','EXPIRED'].includes(tx.status)?'Học phí đang được cập nhật lại. Vui lòng chờ.':'—');
  el('detail-summary').innerHTML=`<span>Mã giao dịch:</span><strong>${escapeHtml(tx.transactionId)}</strong><span>Trạng thái:</span><strong>${escapeHtml(statusNames[tx.status])}</strong><span>Sinh viên:</span><strong>${escapeHtml(tx.studentName)} (${escapeHtml(tx.mssv)})</strong><span>Số tiền:</span><strong>${money(tx.amount)}</strong><span>Ngày tạo:</span><strong>${escapeHtml(date(tx.createdAt))}</strong><span>Kết thúc:</span><strong>${escapeHtml(date(tx.completedAt))}</strong><span>Thông báo:</span><strong>${escapeHtml(reason)}</strong>`;
  show('detail-modal');
}
function waiting(tx) { return ['INIT','PROCESSING'].includes(tx.status)||(tx.status==='OTP_SENT'&&!tx.otpSentAt); }
async function resumeTx(tx,session=epoch) {
  checkSession(session);
  if(!user||tx.payerId!==user.id) throw new StaleSession();
  if(tx.status==='PENDING_CONFIRM') openConfirm(tx);
  else if(waiting(tx)) {
    clearDialogs(); remember(tx);
    alertMsg(tx.status==='OTP_SENT'?'Email OTP đang được gửi lại. Vui lòng chờ email mới nhất.':'Giao dịch đang xử lý. Vui lòng chờ kết quả.');
    void pollPayment(tx.transactionId,session);
  } else if(tx.status==='OTP_SENT') openOtp(tx);
  else {forget(tx); showDetails(tx); await refreshAll(session);}
}
async function viewTx(id,session=epoch) {
  try {await refreshProfile(session); await resumeTx(await api('/api/v1/payments/'+id,{session}),session);}
  catch(error) {if(!(error instanceof StaleSession)&&session===epoch) alertMsg(error.message,false);}
}
async function restorePending(session=epoch) {
  const id=sessionStorage.getItem('ibanking_tx'); if(id) await viewTx(id,session);
}
async function verifyOtp() {
  updateVerifyButton(); if(verifying||el('verify-btn').disabled||!currentTx) return;
  const session=epoch, id=currentTx.transactionId, code=el('otp-input').value.trim();
  verifying=true; updateVerifyButton(); hide('otp-error');
  try {
    const tx=await api(`/api/v1/payments/${id}/verify-otp`,{method:'POST',session,body:{otp:code}});
    checkSession(session);
    if(currentTx?.transactionId===id) {clearDialogs(); await resumeTx(tx,session);}
    else await refreshAll(session);
    if(tx.status==='SUCCESS') alertMsg('Thanh toán thành công. Số dư, học phí và lịch sử đã được cập nhật.');
  } catch(error) {
    if(error instanceof StaleSession||session!==epoch) return;
    if(currentTx?.transactionId===id) dialogError('otp-error',error.message);
    try {
      const tx=await api('/api/v1/payments/'+id,{session});
      if(currentTx?.transactionId===id&&tx.status!=='OTP_SENT') {clearDialogs(); await resumeTx(tx,session);}
    } catch(inner) {if(inner instanceof StaleSession) return;}
    await loadHistory(session);
  } finally {if(session===epoch) {verifying=false; updateVerifyButton();}}
}
async function pollPayment(id,session=epoch) {
  if(poll?.id===id&&poll.session===session) return;
  const run={id,session}; poll=run;
  for(let attempt=0;attempt<60&&poll===run&&session===epoch;attempt++) {
    await new Promise(resolve=>setTimeout(resolve,3000)); if(session!==epoch||poll!==run) break;
    try {
      const tx=await api('/api/v1/payments/'+id,{session});
      if(poll!==run) break;
      if(!waiting(tx)) {poll=null; await resumeTx(tx,session); await refreshAll(session); return;}
      if(attempt%3===0) await loadHistory(session);
    } catch(error) {if(error instanceof StaleSession) break;}
  }
  if(poll===run&&session===epoch) {poll=null; alertMsg('Giao dịch vẫn đang xử lý. Bạn có thể theo dõi tại lịch sử.');}
}
async function loadHistory(session=epoch) {
  if(!token) return;
  try {
    const hist=await api(`/api/v1/users/me/transactions?page=${page}&size=10`,{session}); checkSession(session);
    pageCount=Math.max(1,Math.ceil(hist.total/10));
    if(page>pageCount) {page=pageCount; return await loadHistory(session);}
    el('page-label').textContent=`Trang ${page}/${pageCount} • ${hist.total} giao dịch`;
    el('prev-page').disabled=page<=1; el('next-page').disabled=page>=pageCount;
    const body=el('history-body'); body.replaceChildren();
    if(!hist.items.length) body.innerHTML='<tr><td colspan="6">Chưa có giao dịch.</td></tr>';
    for(const tx of hist.items) {
      const tr=document.createElement('tr');
      tr.innerHTML=`<td>${escapeHtml(date(tx.createdAt))}</td><td title="${escapeHtml(tx.transactionId)}">${escapeHtml(tx.transactionId.slice(0,8))}…</td><td>${escapeHtml(tx.mssv)}</td><td>${money(tx.amount)}</td><td>${escapeHtml(statusNames[tx.status]||tx.status)}</td><td></td>`;
      const button=document.createElement('button'); button.className='small secondary';
      button.textContent=['PENDING_CONFIRM','OTP_SENT'].includes(tx.status)?'Tiếp tục':'Chi tiết'; button.onclick=()=>viewTx(tx.transactionId);
      tr.lastChild.appendChild(button); body.appendChild(tr);
    }
  } catch(error) {if(!(error instanceof StaleSession)&&session===epoch) alertMsg(error.message,false);}
}
function logout(notify=true) {
  epoch++; token=''; user=null; currentTx=null; poll=null; page=1; pageCount=1; loggingIn=false; confirming=false; verifying=false;
  creating.clear(); lookupSequence++; clearTimeout(lookupTimer); clearDialogs();
  sessionStorage.removeItem('ibanking_token'); sessionStorage.removeItem('ibanking_tx');
  for(const id of ['user-box','tuition-panel','history-panel','student-info']) hide(id);
  el('fees-body').replaceChildren(); el('history-body').replaceChildren();
  for(const id of ['username','password','mssv','otp-input']) el(id).value='';
  for(const id of ['user-name','user-email','user-phone','user-balance','student-info',
    'confirm-summary','otp-summary','otp-target','detail-summary','confirm-error','otp-error',
    'otp-countdown','page-label','alert']) el(id).textContent='';
  el('terms-check').checked=false;
  el('lookup-note').textContent='Nhập MSSV để tự động tra cứu.';
  el('prev-page').disabled=true; el('next-page').disabled=true;
  el('send-otp-btn').disabled=true; el('verify-btn').disabled=true; hide('alert');
  el('login-btn').disabled=false; el('search-btn').disabled=false; show('login-panel');
  if(notify) alertMsg('Đã đăng xuất.');
}
el('login-btn').onclick=login; el('search-btn').onclick=()=>searchTuition();
el('history-btn').onclick=()=>refreshAll().catch(error=>{if(!(error instanceof StaleSession)) alertMsg(error.message,false);});
el('logout-btn').onclick=()=>logout(); el('terms-check').onchange=updateConfirmButton;
el('send-otp-btn').onclick=sendOtp; el('verify-btn').onclick=verifyOtp;
el('close-confirm').onclick=()=>{clearDialogs(); loadHistory();};
el('close-detail').onclick=()=>hide('detail-modal'); el('close-otp').onclick=()=>{clearDialogs(); loadHistory();};
el('prev-page').onclick=()=>{if(page>1) {page--; loadHistory();}};
el('next-page').onclick=()=>{if(page<pageCount) {page++; loadHistory();}};
el('otp-input').oninput=updateVerifyButton; el('mssv').oninput=scheduleLookup;
el('password').onkeydown=e=>{if(e.key==='Enter') login();};
el('mssv').onkeydown=e=>{if(e.key==='Enter') searchTuition();};
if(token) {
  const session=epoch;
  refreshProfile(session).then(()=>loadHistory(session)).then(()=>restorePending(session)).catch(error=>{
    if(!(error instanceof StaleSession)&&session===epoch) logout(false);
  });
}
