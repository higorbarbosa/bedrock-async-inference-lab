const $=id=>document.getElementById(id), show=(id,text)=>$(id).textContent=text;
let token,config,last,chosen,timer,busy=false;
const sample=$('report').value;
const size=()=>show('size',new Blob([$('report').value]).size.toLocaleString('en-US')+' bytes · maximum 1,500,000');
size();
$('report').oninput=size;
$('file').onchange=async()=>{
 const file=$('file').files[0];
 if(!file)return;
 if(file.size>1500000)return show('err','Choose a smaller file.');
 $('report').value=await file.text();size();
};
$('sample').onclick=()=>{
 $('file').value='';
 $('report').value=sample+'\n'+'Attachment index. Synthetic entry only.\n'.repeat(30000);size();
};
async function api(path,body){
 const response=await fetch(config.Api+'/lab/jobs'+path,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 const data=await response.json();
 if(!response.ok)throw Error(response.status+' · '+(data.error||data.message||'Check logs'));
 data.http=response.status;return data;
}
const el=(tag,v)=>{const e=document.createElement(tag);e.textContent=v;return e};
function detail(r){
 if(!r)return;
 show('state',r.status);
 const top=el('code',r.key+' · '+r.size.toLocaleString('en-US')+' bytes');
 const meta=el('small','Attempt '+r.attempt+'   /   '+(r.elapsed?r.elapsed+' ms from receipt to summary':'No summary yet')+'   /   EventBridge '+(r.published?'accepted':'pending'));
 const body=el('div',r.summary|| (r.reason?'Processing stopped · '+r.reason:'Awaiting processing…'));body.className='soft';
 $('result').replaceChildren(top,meta,body);
}
async function refresh(){
 try{
 const {rows,counts}=await api('');
 $('stats').replaceChildren(...['INBOX','ACTIVE','FAILED','REVIEW','MAILBOX'].map((k,i)=>{
 const c=el('div','');c.className='card';c.append(el('small',['Inbox · available','In flight','Dead-letter queue','Manual review','SNS mailbox'][i]),el('b',counts[k]));return c}));
 show('time','Updated '+new Date().toLocaleTimeString('en-US'));
 show('total',rows.length+' jobs');
 $('rows').replaceChildren(...rows.map(r=>{
 const tr=el('tr',''),td=el('td',''),btn=el('button',r.pk);
 btn.onclick=async()=>{chosen=r.pk;detail((await api('/'+chosen)).row)};
 td.append(btn);tr.append(td,...[r.mode,r.status,r.attempt,r.elapsed?r.elapsed+' ms':'—'].map(v=>el('td',v)));return tr}));
 detail(rows.find(r=>r.pk===chosen)||rows[0]);
 }catch(e){show('err',e.message)}
}
$('auth').onsubmit=async e=>{
 e.preventDefault();
 try{
 config=await (await fetch('/config.json')).json();
 const a=await fetch('https://cognito-idp.us-east-1.amazonaws.com/',{method:'POST',headers:{'Content-Type':'application/x-amz-json-1.1','X-Amz-Target':'AWSCognitoIdentityProviderService.InitiateAuth'},body:JSON.stringify({AuthFlow:'USER_PASSWORD_AUTH',ClientId:config.Client,AuthParameters:{USERNAME:$('user').value,PASSWORD:$('pass').value}})});
 $('pass').value='';
 if(!a.ok)throw Error('Check your lab credentials.');
 token=(await a.json()).AuthenticationResult.AccessToken;
 $('login').hidden=true;$('desk').hidden=$('out').hidden=false;show('err','');await refresh();
 }catch(e){show('err',e.message)}
};
async function submit(repeat){
 if(busy)return;
 busy=true;$('send').disabled=$('repeat').disabled=true;
 if(!repeat)last={text:$('report').value,mode:$('mode').value,id:'cl-'+crypto.randomUUID().slice(0,8)};
 chosen=last.id;show('err','');show('receipt','Submitting '+last.id+'…');
 try{
 const start=performance.now(),res=await api('',last);
 show('receipt','HTTP '+res.http+' · '+Math.round(performance.now()-start)+' ms · '+res.id+' · '+(res.duplicate?'Duplicate · ':'')+res.status);
 await refresh();
 }catch(e){show('receipt',e.message)}
 finally{busy=false;$('send').disabled=$('repeat').disabled=false}
}
$('send').onclick=()=>submit(false);
$('repeat').onclick=()=>submit(true);
$('refresh').onclick=refresh;
$('out').onclick=()=>location.reload();
$('auto').onclick=()=>{if(timer){clearInterval(timer);timer=null}else timer=setInterval(refresh,3000);show('auto','Auto refresh '+(timer?'on':'off'))};
