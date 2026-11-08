'use strict';
// Run the shipped browser source with deterministic DOM/fetch/timers. No server is simulated as real.
const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const source=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const profile={id:'payer-a',fullName:'Nguyễn Văn A',phone:'0901234567',email:'user.a@demo.local',balance:15000000};
const profileB={...profile,id:'payer-b',fullName:'Người nộp B',email:'b@example.test'};
const initial=Date.now();
const tx={transactionId:'tx-a',tuitionFeeId:'fee-a',payerId:'payer-a',mssv:'523H0120',studentName:'Sinh viên demo',semester:'HK1',amount:11500000,
 status:'OTP_SENT',failureReason:null,releasePending:true,createdAt:new Date(initial).toISOString(),completedAt:null,
 expiresAt:new Date(initial+480000).toISOString(),otpExpiresAt:new Date(initial+300000).toISOString(),otpSentAt:new Date(initial).toISOString()};
const response=(body,status=200)=>({ok:status>=200&&status<300,status,json:async()=>body});
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject}};
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function environment(saved={}) {
 const nodes=new Map(),storage=new Map(Object.entries(saved)),calls=[],intervals=new Map(),timeouts=new Map();
 let next=0,clock=initial,route=null;
 const pendingTx={...tx};
 function element(id) {
  if(!nodes.has(id)) {
   const classes=new Set(['hidden']);
   nodes.set(id,{textContent:'',innerHTML:'',value:'',checked:false,disabled:false,children:[],
    classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),contains:x=>classes.has(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x)},
    replaceChildren(){this.children=[]},appendChild(x){this.children.push(x)},
    get lastChild(){return this.cell||=( {appendChild(x){this.child=x}} )}});
  }
  return nodes.get(id);
 }
 class ClockDate extends Date {constructor(...args){super(...(args.length?args:[clock]))}static now(){return clock}}
 const ctx=vm.createContext({console,crypto,Date:ClockDate,
  document:{getElementById:element,createElement:()=>element('node-'+nodes.size)},
  sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,String(v)),removeItem:k=>storage.delete(k)},
  setInterval:fn=>{const id=++next;intervals.set(id,fn);return id},clearInterval:id=>intervals.delete(id),
  setTimeout:fn=>{const id=++next;timeouts.set(id,fn);return id},clearTimeout:id=>timeouts.delete(id),
  fetch:async(url,options={})=>{
   calls.push({url,options});
   if(route){const custom=await route(url,options);if(custom!==undefined)return custom}
   if(url==='/api/v1/users/me')return response(profile);
   if(url.startsWith('/api/v1/users/me/transactions'))return response({items:[pendingTx],total:1});
   if(url==='/api/v1/payments'&&options.method==='POST')return response({...pendingTx,status:'PENDING_CONFIRM'});
   if(url==='/api/v1/payments/tx-a')return response(pendingTx);
   if(url==='/api/v1/payments/tx-a/confirm')return response({transactionId:'tx-a',status:'OTP_SENT',otpExpiresAt:tx.otpExpiresAt,otpSentAt:tx.otpSentAt});
   if(url==='/api/v1/payments/tx-a/verify-otp')return response({...pendingTx,status:'SUCCESS',releasePending:false,completedAt:new Date(clock).toISOString()});
   if(url.startsWith('/api/v1/tuitions/'))return response({student:{student_code:decodeURIComponent(url.split('/').at(-1)),full_name:'Sinh viên demo'},tuitionFees:[]});
   throw Error('Unexpected URL '+url);
  }});
 vm.runInContext(source,ctx);
 return {ctx,element,storage,calls,intervals,timeouts,pendingTx,
  run:s=>vm.runInContext(s,ctx),setRoute:fn=>{route=fn},setNow:n=>{clock=n},
  authenticate:()=>vm.runInContext(`token='jwt-a';user=${JSON.stringify(profile)};`,ctx),
  tick:()=>{for(const fn of [...intervals.values()])fn()},
  async fireTimeouts(){const fns=[...timeouts.values()];timeouts.clear();await Promise.all(fns.map(fn=>fn()));await flush()}};
}
let passed=0;
async function test(name,fn){await fn();passed++;console.log('PASS:',name)}
(async()=>{
 await test('profile phone and OTP restoration; six-digit validation',async()=>{
  const e=environment({ibanking_token:'jwt-a',ibanking_tx:'tx-a'});await flush();await flush();
  assert(e.element('user-phone').textContent.includes(profile.phone));
  assert.equal(e.run('currentTx.transactionId'),'tx-a');
  assert.equal(e.element('verify-btn').disabled,true);
  e.element('otp-input').value='123456';e.element('otp-input').oninput();assert.equal(e.element('verify-btn').disabled,false);
  e.element('otp-input').value='12345';e.element('otp-input').oninput();assert.equal(e.element('verify-btn').disabled,true);
 });
 await test('lost create reply retains the same idempotency key',async()=>{
  const e=environment();e.authenticate();let failed=false;
  e.setRoute((url,opts)=>{if(url==='/api/v1/payments'&&!failed){failed=true;throw Error('lost reply')}});
  await e.run("createPayment('fee-a')");await e.run("createPayment('fee-a')");
  const posts=e.calls.filter(x=>x.url==='/api/v1/payments');assert.equal(posts.length,2);
  assert.equal(posts[0].options.headers['Idempotency-Key'],posts[1].options.headers['Idempotency-Key']);
  assert(e.element('confirm-summary').innerHTML.includes(profile.phone));
 });
 await test('terms, balance and expiry all control the confirm button',async()=>{
  const e=environment();e.authenticate();e.run(`openConfirm(${JSON.stringify({...tx,status:'PENDING_CONFIRM'})})`);
  assert.equal(e.element('send-otp-btn').disabled,true);
  e.element('terms-check').checked=true;e.element('terms-check').onchange();assert.equal(e.element('send-otp-btn').disabled,false);
  e.run('user.balance=0;updateConfirmButton()');assert.equal(e.element('send-otp-btn').disabled,true);
  e.run('user.balance=15000000');e.setNow(initial+500000);e.tick();assert.equal(e.element('send-otp-btn').disabled,true);
  e.setNow(initial);e.run(`openOtp(${JSON.stringify(tx)});user.balance=0;updateVerifyButton()`);
  e.element('otp-input').value='123456';e.element('otp-input').oninput();assert.equal(e.element('verify-btn').disabled,true);
 });
 await test('OTP timer and input never unlock an in-flight verification',async()=>{
  const e=environment();e.authenticate();e.run(`openOtp(${JSON.stringify(tx)})`);
  const d=deferred();e.setRoute(url=>url.endsWith('/verify-otp')?d.promise:undefined);
  e.element('otp-input').value='123456';e.element('otp-input').oninput();
  const request=e.run('verifyOtp()');await flush();e.tick();e.element('otp-input').oninput();
  assert.equal(e.element('verify-btn').disabled,true);
  assert.equal(e.calls.filter(c=>c.url.endsWith('/verify-otp')).length,1);
  await e.run('verifyOtp()');assert.equal(e.calls.filter(c=>c.url.endsWith('/verify-otp')).length,1);
  d.resolve(response({...tx,status:'SUCCESS'}));await request;
 });
 await test('expiry while network fails leaves verify disabled',async()=>{
  const e=environment();e.authenticate();e.run(`openOtp(${JSON.stringify(tx)})`);
  const d=deferred();e.setRoute(url=>{if(url.endsWith('/verify-otp'))return d.promise;if(url==='/api/v1/payments/tx-a')throw Error('offline')});
  e.element('otp-input').value='123456';e.element('otp-input').oninput();const request=e.run('verifyOtp()');await flush();
  e.setNow(initial+400000);e.tick();d.reject(Error('offline'));await request;
  assert.equal(e.element('verify-btn').disabled,true);assert.equal(e.element('otp-error').classList.contains('hidden'),false);
 });
 await test('late creation from A cannot open a modal in B session',async()=>{
  const e=environment();e.authenticate();const d=deferred();e.setRoute(url=>url==='/api/v1/payments'?d.promise:undefined);
  const request=e.run("createPayment('fee-a')");await flush();
  e.run(`logout(false);token='jwt-b';user=${JSON.stringify(profileB)};epoch++`);
  d.resolve(response({...tx,status:'PENDING_CONFIRM'}));await request;
  assert.equal(e.run('currentTx'),null);assert.equal(e.element('confirm-modal').classList.contains('hidden'),true);
 });
 await test('late confirm from A cannot request A transaction with B token',async()=>{
  const e=environment();e.authenticate();e.run(`openConfirm(${JSON.stringify({...tx,status:'PENDING_CONFIRM'})})`);
  e.element('terms-check').checked=true;e.element('terms-check').onchange();const d=deferred();
  e.setRoute(url=>url.endsWith('/confirm')?d.promise:undefined);const request=e.run('sendOtp()');await flush();
  e.run(`logout(false);token='jwt-b';user=${JSON.stringify(profileB)};epoch++`);
  d.resolve(response({status:'OTP_SENT'}));await request;
  assert.equal(e.run('currentTx'),null);assert(!e.calls.some(c=>c.url==='/api/v1/payments/tx-a'));
 });
 await test('late verification from A cannot show success in B session',async()=>{
  const e=environment();e.authenticate();e.run(`openOtp(${JSON.stringify(tx)})`);e.element('otp-input').value='123456';e.element('otp-input').oninput();
  const d=deferred();e.setRoute(url=>url.endsWith('/verify-otp')?d.promise:undefined);const request=e.run('verifyOtp()');await flush();
  e.run(`logout(false);token='jwt-b';user=${JSON.stringify(profileB)};epoch++`);d.resolve(response({...tx,status:'SUCCESS'}));await request;
  assert.equal(e.run('currentTx'),null);assert.equal(e.element('detail-modal').classList.contains('hidden'),true);
  assert(!e.element('alert').textContent.includes('Thanh toán thành công'));
 });
 await test('typing MSSV triggers exactly one debounced lookup',async()=>{
  const e=environment();e.authenticate();e.element('mssv').value='523H';e.element('mssv').oninput();
  e.element('mssv').value='523H0120';e.element('mssv').oninput();await e.fireTimeouts();
  const calls=e.calls.filter(c=>c.url.startsWith('/api/v1/tuitions/'));assert.equal(calls.length,1);assert(calls[0].url.endsWith('523H0120'));
 });
 await test('older lookup response cannot overwrite newer MSSV; blank input resets controls',async()=>{
  const e=environment();e.authenticate();const a=deferred(),b=deferred();
  e.setRoute(url=>url.endsWith('/OLD')?a.promise:url.endsWith('/NEW')?b.promise:undefined);
  e.element('mssv').value='OLD';const first=e.run('searchTuition()');
  e.element('mssv').value='NEW';e.element('mssv').oninput();const second=e.run('searchTuition()');
  b.resolve(response({student:{student_code:'NEW',full_name:'New student'},tuitionFees:[]}));await second;
  a.resolve(response({student:{student_code:'OLD',full_name:'Old student'},tuitionFees:[]}));await first;
  assert(e.element('student-info').innerHTML.includes('New student'));assert(!e.element('student-info').innerHTML.includes('Old student'));
  e.element('search-btn').disabled=true;e.element('mssv').value='';e.element('mssv').oninput();assert.equal(e.element('search-btn').disabled,false);
 });
 await test('wrong OTP error is visible inside the OTP modal',async()=>{
  const e=environment();e.authenticate();e.run(`openOtp(${JSON.stringify(tx)})`);e.element('otp-input').value='123456';e.element('otp-input').oninput();
  e.setRoute(url=>url.endsWith('/verify-otp')?response({detail:'OTP không chính xác'},422):undefined);
  await e.run('verifyOtp()');assert.equal(e.element('otp-error').textContent,'OTP không chính xác');
  assert.equal(e.element('otp-error').classList.contains('hidden'),false);assert.equal(e.element('otp-modal').classList.contains('hidden'),false);
 });
 await test('repeated create click does not send two simultaneous payments',async()=>{
  const e=environment();e.authenticate();const d=deferred();e.setRoute(url=>url==='/api/v1/payments'?d.promise:undefined);
  const one=e.run("createPayment('fee-a')");const two=e.run("createPayment('fee-a')");await flush();
  assert.equal(e.calls.filter(c=>c.url==='/api/v1/payments').length,1);
  d.resolve(response({...tx,status:'PENDING_CONFIRM'}));await Promise.all([one,two]);
 });
 await test('HTML in student name is escaped',async()=>{
  const e=environment();e.authenticate();e.element('mssv').value='523H0120';
  e.setRoute(url=>url.startsWith('/api/v1/tuitions/')?response({student:{student_code:'523H0120',full_name:'<img src=x onerror=alert(1)>'},tuitionFees:[]}):undefined);
  await e.run('searchTuition()');assert(e.element('student-info').innerHTML.includes('&lt;img'));assert(!e.element('student-info').innerHTML.includes('<img'));
 });
 console.log(`ALL ${passed} FRONTEND REGRESSION GROUPS PASSED (simulated DOM/fetch/timers).`);
})().catch(error=>{console.error(error);process.exitCode=1});
