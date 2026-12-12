'use strict';
const $ = s => document.querySelector(s);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const demo = document.body.dataset.demo === 'yes';
const iconPaths = {
 grid:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 users:'M16 21v-2a5 5 0 00-5-5H8a5 5 0 00-5 5v2 M13 7a4 4 0 11-8 0 4 4 0 018 0 M17 4a4 4 0 010 7 M21 21v-2a5 5 0 00-4-5',
 calendar:'M3 6h18v15H3z M7 3v6 M17 3v6 M3 11h18',
 scan:'M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M6 12h12',
 moon:'M20 15a9 9 0 01-11-12 9 9 0 1011 12z',
 exit:'M9 3H3v18h6 M9 12h12 M16 7l5 5-5 5',
 check:'M3 12l6 6L21 6', absent:'M4 12h16', rate:'M4 18l6-7 4 3 6-10'};
const icon = k => `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="${iconPaths[k]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(n => n.outerHTML = icon(n.dataset.icon));
let roster=[], rows=[], summary, view='', chart, stream, cameraRun=0, pageRun=0, noteTimer;
let enrollmentStudent = '';
const pages=['Overview','Students','Attendance','Face scanner','Database'];
const notice = msg => {$('#notice').textContent=msg; clearTimeout(noteTimer);noteTimer=setTimeout(()=>$('#notice').textContent='',4500);};
async function api(path,method='GET',data) {
  const headers={'X-CSRF-Token':$('meta[name=csrf]').content};
  if(data !== undefined && !(data instanceof FormData)) headers['Content-Type']=data instanceof Blob?'image/jpeg':'application/json';
  const res=await fetch('/api/'+path,{method,headers,body:data instanceof Blob || data instanceof FormData?data:JSON.stringify(data)});
  if(res.status===401){location.assign('/login');throw Error('Sign in again.');}
  if(!res.ok){const err=await res.json().catch(()=>({}));throw Object.assign(new Error(err.error||'Request failed. Try again.'),{status:res.status});}
  return res.status===204?null:res.json();
}
const action=(name,label,cls='')=>`<button class="${cls}" data-action="${name}">${label}</button>`;
const heading=(title,sub,buttons='')=>`<div class="heading"><div><h1>${title}</h1><p>${sub}</p></div><div>${buttons}</div></div>`;
const person=s=>`<div class="person"><span class="avatar">${esc(s.name.split(/\s+/).slice(0,2).map(w=>w[0]).join(''))}</span><div><strong>${esc(s.name)}</strong><small>${esc(s.roll)}</small></div></div>`;
function table(head,body,empty){return `<div class="scroll"><table><thead><tr>${head.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${body.join('')}</tbody></table></div>${body.length?'':'<p class="empty">'+empty+'</p>'}`;}
function attendanceTable(records,editable=false){
 const heads=['Student','Department','Class','Date','Check-in','Arrival','Method'];
 if(editable&&!demo) heads.push('Correction');
 return table(heads,records.map(r=>`<tr><td>${person(r)}</td><td>${esc(r.department)}</td><td>${esc(r.class_name)}</td><td>${esc(r.day)}</td><td>${esc(r.time)}</td><td>${esc(r.arrival)}</td><td><span class="pill">${esc(r.method)}</span></td>${editable&&!demo?'<td>'+action('correct:'+r.id,'Remove')+'</td>':''}</tr>`),'No attendance records for this selection.');
}
function overview(){
 const date=new Date(summary.date+'T12:00:00').toLocaleDateString('en-US',{weekday:'long',month:'long',day:'numeric',year:'numeric'});
 const cards=[['Registered students',summary.total,'users'],['Present today',summary.present,'check'],['Absent today',summary.absent,'absent'],['Attendance rate',summary.rate+'%','rate']];
 $('#content').innerHTML=heading('Attendance overview',date,action('missing','Missing check-ins')+' '+(demo?'':action('manual','＋ Manual check-in','primary')))+
 `<div class="metrics">${cards.map(([k,v,i])=>`<div class="metric"><label>${icon(i)} ${k}</label><strong>${v}</strong></div>`).join('')}</div>
 <div class="two"><section class="cardx"><div class="panel-head"><div><p class="overline">ANALYTICS</p><h2>Attendance trend</h2></div><div class="seg">${['Daily','Weekly','Monthly'].map(k=>action('chart:'+k,k)).join('')}</div></div><div class="chart-wrap"><canvas id="chart" aria-label="Attendance rate over time" role="img"></canvas></div></section>
 <section class="station cardx"><p class="overline">RECOGNITION STATION</p><canvas class="face-art" aria-hidden="true"></canvas><h2>Face scanner</h2>${action('scanner',demo?'Preview scanner →':'Open scanner →')}</section></div>
 <section class="cardx"><div class="panel-head"><div><p class="overline">ATTENDANCE LOG</p><h2>Recent check-ins</h2></div>${action('history','View all →')}</div>${attendanceTable(rows.slice(0,5))}</section>`;
 drawFace($('.face-art'));plot('Daily');
}
function plot(mode){
 chart?.destroy();
 document.querySelectorAll('.seg button').forEach(b=>b.classList.toggle('on',b.textContent===mode));
 const pts=summary.series[mode],ctx=$('#chart').getContext('2d'),gradient=ctx.createLinearGradient(0,0,0,210);
 gradient.addColorStop(0,'rgba(62,163,125,.32)');gradient.addColorStop(1,'rgba(62,163,125,.015)');
 const muted=getComputedStyle(document.body).getPropertyValue('--muted');
 chart=new Chart(ctx,{type:'line',data:{labels:pts.map(p=>p.label),datasets:[{label:'Attendance (%)',data:pts.map(p=>p.rate),fill:true,backgroundColor:gradient,borderColor:'#369974',borderWidth:2.5,tension:.25,pointRadius:3}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{y:{min:0,max:100,ticks:{color:muted,stepSize:25,callback:v=>v+'%'},grid:{color:'#879c8c30'}},x:{ticks:{color:muted},grid:{display:false}}}}});
}
function databasePage(){
 const recentStudents=[...roster].sort((a,b)=>b.id-a.id).slice(0,5);
 const studentRows=recentStudents.map(s=>`<tr><td>${person(s)}</td><td>${esc(s.department)}</td><td>${esc(s.joined)}</td></tr>`);
 const classRows=summary.classes.map(c=>`<tr><td>${esc(c.name)}</td><td>${esc(c.start_time || 'Unscheduled')}</td></tr>`);
 const studentActions=demo?'':action('add','Add student','primary')+' '+action('import','Import CSV / Excel');
 const classAction=demo?'':action('newclass','Add class');
 const attendanceAction=demo?'':action('manual','Add check-in');
 $('#content').innerHTML=heading('Database',demo?'Synthetic records · read-only':'Records are saved in SQLite on this Mac.')+
   `<section class="cardx mb-3"><div class="panel-head"><h2>Students (${roster.length})</h2><div>${studentActions}</div></div>
   <p class="sub">Latest registrations</p>${table(['Student','Department','Registered on'],studentRows,'No students registered yet.')}</section>
   <section class="cardx mb-3"><div class="panel-head"><h2>Classes (${classRows.length})</h2>${classAction}</div>
   ${table(['Class','Start time'],classRows,'No classes saved.')}</section>
   <section class="cardx"><div class="panel-head"><h2>Attendance (${rows.length})</h2>${attendanceAction}</div>
   <p class="sub">Latest check-ins</p>${attendanceTable(rows.slice(0,5))}</section>`;
}
function directory(){
 $('#content').innerHTML=heading('Students','Manage registration, consent and enrollment.',demo?'':action('import','Import students')+' '+action('add','＋ Register student','primary'))+'<section class="cardx"><label>Find a student<input id="search" placeholder="Name or roll number"></label><div id="results"></div></section>';
 const show=()=>{const q=$('#search').value.toLowerCase();$('#results').innerHTML=table(['Student','Department','Semester','Attendance','Face consent','Manage'],roster.filter(s=>(s.name+' '+s.roll).toLowerCase().includes(q)).map(s=>`<tr><td>${person(s)}</td><td>${esc(s.department)}</td><td>${s.semester}</td><td>${s.rate}%</td><td>${s.consent?'Granted':'None'}</td>${demo?'<td>'+action('profile:'+s.id,'View profile')+'</td>':'<td>'+action('profile:'+s.id,'View profile')+' '+(s.consent ? action('enroll:'+s.id,'Add face')+' ' : '')+action('edit:'+s.id,'Edit')+' '+action('delete:'+s.id,'Delete')+'</td>'}</tr>`),'No matching students.');};
 $('#search').oninput=show;show();
}
function historyPage(){
 const opts=arr=>[...new Set(arr)].sort().map(v=>`<option>${esc(v)}</option>`).join('');
 $('#content').innerHTML=heading('Attendance','Review check-ins and download filtered reports.',demo?'':action('newclass','Add class')+' '+action('manual','＋ Manual check-in','primary'))+
 `<section class="cardx"><div class="tools"><label>Search<input id="query" placeholder="Name or roll number"></label><label>Date<input type="date" id="day"></label><label>Class<select id="filter-class"><option value="">All classes</option>${classOptions()}</select></label><label>Arrival<select id="arrival"><option value="">All arrivals</option><option>On time</option><option>Late</option><option>Unscheduled</option></select></label><label>Department<select id="dept"><option value="">All departments</option>${opts(roster.map(s=>s.department))}</select></label><label>Semester<select id="sem"><option value="">All semesters</option>${opts(roster.map(s=>s.semester))}</select></label></div><div class="tools"><a class="btnx" id="csv">Download CSV</a><a class="btnx" id="xlsx">Download Excel</a></div><div id="results"></div><div id="paging" class="tools"></div></section>`;
 let page=0;
 function show(){
 const q=$('#query').value.toLowerCase(),date=$('#day').value,dept=$('#dept').value,sem=$('#sem').value;
 const classId=$('#filter-class').value, arrival=$('#arrival').value;
 const filtered=rows.filter(r=>(r.name+' '+r.roll).toLowerCase().includes(q)&&(!classId||String(r.class_id)===classId)&&(!arrival||r.arrival===arrival)&&(!date||r.day===date)&&(!dept||r.department===dept)&&(!sem||String(r.semester)===sem));
 const params=new URLSearchParams({q,date,department:dept,semester:sem,class_id:classId,arrival});
 for(const fmt of ['csv','xlsx']) $('#'+fmt).href='/api/reports/'+fmt+'?'+params;
 $('#results').innerHTML=attendanceTable(filtered.slice(page*25,page*25+25),true);
 $('#paging').innerHTML=`<button id="prev" ${page===0?'disabled':''}>Previous</button><span>${page+1} / ${Math.max(1,Math.ceil(filtered.length/25))}</span><button id="next" ${(page+1)*25>=filtered.length?'disabled':''}>Next</button>`;
 $('#prev').onclick=()=>{page--;show();};$('#next').onclick=()=>{page++;show();};
 }
 document.querySelector('.tools').oninput=()=>{page=0;show();};show();
}
function modal(title,html){$('#modal-title').textContent=title;$('#modal-body').innerHTML=html;$('#dialog').showModal();}
function form(title,fields,save){
 modal(title,`<form id="entry" class="gridform">${fields}<p id="form-error" class="wide text-danger" role="alert"></p><button class="primary wide">Save</button></form>`);
 $('#entry').onsubmit=async e=>{e.preventDefault();const btn=e.submitter;btn.disabled=true;
 try{
   const next = await save(new FormData(e.target));
   if (next && e.target.isConnected && $('#dialog').open) { await next(); return; }
   if (e.target.isConnected) $('#dialog').close();
   await render();notice('Changes saved.');
 }
 catch(err){$('#form-error').textContent=err.message;}finally{btn.disabled=false;}};
}
const profileFields = [
 ['program','Program / course','text',100], ['section','Class / section','text',50],
 ['academic_year','Academic year','text',30], ['phone','Student phone','tel',32],
 ['birth_date','Date of birth','date',10], ['address','Address','text',500],
 ['guardian_name','Parent / guardian name','text',100], ['guardian_phone','Parent / guardian phone','tel',32]
];
function showProfile(s) {
 const fields = [['roll','Roll number'],['department','Department'],['semester','Semester'],['email','Email address'],
                 ...profileFields,['joined','Registered on']];
 modal(s.name, '<details><summary>Student information</summary><dl>'+fields.map(([key,label])=>`<dt>${label}</dt><dd>${esc(s[key] || '—')}</dd>`).join('')+'</dl></details><h3 class="mt-3">Attendance history</h3><div id="student-history" role="status">Loading…</div>');
 const target=$('#student-history');
 api('attendance?student_id='+s.id).then(records=>{
   target.innerHTML=table(['Date','Class','Time','Arrival','Method'],records.map(r=>
     `<tr><td>${esc(r.day)}</td><td>${esc(r.class_name)}</td><td>${esc(r.time)}</td><td>${esc(r.arrival)}</td><td>${esc(r.method)}</td></tr>`),'No check-ins recorded for this student.');
 }).catch(err=>{target.textContent=err.message;});
}
function missingCheckins(){
 modal('Missing check-ins',`<label>Attendance date<input id="missing-date" type="date" value="${summary.date}" max="${summary.date}"></label>
 <p class="sub">Students registered by this date who had no check-in in any class.</p>
 <div id="missing-list" role="status"></div>`);
 const input=$('#missing-date'), target=$('#missing-list');
 let requestNumber=0;
 async function load(){
   const current=++requestNumber;
   if(!input.value || !input.validity.valid){target.textContent='Select today or an earlier date.';return;}
   target.textContent='Loading…';
   try{
     const missing=await api('attendance/missing?date='+encodeURIComponent(input.value));
     if(current!==requestNumber)return;
     target.innerHTML=`<p class="sub">${missing.length} students without a check-in</p>`+
       table(['Student','Department','Semester'],missing.map(r=>
         `<tr><td>${person(r)}</td><td>${esc(r.department)}</td><td>${esc(r.semester)}</td></tr>`),'No missing check-ins for this date.');
   }catch(err){if(current===requestNumber)target.textContent=err.message;}
 }
 input.onchange=load;load();
}
function editStudent(s={}){
 const fields=[['name','Full name','text'],['roll','Roll number','text'],['department','Department','text'],['semester','Semester','number'],['email','Email address','email']].map(([key,label,type])=>
 `<label>${label}<input required name="${key}" type="${type}" ${type==='number'?'min="1" max="12"':'maxlength="'+(key==='email'?254:100)+'"'} value="${esc(s[key])}"></label>`).join('');
 const optional = profileFields.map(([key,label,type,limit])=>
   `<label>${label}<input name="${key}" type="${type}" maxlength="${limit}" value="${esc(s[key])}"></label>`).join('');
 const details = `<details class="wide"><summary>Additional student information (optional)</summary><div class="gridform">${optional}</div></details>`;
 form(s.id?'Edit student':'Register student',fields+details+`<label class="wide"><input type="checkbox" name="consent" ${s.consent?'checked':''}> The student explicitly consents to local face capture and recognition for attendance.</label><p class="wide sub">Withdrawing consent erases this student’s samples and the shared model. Retrain for remaining participants.</p>`,async f=>{
 const data=Object.fromEntries(f);data.consent=f.has('consent');const saved=await api('students'+(s.id?'/'+s.id:''),s.id?'PATCH':'POST',data);
 if (!s.id && data.consent) return () => registrationCapture(saved);
 });
 if (!s.id) {
   const box = $('#entry [name=consent]');
   box.onchange = () => $('#entry button').textContent = box.checked ? 'Save and capture face' : 'Save';
 }
}
async function registrationCapture(student) {
 const dialog = $('#dialog');
 $('#modal-title').textContent = 'Record face for ' + student.name;
 $('#modal-body').innerHTML = `<p>Student saved. Face the camera and turn slightly between samples.</p>
 <div class="camera"><video id="video" autoplay playsinline muted></video></div>
 <p id="scan-status" class="sub" role="status">Waiting for camera permission…</p>
 <div class="tools"><button id="retry" hidden>Retry capture</button><button id="finish">Finish later</button></div>`;
 const retry = $('#retry'), finish = $('#finish'), status = $('#scan-status');
 let samplesReady = false;
 dialog.addEventListener('close', () => { stopCamera(); $('#modal-body').replaceChildren(); render(); }, {once:true});
 finish.onclick = () => dialog.close();
 async function captureAndTrain() {
   retry.hidden = true;
   try {
     if (!samplesReady) samplesReady = Boolean(await startCamera(true, student.id));
     if (!dialog.open || !status.isConnected) return;
     if (samplesReady) {
       status.textContent = 'Samples saved. Training the face model…';
       await api('model/train','POST');
       status.textContent = 'Face recorded. This student is ready for attendance.';
       finish.textContent = 'Done';
       return;
     }
   } catch (err) { status.textContent = err.message; }
   retry.textContent = samplesReady ? 'Retry training' : 'Retry capture';
   retry.hidden = false;
 }
 retry.onclick = captureAndTrain;
 await captureAndTrain();
}
function classOptions(){
 return summary.classes.map(c=>`<option value="${c.id}">${esc(c.name)}${c.start_time?' · '+esc(c.start_time):''}</option>`).join('');
}
function importRoster(){
 const template = 'data:text/csv;charset=utf-8,'+encodeURIComponent('name,roll,department,semester,email\n');
 form('Import students',`<p class="wide">Upload a UTF-8 CSV or the first worksheet of an Excel workbook. Each student needs a unique roll number. Face consent is collected individually after import.</p>
 <a class="wide" download="student-template.csv" href="${template}">Download CSV template</a>
 <label class="wide">Student file<input type="file" required name="file" accept=".csv,.xlsx"></label>`,async fields=>{
   const result=await api('students/import','POST',fields);
   return async()=>{$('#dialog').close();await render();notice(result.imported+' students imported.');};
 });
}
function manual(){
 if(!roster.length){notice('Register a student first.');return;}
 form('Manual check-in',`<label class="wide">Student<select name="student">${roster.map(s=>`<option value="${s.id}">${esc(s.name)} · ${esc(s.roll)}</option>`).join('')}</select></label><label class="wide">Class<select name="class_id">${classOptions()}</select></label><label class="wide">Arrival time<input type="time" name="time"></label><label class="wide">Attendance date<input required name="date" type="date" value="${summary.date}" max="${summary.date}"></label>`,async f=>{
 const r=await api('attendance','POST',{student_id:Number(f.get('student')),date:f.get('date'),class_id:Number(f.get('class_id')),time:f.get('time')});if(!r.recorded)throw Error('This student already has attendance for this class on that date.');
 });
}
function stopCamera(){cameraRun++;stream?.getTracks().forEach(t=>t.stop());stream=null;if($('#video'))$('#video').srcObject=null;}
function scanner(){
 const options=roster.filter(s=>s.consent).map(s=>`<option value="${s.id}">${esc(s.name)} · ${esc(s.roll)} (${s.samples} samples)</option>`).join('');
 $('#content').innerHTML=heading('Face scanner',demo?'Read-only preview using synthetic attendance records.':'Scan one consenting student at a time.')+
 `<div class="scan-layout"><section class="cardx"><div class="camera"><canvas class="face-art" aria-hidden="true"></canvas><video id="video" autoplay playsinline muted></video></div><p id="scan-status" class="sub" role="status">${demo?'Camera disabled in demo mode.':'Camera is off.'}</p></section><section class="cardx"><p class="overline">SCANNER CONTROLS</p><h2>Attendance scan</h2><p class="sub">Matches record one check-in per student, class and day.</p>${demo?'':('<label>Class<select id="scan-class">'+classOptions()+'</select></label><label>Scan mode<select id="scan-mode"><option value="continuous">Continuous attendance</option><option value="single">Stop after one recognized student</option></select></label><div class="tools">'+action('scan','Start scan','primary')+action('stop','Stop')+'</div>')}<hr><h2>Face enrollment</h2><p class="sub">Capture at least five samples per student with slight changes in angle, then train the model.</p>${demo?'':`<label>Consenting student<select id="subject"><option value="">Select student</option>${options}</select></label><div class="tools">${action('capture','Capture samples')}${action('train','Train model')}</div>`}</section></div>`;
 drawFace($('.face-art'));
 if ($('#subject') && enrollmentStudent) {
   $('#subject').value = enrollmentStudent;
   enrollmentStudent = '';
   document.querySelector('[data-action=capture]').focus();
 }
 if($('#scan-class'))$('#scan-class').onchange=()=>{stopCamera();$('#scan-status').textContent='Class changed. Start a new scan.';};
 if($('#subject'))$('#subject').onchange=()=>{stopCamera();$('#scan-status').textContent='Camera is off.';};
}
async function startCamera(enroll, registrationId){
 stopCamera();const token=cameraRun, sid=registrationId || $('#subject').value,video=$('#video'),status=$('#scan-status');
 const scanClass = enroll ? null : $('#scan-class').value;
 if(enroll&&!sid)throw Error('Select a consenting student.');
 if(!navigator.mediaDevices?.getUserMedia)throw Error('Open this workspace on localhost to use the camera.');
 try{
 if (!enroll) {
   status.textContent='Checking face model…';
   // Earlier servers validate model readiness on the recognition request itself.
   const model=await api('model/status').catch(err=>{
     if(err.status===404)return {ready:true};
     throw err;
   });
   if(token!==cameraRun)return;
   if(!model.ready){status.textContent='Train the face model before starting attendance.';return;}
 }
 const camera=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480}},audio:false});
 if(token!==cameraRun){camera.getTracks().forEach(t=>t.stop());return;}
 stream=camera;video.srcObject=camera;await video.play();
 status.textContent=enroll?'Capturing samples…':'Scanning…';
 const canvas=document.createElement('canvas');let captured=0;
 while(token===cameraRun){
 canvas.width=640;canvas.height=Math.round(640*video.videoHeight/video.videoWidth);
 canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
 const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.85));
 if(token!==cameraRun)break;
 try{const r=await api(enroll?'students/'+sid+'/samples':'recognize?class_id='+encodeURIComponent(scanClass),'POST',blob);
 if(token!==cameraRun)break;
 status.textContent=enroll?`${r.samples} samples saved. Vary the angle slightly.`:r.matched?`${r.name} · ${r.roll} · ${r.recorded?'Checked in':'Already checked in for this class'} · ${r.arrival}`:'Unknown face. No attendance recorded.';
 if(!enroll && r.matched && $('#scan-mode').value==='single'){
   stopCamera();status.textContent+=' · Camera off.';return;
 }
 if(enroll && (++captured>=8||r.samples>=30)){stopCamera();if(registrationId)return r.samples;roster=await api('students');if(view==='Face scanner'){scanner();$('#scan-status').textContent=`${r.samples} samples saved. Train the model to use them.`;}break;}
 }catch(err){
   if(token!==cameraRun)break;
   const transient=err instanceof TypeError || err.status>=500 || err.status===429;
   if(err.status===400){status.textContent=err.message;}
   else if(!enroll && transient){status.textContent='Connection interrupted. Retrying attendance scan…';}
   else{stopCamera();status.textContent=err.message;break;}
 }
 await new Promise(resolve=>setTimeout(resolve,850));
 }
 }catch(err){if(token!==cameraRun)return;stopCamera();status.textContent=err.name==='NotAllowedError'?'Permission denied. Allow the camera in browser site settings and macOS Privacy & Security.':err.name==='NotFoundError'?'No camera found. Connect a webcam or use manual check-in.':err.message;}
}
async function render(){
 const id=++pageRun;stopCamera();chart?.destroy();chart=null;
 view=decodeURIComponent(location.hash.slice(1))||'Overview';if(!pages.includes(view))view='Overview';
 $('#crumb').textContent=view;document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===view));
 $('#content').innerHTML='<div class="loading">Loading workspace…</div>';
 try{
 const data=await Promise.all([api('dashboard'),api('students'),['Overview','Attendance','Database'].includes(view)?api('attendance'):Promise.resolve([])]);
 if(id!==pageRun)return;[summary,roster,rows]=data;
 ({Overview:overview,Students:directory,Database:databasePage,Attendance:historyPage,'Face scanner':scanner})[view]();
 }catch(err){if(id===pageRun)$('#content').textContent=err.message;}
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button');if(!b)return;
 if(b.dataset.page){location.hash=b.dataset.page;return;}
 if(!b.dataset.action)return;
 const [cmd,key]=b.dataset.action.split(':');
 try{
 switch(cmd){
 case 'chart':plot(key);break;
 case 'scanner':location.hash='Face scanner';break;
 case 'history':location.hash='Attendance';break;
 case 'newclass':
   form('Add class','<label class="wide">Class or subject name<input name="name" required maxlength="100"></label><label class="wide">Start time<input type="time" name="start_time" required></label>',async f=>{await api('classes','POST',Object.fromEntries(f));});
   break;
 case 'import':importRoster();break;
 case 'add':editStudent();break;
 case 'missing':missingCheckins();break;
 case 'profile':showProfile(roster.find(s=>s.id===Number(key)));break;
 case 'edit':editStudent(roster.find(s=>s.id===Number(key)));break;
 case 'enroll':enrollmentStudent=key;location.hash='Face scanner';break;
 case 'password':
   form('Change password',
     '<label class="wide">Current password<input name="current" type="password" autocomplete="current-password" required></label>'+
     '<label class="wide">New password (at least 5 characters, starting with a capital letter and including a symbol such as ! or @)<input name="new" type="password" autocomplete="new-password" required minlength="5"></label>'+
     '<label class="wide">Confirm new password<input name="confirmation" type="password" autocomplete="new-password" required></label>'+
     '<p class="wide sub">After saving, sign in with your new password.</p>',
     async fields=>{
       await api('account/password','POST',Object.fromEntries(fields));
       return () => location.replace('/login');
     });
   break;
 case 'manual':manual();break;
 case 'delete':case 'correct':
 if(confirm(cmd==='delete'?'Delete this student, their facial data and attendance records?':'Remove this check-in? Use Manual check-in to record the correct student or date.')){
 await api((cmd==='delete'?'students/':'attendance/')+key,'DELETE');await render();notice('Record removed.');}break;
 case 'scan':case 'capture':await startCamera(cmd==='capture');break;
 case 'stop':stopCamera();$('#scan-status').textContent='Camera is off.';break;
 case 'train':stopCamera();b.disabled=true;$('#scan-status').textContent='Training model…';try{const r=await api('model/train','POST');$('#scan-status').textContent=`Trained on ${r.samples} samples from ${r.students} students.`;}catch(err){$('#scan-status').textContent=err.message;}finally{b.disabled=false;}break;
 }
 }catch(err){notice(err.message);}
});
$('#dismiss').onclick=()=>$('#dialog').close();
document.body.classList.toggle('dark',localStorage.getItem('theme')==='dark');
$('#theme').onclick=()=>{const dark=document.body.classList.toggle('dark');localStorage.setItem('theme',dark?'dark':'light');if(chart)plot(document.querySelector('.seg .on').textContent);};
window.addEventListener('hashchange',render);window.addEventListener('pagehide',stopCamera);render();
