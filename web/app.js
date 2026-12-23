"use strict";
const $ = id => document.getElementById(id);
const paths = {
  plus:"M12 5v14M5 12h14", x:"M6 6l12 12M18 6 6 18", arrow:"M12 20V4M5 11l7-7 7 7",
  next:"M4 12h16m-7-7 7 7-7 7", down:"m6 9 6 6 6-6", menu:"M3 6h18M3 12h18M3 18h18",
  building:"M3 21h18M5 21V4l10-2v19m0-12 5 2v10M9 8h2m-2 4h2m-2 4h2",
  chat:"M4 4h16a1 1 0 0 1 1 1v12H9l-6 4V5a1 1 0 0 1 1-1ZM7 9h10m-10 4h6",
  download:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",
  panel:"M3 4h18v16H3zM14 4v16M7 9h3m-3 4h3", check:"m4 12 5 5L20 6",
  people:"M3 21v-2a6 6 0 0 1 12 0v2M9 3a4 4 0 1 0 .01 0M16 4a4 4 0 0 1 0 7m1 3a6 6 0 0 1 4 6",
  clock:"M12 3A9 9 0 1 0 12.01 3M12 7v5l3 2",
  calendar:"M4 5h16v16H4zM8 3v4m8-4v4M4 10h16m-12 5h3",
  wallet:"M20 8H5a2 2 0 0 1-2-2v12a2 2 0 0 0 2 2h15V8ZM3 6a2 2 0 0 1 2-2h12v4M21 12h-6v4h6z",
  mic:"M10 16 4 22l-2-2 6-7m0-1a7 7 0 1 1 4 4Zm3-8 9 9",
  book:"M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  sliders:"M3 7h5m4 0h9M3 17h10m4 0h4M8 5h4v4H8zM13 15h4v4h-4z",
  spark:"m12 2 2.8 7.2L22 12l-7.2 2.8L12 22l-2.8-7.2L2 12l7.2-2.8Z",
  box:"M3 7 12 2l9 5v10l-9 5-9-5zm0 0 9 5 9-5m-9 5v10M7.5 4.5l9 5",
  pin:"M19 10q0 5-7 12-7-7-7-12a7 7 0 1 1 14 0M12 7a3 3 0 1 0 .01 0",
  tools:"M8 5 2 12l6 7M16 5l6 7-6 7M14 3l-4 18"
};
const icon = name => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach(el=>el.innerHTML=icon(el.dataset.icon));
const esc = s => String(s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const money = n => "¥" + n.toLocaleString("zh-CN");
const empty = {id:null, brief:{}, version:0, history:[], plan:null};
let moreSessions=false, sessionKey="session";
let panel="overview", previousRequest=null;
let current=empty, config, busy=false, timer, sessions=[];
const examples=[
 ["mic","校园分享会","周六下午","30 人","500","周六下午办一场30人的分享会，需要投影，预算500元，每人一份标准包。"],
 ["book","主题读书会","周五晚上","18 人","300","周五晚上办18人室内读书会，预算300元，用基础包。"],
 ["people","户外班级团建","周日上午","48 人","800","周日上午办48人户外班级团建，预算800元，标准包。"]
];
const labels = {event:"活动类型",day:"活动日期",slot:"活动时段",people:"参加人数",budget:"活动预算"};
const names = {find_venues:"场地筛选",calculate_budget:"预算核算",compare_packages:"套餐比价",alternate_times:"备选时段"};
const routes = {revise:"按条件核算",revise_event:"更新方案",compare_plans:"比较套餐",show_catalog:"查价目表",read_plan:"读取方案"};
Object.assign(routes,{preview:"查看策划书",ideas:"生成创意",proposal:"撰写策划书",adopt:"采用创意",staff:"安排分工",venue:"选择场地"});
const modeLabel={direct:"程序处理",local:"本地规则模式",model:"大模型模式",incomplete:"模型配置不完整"};

function notify(text) {
  clearTimeout(timer);
  $("notice").textContent=text;
  $("notice").hidden=false;
  timer=setTimeout(()=>$("notice").hidden=true,5200);
}
function summary({id,title,updated,version}){return {id,title,updated,version};}
function renderFeed(){
  const earlier=current.history_before?'<button class="link more-history" data-act="earlier">加载更早的对话</button>':"";
  const latest={
    concepts:current.history.findLastIndex(t=>t.concepts),
    document:current.history.findLastIndex(t=>t.document)
  };
  $("feed").innerHTML=current.history.length?earlier+current.history.map((pair,i)=>bubble(pair,i,latest)).join(""):welcome();
}
async function loadMore(kind){
  if(busy)return;
  lock(true);
  try{
    if(kind==="sessions"){
      const page=await plannerClient.sessions(sessions.length);
      const known=new Set(sessions.map(s=>s.id));
      sessions.push(...page.rows.filter(s=>!known.has(s.id)));
      moreSessions=page.more;
      historyList();
      return;
    }
    const older=await plannerClient.read(current.id,current.history_before);
    if(older.version!==current.version){notify("会话已更新，请刷新后再加载。");return;}
    const feed=$("feed"), height=feed.scrollHeight, top=feed.scrollTop;
    current.history=older.history.concat(current.history);
    current.history_before=older.history_before;
    renderFeed();
    feed.scrollTop=top+feed.scrollHeight-height;
  }catch(e){notify(e.message);}finally{lock(false);}
}
function historyList() {
  // A reopened activity may be older than the first page. Keep the offset independent.
  const visible=current.id && !sessions.some(s=>s.id===current.id)?[summary(current),...sessions]:sessions;
  $("sessions").innerHTML=visible.length?visible.map(s=>`<button class="link ${s.id===current.id?"active":""}" data-id="${s.id}">${icon('chat')}<span>${esc(s.title)}</span></button>`).join(""):'<p>发送第一条消息后<br>可从这里继续策划</p>';
  if(moreSessions)$("sessions").insertAdjacentHTML("beforeend",'<button class="link more-history" data-act="more-sessions">更多活动</button>');
}

function welcome(){
  return `<div class="welcome">
    <div class="hero"><div class="kicker">${icon("spark")} 聚场 · 校园活动助手</div>
      <h2>想办一场什么活动？</h2><p>从一个想法开始，<br>把场地、预算和分工安排好。</p>
      <button data-act="ideas">帮我想创意 ${icon("next")}</button></div>
    <h3>快速开始 <span>选择模板，立即试算</span></h3>
    <div class="samples">${examples.map(([ic,title,day,size,budget],i)=>`
      <button data-example="${i}"><img src="./venues/${['A','D','C'][i]}.svg" alt="">
      <span><b>${title}</b><small>${day} · ${size}</small><strong>¥${budget} <em>预算</em>${icon("next")}</strong></span></button>`).join("")}</div>
    <button class="starter" data-act="form">${icon("sliders")}<span><b>自己填写活动条件</b><small>选好时间、人数与经费，查看合适的场地</small></span>${icon("next")}</button>
    </div>`;
}
function traceItem(tool){
  const a=tool.args, r=tool.result;
  let summary;
  if(tool.name==="find_venues"){
    summary=`${a.day}${a.slot}，${a.people} 人，${a.projector?"需要投影":"投影不限"}，${a.space==="不限"?"室内外不限":a.space}。\\n`+
      r.matches.map(m=>`${m.name} · ${m.seats} 座 · ${m.fee} 元`).join("\n")+
      (r.rejected.length?"\n排除场地\n"+r.rejected.map(m=>m.name+"　"+m.reasons.join("、")).join("\n"):"");
  }else if(tool.name==="calculate_budget"){
    summary=`场租 ${r.rent} + 固定物料 ${r.fixed} + ${a.pack} ${r.unit} × ${a.people} = ${r.total} 元\\n预算 ${a.budget} 元，${r.balance<0?"超出":"剩余"} ${Math.abs(r.balance)} 元`;
  }else if(tool.name==="alternate_times"){
    summary=r.map(m=>`${m.day}${m.slot}　${m.venue}　${m.total} 元`).join("\n");
  }else summary=r.map(m=>m.name+"　"+m.total+" 元").join("\n");
  return `<div class="trace"><b>${names[tool.name]}</b><code>${esc(tool.name)}</code><p>${esc(summary.replaceAll("\\n","\n"))}</p>
     <details><summary>原始参数与返回值</summary><pre>${esc(JSON.stringify({input:a,output:r},null,2))}</pre></details></div>`;
}
function bubble(pair, index, latest) {
  const decision=pair.route?`<div class="trace"><b>${pair.mode==="model"?["ideas","proposal"].includes(pair.route)?"模型生成":"模型选择":"执行操作"} · ${esc(routes[pair.route]||pair.route)}</b><code>${esc(pair.route)}</code><pre>${esc(JSON.stringify(pair.route_args||{}))}</pre></div>`:"";
  const elapsed=pair.mode==="model"&&pair.elapsed_ms!=null?` · ${(pair.elapsed_ms/1000).toFixed(1)} 秒`:"";
  const heading=pair.trace.length?`已调用 ${pair.trace.length} 个工具`:routes[pair.route]||"工具记录";
  return `<div class="user">${esc(pair.user)}</div><div class="assistant">
    <img src="./logo.svg" alt="" width="30" height="30"><div class="message"><b>聚场助手</b><small>${esc(pair.model||modeLabel[pair.mode])}${elapsed}</small>
    ${decision||pair.trace.length?`<details class="log"><summary>${icon('check')}${heading} <span>${pair.trace.map(t=>names[t.name]).join(" · ")}</span>${icon("down")}</summary>${decision}${pair.trace.map(traceItem).join("")}</details>`:""}
    <p>${esc(pair.text)}</p>${extras(pair,index,latest)}</div></div>`;
}
function row(name,value){return `<div class="row"><span>${name}</span><b>${value}</b></div>`}
function timeOptions(){
  const last=current.history.at(-1);
  const trace=last?.preview_only?[]:last?.trace||[];
  const choices=current.time_options||trace.find(t=>t.name==="alternate_times")?.result||[];
  if(!choices.length)return "";
  return `<section class="card"><h3>其他可用时段<span>点击改期</span></h3>
    ${choices.map(o=>`<button class="time-option" data-day="${esc(o.day)}" data-slot="${esc(o.slot)}" data-prompt="改到${esc(o.day+o.slot)}，其他要求不变。">
      <span>${esc(o.day+o.slot)} · ${esc(o.venue)}<small>预计 ${money(o.total)}，${o.balance<0?"超支":"剩余"} ${money(Math.abs(o.balance))}</small></span>${icon("next")}</button>`).join("")}</section>`;
}
function rightSide(){
  const b=current.brief, p=current.plan;
  if(!p) {
    const n=Object.keys(labels).filter(k=>k in b).length;
    const units={people:" 人",budget:" 元"};
    return `<section class="card"><h3>策划条件<span>${n} / 5</span></h3>
      <div class="progress"><div style="width:${n*20}%"></div></div>
      ${Object.entries(labels).map(([k,v],i)=>row(icon(["spark","calendar","clock","people","wallet"][i])+v,
        k in b?esc(b[k])+(units[k]||""):'<em>待填写</em>')).join("")}
      ${n===5?'<p class="bad">当前条件没有匹配的场地</p>':""}
      <button class="secondary" data-act="form">${icon('sliders')}${n?"调整活动条件":"填写活动条件"}</button></section>
      ${timeOptions()}${venueSpotlight()}`;
  }
  return dashboard(p);
}
function render(){
  historyList();
  $("failure").hidden=true;
  $("title").textContent=current.version?current.title:"策划工作台";
  $("saved").innerHTML=current.version?icon("check")+"已保存":"";
  $("export").disabled=!current.plan;
  renderFeed();
  if(!current.plan)panel="overview";
  $("details").innerHTML=rightSide();
  $("result").scrollTop=0;
  const p=current.plan;
  let suggestions=[];
  if(p){
    const cheaper=p.recommendation||p.options.filter(o=>o.balance>=0 && o.name!==p.settings.pack).at(-1)?.name;
    if(p.cost.balance<0 && cheaper) suggestions.push("换成"+cheaper);
    suggestions.push("对比套餐","查看活动流程","列出物料清单");
  }else if(current.version) suggestions=["查看价目表","自动选场地"];
  $("tips").innerHTML=(p?`<button data-act="document" class="priority">${icon("book")}${current.studio?.draft?"查看策划书":"生成策划书"}</button><button data-act="staff">人员分工</button>`:"")+suggestions.map(t=>`<button data-prompt="${t}">${t}</button>`).join("");
  if(p?.recommendation)$("tips").prepend($("tips").querySelector("[data-prompt]"));
  if(current.history.length) $("feed").scrollTop=$("feed").scrollHeight;
  if(current.id) localStorage.setItem(sessionKey,current.id);
}
function lock(value){
  busy=value;
  $("input").disabled=value;
  $("send").disabled=value;
  $("new").disabled=value;
}
async function savePage(data) {
  current=data;
  sessions=[summary(current),...sessions.filter(s=>s.id!==data.id)];
  render();
}
async function switchSession(id){
  if(busy) return;
  lock(true);
  try {
    if(!id && current.id && !current.version){$("input").focus();return;}
    panel="overview";previousRequest=null;
    if(id){
      current=await plannerClient.read(id);
      render();
    } else await savePage(await plannerClient.create());
    $("input").value="";
  } catch(e){notify(e.message);}
  finally{lock(false);$("shell").className="";}
}
async function send(text,action="chat",params={}){
  text=text.trim();
  if(!text||busy)return;
  lock(true);
  previousRequest={text,action,params};
  $("failure").hidden=true;
  if($("dialog").open)$("dialog").close();
  $("shell").className="";
  $("input").value="";
  if(!current.version)$("feed").innerHTML="";
  const start=performance.now();
  const pending={ideas:"正在构思三种活动玩法",proposal:"正在撰写策划书",staff:"正在安排分工",adopt:"正在保存创意",venue:"正在核算场地费用"}[action]||(config.mode==="model"?"模型正在处理需求":"正在核算方案");
  $("feed").insertAdjacentHTML("beforeend",`<div class="user">${esc(text)}</div><div class="pending"><i></i>${pending}<span id="elapsed"></span></div>`);
  const timerId=setInterval(()=>{
    const seconds=Math.floor((performance.now()-start)/1000);
    if($("elapsed"))$("elapsed").textContent=seconds+" 秒"+(seconds>=12?" · 服务响应较慢，请稍候":"");
  },1000);
  $("feed").scrollTop=$("feed").scrollHeight;
  try{
    if(!current.id)current=await plannerClient.create();
    const data=await plannerClient.submit(current,{text,action,params});
    const latest=data.history.at(-1);
    panel=latest?.route==="staff"?"team":"overview";
    await savePage(data);
    previousRequest=null;
    if(latest?.document)preview();
    if(latest?.route==="staff" && window.innerWidth<=1130)$("shell").className="plan";
  }catch(e){
    render();$("input").value=text;
    if(e.status===422) notify(e.message);
    else{
      $("failure").hidden=false;
      $("failureMsg").textContent=e.message;
      $("retry").hidden=e.status===409;
    }
  }finally{clearInterval(timerId);lock(false);if(window.innerWidth>760&&!$("dialog").open)$("input").focus();}
}
function modal(title,html,kind=""){
  $("dialog").className=kind;
  $("dialogTitle").textContent=title;
  $("dialogbody").innerHTML=html;
  if(!$("dialog").open)$("dialog").showModal();
  else $("dialog").querySelector("[data-act=dismiss]").focus({preventScroll:true});
  $("dialogbody").scrollTop=0;
}
function openForm(){
  const b={event:"分享会",day:"周六",slot:"下午",people:30,budget:500,...config.defaults,...current.brief,...current.plan?.settings};
  const select=(title,key,options)=>`<label>${title}<select name="${key}">${options.map(o=>`<option ${b[key]===o?"selected":""}>${o}</option>`).join("")}</select></label>`;
  const num=(title,k,min,max)=>`<label>${title}<input type="number" name="${k}" value="${b[k]}" min="${min}" max="${max}" required></label>`;
  modal("填写活动条件",`<form id="briefForm"><div class="grid">
    ${select("活动类型","event",Object.keys(config.events))}${select("物料套餐","pack",Object.keys(config.packs))}
    ${select("活动日期","day",Array.from("一二三四五六日",x=>"周"+x))}${select("活动时段","slot",["上午","下午","晚上"])}
    ${num("参加人数","people",1,10000)}${num("预算（元）","budget",0,10000000)}
    ${select("活动空间","space",["不限","室内","室外"])}
    ${select("投影设备","device",b.projector?["需要投影","无需投影"]:["无需投影","需要投影"])}
    <label>场地偏好<select name="venue">${["自动",...Object.keys(config.venues)].map(v=>
      `<option value="${v}" ${v===b.venue?"selected":""}>${esc(config.venues[v]?.name||"自动匹配")}</option>`).join("")}</select></label>
    </div><button class="primary">按条件核算</button></form>`);
  $("briefForm").onsubmit=e=>{
    e.preventDefault();
    const x=Object.fromEntries(new FormData(e.target));
    $("dialog").close();
    const changes={event:x.event,day:x.day,slot:x.slot,people:Number(x.people),budget:Number(x.budget),
      space:x.space,projector:x.device==="需要投影",pack:x.pack,venue:x.venue};
    const room=x.venue==="自动"?"自动选场地":"指定"+config.venues[x.venue].name;
    const text=`${x.day}${x.slot}办${x.people}人${x.event}，预算${x.budget}元，${x.space==="不限"?"室内外不限":x.space}，${x.device}，${x.pack}，${room}。`;
    send(text,"revise",{changes});
  };
}
function exportPlan(){
  const doc=sections().map(([title,lines],i)=>(i?"## ":"# ")+title+"\n\n"+lines.map(t=>"- "+t).join("\n")).join("\n\n");
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob(["\uFEFF",doc],{type:"text/markdown;charset=utf-8"}));
  a.download=current.title.replace(/[^a-zA-Z0-9\u4e00-\u9fa5]+/g,"-")+"策划方案.md";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000);
}
document.addEventListener("click",e=>{
  const t=e.target.closest("button,[data-act]");
  if(!t||t.disabled)return;
  if(t.dataset.act==="reload")return location.reload();
  if(busy && !["close","dismiss","menu","plan"].includes(t.dataset.act)){
    notify("正在处理上一项请求，请稍候。");return;
  }
  if(studioClick(t))return;
  if(t.dataset.id)return switchSession(t.dataset.id);
  if(t.dataset.example!==undefined)return send(examples[t.dataset.example].at(-1));
  if(t.dataset.day)return send(t.dataset.prompt,"revise",{changes:{day:t.dataset.day,slot:t.dataset.slot}});
  if(t.dataset.prompt?.startsWith("换成") && Object.hasOwn(config.packs,t.dataset.prompt.slice(2)))
    return send(t.dataset.prompt,"revise",{changes:{pack:t.dataset.prompt.slice(2)}});
  if(t.dataset.prompt)return send(t.dataset.prompt);
  switch(t.dataset.act){
    case "earlier":loadMore("history");break;
    case "more-sessions":loadMore("sessions");break;
    case "retry":{
      const r=previousRequest;
      if(r&&r.text===$("input").value)send(r.text,r.action,r.params);
      else send($("input").value);
      break;
    }
    case "hide-error":$("failure").hidden=true;break;
    case "new":switchSession();break;
    case "menu":$("shell").className="menu";break;
    case "plan":$("shell").className="plan";break;
    case "close":$("shell").className="";break;
    case "catalog":catalog();break;
    case "form":if(!busy)openForm();break;
    case "export":exportPlan();break;
    case "dismiss":$("dialog").close();break;
  }
});
$("box").onsubmit=e=>{e.preventDefault();send($("input").value);};
$("input").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(e.target.value);}};
async function init(){
  lock(true);
  try{
    const [settings,list]=await Promise.all([plannerClient.config(),plannerClient.sessions()]);
    config=settings;
    sessions=list.rows;
    moreSessions=list.more;
    if(config.account){
      sessionKey="session:"+config.account;
      $("account").textContent="账号 "+config.account;
    }
    $("mode").textContent=modeLabel[config.mode];
    const saved=localStorage.getItem(sessionKey);
    if(saved && (moreSessions || sessions.some(s=>s.id===saved))){
      try{current=await plannerClient.read(saved);}
      catch(e){if(e.status!==404)throw e;}
    }
    if(!current.id && sessions.length)current=await plannerClient.read(sessions[0].id);
    render();
  }catch(e){
    $("mode").textContent="加载失败";
    $("feed").innerHTML='<p role="alert">'+esc(e.message)+'</p><button class="link" data-act="reload">重新加载</button>';
    return;
  }
  lock(false);
}
init();
