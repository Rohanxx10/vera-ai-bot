"""Optional manual test page: GET /test. Same origin as the API, so no CORS setup is needed.
It only calls the bot's own endpoints. Not used by the judge."""

TEST_PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Vera bot: test chat</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--text:#1b1f24;--muted:#667085;--line:#d9dde3;--accent:#0b7a53;--me:#dcf3e8;--bot:#eef0f4}
@media (prefers-color-scheme:dark){:root{--bg:#14171b;--card:#1d2127;--text:#e8eaed;--muted:#9aa3ad;--line:#333a43;--accent:#3ecf93;--me:#1f4636;--bot:#2a3038}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.45 system-ui,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1000px;margin:0 auto;padding:16px;display:grid;grid-template-columns:340px 1fr;gap:16px}
@media (max-width:820px){.wrap{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
h1{font-size:18px;margin:0 0 4px}h2{font-size:14px;margin:0 0 10px}
label{display:block;font-size:12px;color:var(--muted);margin:8px 0 3px}
input,select,textarea,button{width:100%;padding:8px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--text);font:inherit}
button{background:var(--accent);color:#fff;border:0;font-weight:600;cursor:pointer;margin-top:12px}
button.sec{background:transparent;color:var(--text);border:1px solid var(--line)}
.row{display:grid;grid-template-columns:1fr 1fr;gap:8px}
#chat{height:430px;overflow-y:auto;display:flex;flex-direction:column;gap:8px;padding:6px 2px}
.b{max-width:85%;padding:9px 12px;border-radius:12px;white-space:pre-wrap;word-break:break-word}
.bot{background:var(--bot);align-self:flex-start}.me{background:var(--me);align-self:flex-end}
.sys{align-self:center;color:var(--muted);font-size:12px;text-align:center}
.why{display:block;margin-top:6px;font-size:11px;color:var(--muted)}
.send{display:grid;grid-template-columns:1fr 90px;gap:8px;margin-top:10px}.send button{margin-top:0}
.quick{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.quick button{width:auto;margin:0;padding:5px 9px;font-weight:400;font-size:12px}
.muted{color:var(--muted);font-size:12px}
</style></head><body>
<div class="wrap">
 <div class="card">
  <h1>1. Shop data</h1><div class="muted">Fill this in, then click the button. The bot writes the first message.</div>
  <label>Owner first name</label><input id="owner" value="Asha">
  <label>Shop name</label><input id="shop" value="Test Dental">
  <div class="row"><div><label>Category</label>
   <select id="cat"><option>dentists</option><option>gyms</option><option>salons</option><option>pharmacies</option><option>restaurants</option></select></div>
   <div><label>Language</label><select id="lang"><option value="en">English</option><option value="hi,en">Hindi + English</option></select></div></div>
  <div class="row"><div><label>Views (30d)</label><input id="views" type="number" value="1000"></div>
   <div><label>Calls (30d)</label><input id="calls" type="number" value="20"></div></div>
  <label>CTR % (shop)</label><input id="ctr" type="number" step="0.1" value="2">
  <label>Why message now? (trigger)</label>
  <select id="kind">
   <option value="perf_dip">Performance dip</option><option value="perf_spike">Performance spike</option>
   <option value="renewal_due">Plan renewal due</option><option value="review_theme_emerged">Review theme</option>
   <option value="milestone_reached">Milestone reached</option><option value="dormant_with_vera">Quiet merchant</option></select>
  <div id="tf"></div>
  <button id="start">Send shop data and start chat</button>
  <button class="sec" id="reset">Clear everything on the bot</button>
 </div>
 <div class="card">
  <h1>2. Chat (you are the shop owner)</h1>
  <div class="muted" id="status">Not started.</div>
  <div id="chat"></div>
  <div class="send"><input id="msg" placeholder="Type the owner's reply..." disabled><button id="go" disabled>Send</button></div>
  <div class="quick" id="quick"></div>
 </div>
</div>
<script>
// ---- payload builders (pure) ----
const TRIGGER_FIELDS={
 perf_dip:[["metric","Metric","calls"],["delta","Drop %","40"],["window","Window","7d"]],
 perf_spike:[["metric","Metric","views"],["delta","Rise %","35"],["window","Window","7d"],["driver","Likely driver","weekend offer"]],
 renewal_due:[["plan","Plan","Pro"],["days","Days left","12"],["amount","Renewal amount (Rs)","4999"]],
 review_theme_emerged:[["theme","Theme","long wait time"],["occ","Reviews in 30d","6"],["trend","Trend","rising"]],
 milestone_reached:[["metric","Metric","reviews"],["now","Value now","92"],["ms","Milestone","100"]],
 dormant_with_vera:[["days","Days since last chat","45"],["topic","Last topic","offer post"]]};
function triggerPayload(kind,v){
 const n=x=>Number(v[x]);
 if(kind==="perf_dip")return{metric:v.metric,delta_pct:-n("delta")/100,window:v.window};
 if(kind==="perf_spike")return{metric:v.metric,delta_pct:n("delta")/100,window:v.window,likely_driver:v.driver};
 if(kind==="renewal_due")return{plan:v.plan,days_remaining:n("days"),renewal_amount:n("amount")};
 if(kind==="review_theme_emerged")return{theme:v.theme,occurrences_30d:n("occ"),trend:v.trend};
 if(kind==="milestone_reached")return{metric:v.metric,value_now:n("now"),milestone_value:n("ms")};
 return{days_since_last_merchant_message:n("days"),last_topic:v.topic};}
function buildContexts(f,sid,nowIso,expIso){
 const mid="m_"+sid,tid="t_"+sid;
 const sal=f.cat==="dentists"?["Dr. {first_name}"]:["{first_name}"];
 return{mid,tid,list:[
  {scope:"category",context_id:f.cat,version:1,payload:{slug:f.cat,voice:{tone:f.cat==="dentists"?"peer_clinical":"warm_practical",vocab_taboo:["miracle","guaranteed"],salutation_examples:sal},peer_stats:{avg_ctr:0.03},digest:[]},delivered_at:nowIso},
  {scope:"merchant",context_id:mid,version:1,payload:{merchant_id:mid,category_slug:f.cat,identity:{name:f.shop,owner_first_name:f.owner,languages:f.lang.split(",")},performance:{views:+f.views,calls:+f.calls,ctr:+f.ctr/100},offers:[]},delivered_at:nowIso},
  {scope:"trigger",context_id:tid,version:1,payload:{id:tid,scope:"merchant",kind:f.kind,merchant_id:mid,customer_id:null,payload:triggerPayload(f.kind,f.tv),urgency:3,suppression_key:f.kind+":"+mid+":w1",expires_at:expIso},delivered_at:nowIso}]};}
// ---- UI ----
if(typeof document!=="undefined"){
const $=id=>document.getElementById(id);
let st=null,turn=2;
function drawFields(){const k=$("kind").value;$("tf").innerHTML=TRIGGER_FIELDS[k].map(([id,l,d])=>`<label>${l}</label><input data-tf="${id}" value="${d}">`).join("");}
$("kind").onchange=drawFields;drawFields();
function bubble(t,c,why){const d=document.createElement("div");d.className="b "+c;d.textContent=t;
 if(why){const w=document.createElement("span");w.className="why";w.textContent="why: "+why;d.appendChild(w);}
 $("chat").appendChild(d);$("chat").scrollTop=1e9;}
function sys(t){const d=document.createElement("div");d.className="sys";d.textContent=t;$("chat").appendChild(d);$("chat").scrollTop=1e9;}
async function api(m,p,b){const r=await fetch(p,{method:m,headers:{"Content-Type":"application/json"},body:b?JSON.stringify(b):undefined});
 let j={};try{j=await r.json()}catch(e){}return{code:r.status,json:j};}
function enable(on){$("msg").disabled=!on;$("go").disabled=!on;}
$("start").onclick=async()=>{
 $("chat").innerHTML="";enable(false);
 const tv={};document.querySelectorAll("[data-tf]").forEach(e=>tv[e.dataset.tf]=e.value);
 const f={owner:$("owner").value,shop:$("shop").value,cat:$("cat").value,lang:$("lang").value,views:$("views").value,calls:$("calls").value,ctr:$("ctr").value,kind:$("kind").value,tv};
 const sid=Date.now().toString(36);const now=new Date();
 const c=buildContexts(f,sid,now.toISOString(),new Date(now.getTime()+864e5*30).toISOString());
 for(const x of c.list){const r=await api("POST","/v1/context",x);
  if(r.code!==200&&r.code!==409){sys("Context rejected ("+r.code+"): "+JSON.stringify(r.json));return;}}
 sys("Shop data sent (category, merchant, trigger). Asking the bot for the first message...");
 const t=await api("POST","/v1/tick",{now:now.toISOString(),available_triggers:[c.tid]});
 const a=(t.json.actions||[])[0];
 if(!a){sys("The bot chose to send nothing for this trigger (it needs enough detail in the trigger fields).");$("status").textContent="No message.";return;}
 st={conv:a.conversation_id,mid:a.merchant_id,cust:a.customer_id||null};turn=2;
 bubble(a.body,"bot","trigger "+a.trigger_id+" | cta "+a.cta+" | "+(a.rationale||"").slice(0,160));
 $("status").textContent="Conversation: "+st.conv;enable(true);$("msg").focus();};
async function reply(text){
 if(!st||!text.trim())return;bubble(text,"me");$("msg").value="";
 const r=await api("POST","/v1/reply",{conversation_id:st.conv,merchant_id:st.mid,customer_id:st.cust,from_role:"merchant",message:text,received_at:new Date().toISOString(),turn_number:turn});turn+=2;
 const j=r.json;
 if(j.action==="send")bubble(j.body,"bot","cta "+j.cta+" | "+(j.rationale||""));
 else if(j.action==="wait")sys("Bot waits "+j.wait_seconds+" seconds. ("+(j.rationale||"")+")");
 else if(j.action==="end"){sys("Bot ended the conversation. ("+(j.rationale||"")+")");enable(false);}
 else sys("HTTP "+r.code+": "+JSON.stringify(j));}
$("go").onclick=()=>reply($("msg").value);
$("msg").onkeydown=e=>{if(e.key==="Enter")reply($("msg").value);};
["Ok lets do it","what will it cost?","Thank you for contacting us. Our team will respond shortly.","mujhe thoda time chahiye","not interested"].forEach(q=>{
 const b=document.createElement("button");b.className="sec";b.textContent=q.length>26?q.slice(0,24)+"...":q;b.onclick=()=>reply(q);$("quick").appendChild(b);});
$("reset").onclick=async()=>{const r=await api("POST","/v1/teardown");sys("Bot state cleared ("+r.code+").");enable(false);st=null;};
}
</script></body></html>
"""
