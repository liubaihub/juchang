"use strict";
let spotlight=2;
const venueImage=code=>`<img src="./venues/${code}.svg" alt="${esc(config.venues[code].name)}示意图">`;
function venueSpotlight(){
  const codes=Object.keys(config.venues), code=codes[spotlight],v=config.venues[code];
  return `<section class="card featured"><h3>场地速览<span><button data-cycle="-1" aria-label="上一个场地">${icon("next")}</button>${spotlight+1} / ${codes.length}<button data-cycle="1" aria-label="下一个场地">${icon("next")}</button></span></h3>
   <button class="visual" data-act="catalog">${venueImage(code)}<span>${v.outdoor?"室外":"室内"} · ${v.seats} 座</span></button>
   <div class="row"><b>${v.name}</b><strong>${money(v.fee)} / 场</strong></div>
   <small>${v.location} · ${v.projector?"可投影":"无投影"}</small><button class="text" data-act="view-all">查看全部场地 ${icon("next")}</button></section>`;
}
function extras(pair,i,latest){
  const art=current.studio||{}, last=latest.concepts;
  if(pair.concepts)return `<div class="ideas">${pair.concepts.map((a,j)=>`<article>
      <b>0${j+1}　${esc(a.title)}</b><p>${esc(a.method)}</p><small>成果 · ${esc(a.outcome)}</small>
      ${i===last?`<button class="text" data-idea="${j}" ${art.selected?.title===a.title?"disabled":""}>${art.selected?.title===a.title?"已采用":"采用创意"} ${icon("next")}</button>`:""}</article>`).join("")}</div>`;
  if(pair.document&&art.draft&&i===latest.document)
    return `<button class="text" data-act="preview">查看完整策划书 ${icon("next")}</button>`;
  if(pair.route==="adopt"&&i===current.history.length-1)
    return `<button class="text" data-act="${current.plan?'document':'form'}">${current.plan?'生成策划书':'补充活动条件'} ${icon("next")}</button>`;
  return "";
}
function catalog(){
  const p=current.plan;
  modal("场地与价目表",`<p>以下为校园教学场地示意，每个时段按一场计价。${p?"已按本次活动标出匹配结果。":""}</p>
  <div class="filters"><select id="kind" aria-label="场地类型"><option value="all">所有场地</option><option value="indoor">室内</option><option value="outdoor">室外</option><option value="projector">带投影</option></select>
  <input id="seats" type="number" min="1" placeholder="最少座位" aria-label="最少座位">
  <select id="slot" aria-label="可用时段"><option value="">全部时段</option>${Array.from("一二三四五六日",d=>["上午","下午","晚上"].map(t=>`<option>周${d}${t}</option>`).join("")).join("")}</select></div>
  <div id="venueGrid"></div>
  <h3>每场固定物料费</h3><div class="grid">${Object.entries(config.events).map(([k,v])=>row(k,money(v))).join("")}</div>
  <h3>单人物料费</h3>${Object.entries(config.packs).map(([k,v])=>row(k,money(v.price))).join("")}`,"wide");
  function list(){
    const kind=$("kind").value,cap=Number($("seats").value),slot=$("slot").value;
    const options=Object.entries(config.venues).filter(([,v])=>{
      return v.seats>=cap&&!v.busy.includes(slot)&&({all:true,indoor:!v.outdoor,outdoor:v.outdoor,projector:v.projector})[kind];
    });
    $("venueGrid").innerHTML=options.map(([code,v])=>{
      const ok=p?.matches.some(m=>m.code===code),matched=p?.venue.code===code;
      const delta=p?v.fee-p.cost.rent:0;
      return `<div class="room">${venueImage(code)}<div><h3>${v.name}<strong>${money(v.fee)}</strong></h3>
       <small>${v.location} · ${v.seats} 座 · ${v.projector?"投影":"室外"}</small>
       <small>占用　${v.busy.join("、")}</small>
       ${p?`<button class="secondary" data-room="${code}" ${!ok||matched?"disabled":""}>${matched?"当前场地":ok?`改用 · 总计 ${money(p.cost.total+delta)}（${delta>0?"+":""}${delta} 元）`:"不满足当前活动要求"}</button>`:""}</div></div>`;
    }).join("")||"<p>没有符合筛选条件的场地。</p>";
  }
  ["kind","seats","slot"].forEach(k=>$(k).oninput=list);
  list();
}
function costChart(p,full){
  const c=p.cost,s=p.settings;
  const items=[["场地租用",c.rent],["固定物料",c.fixed],[s.pack+" × "+s.people,c.materials]];
  let start=0;
  const stops=items.map(([name,n],i)=>{
    const from=start;start+=n*100/c.total;
    return `var(--slice${i}) ${from}% ${start}%`;
  });
  const usage=s.budget?Math.round(c.total/s.budget*100)+"%":"无可用额度";
  const bars=Object.entries(config.packs).map(([name,v])=>[name,c.rent+c.fixed+s.people*v.price]);
  const max=Math.max(s.budget,...bars.map(a=>a[1]));
  return `<section class="card budget"><h3>经费分析 <span>上限 ${money(s.budget)}</span></h3>
    <div class="sum"><strong>${money(c.total)}</strong><b class="${c.balance<0?'bad':'good'}">${c.balance<0?'超支':'剩余'} ${money(Math.abs(c.balance))}</b></div>
    <div class="donutBox"><div class="donut" style="background:conic-gradient(${stops.join(',')})" role="img" aria-label="费用构成">
      <div><small>人均</small><strong>¥${(c.total/s.people).toFixed(2)}</strong></div></div>
      <div class="legend">${items.map(([label,n],i)=>`<button data-slice="${i}" aria-label="${label}占${(n*100/c.total).toFixed(1)}%"><i class="key k${i}"></i><span>${label}</span><b>${money(n)}</b></button>`).join("")}</div></div>
    ${full?`<div class="usage">预算使用率 <b>${usage}</b></div><progress max="${Math.max(s.budget,1)}" value="${Math.min(c.total,s.budget)}"></progress>
      <h4>不同套餐总额</h4><small>竖线为预算上限 · 点击可切换套餐</small>${bars.map(([name,n])=>`<button class="barRow" data-prompt="换成${name}" ${name===s.pack?"disabled":""}><span>${name}${name===s.pack?" · 当前":""}<strong>${money(n)}</strong></span><span class="track"><i style="width:${100*n/max}%;background:${n>s.budget?'#ef805d':'#4a55d0'}"></i><em style="left:${100*s.budget/max}%"></em></span></button>`).join("")}
      <p>${c.rent} + ${c.fixed} + ${s.people} × ${c.unit} = ${c.total} 元</p>`:
      p.options.length?`<div class="compare">${p.options.map(o=>`<button data-prompt="换成${o.name}" ${o.name===s.pack?"disabled":""}>${o.name}<b>${money(o.total)}</b><small>${o.name===s.pack?"当前选择":o.saving>0?"省 "+money(o.saving):"增加 "+money(-o.saving)}</small></button>`).join("")}</div>`:
      `<button class="text" data-panel="budget">比较三档套餐 ${icon("next")}</button>`}
   </section>`;
}
function ownerList(team,d){
  return d.owners.map(i=>team.names[i]||"成员 "+(i+1)).join("、");
}
function teamCard(){
  const team=current.studio?.team;
  if(!team)return `<button class="secondary" data-act="staff">设置执行分工</button>`;
  return `<section class="card"><h3>${team.size} 人执行团队<button class="text" data-act="staff">调整分工 ${icon("sliders")}</button></h3>
    <div class="usage">任务完成度<b>${team.done.length} / ${team.duties.length}</b></div><progress value="${team.done.length}" max="${team.duties.length}"></progress>
    ${team.duties.map((d,i)=>`<button data-task="${i}" aria-pressed="${team.done.includes(i)}">
      <span>${icon("check")}</span><div><b>${d.role} · ${esc(ownerList(team,d))}</b><small>${d.when}　${d.detail}</small></div></button>`).join("")}
    <button class="secondary" data-act="staff">编辑成员名单</button></section>`;
}
function dashboard(p){
  const v=p.venue,s=p.settings,art=current.studio||{};
  const label=art.draft?.title||art.selected?.title||s.event;
  return `<div class="tabs">${[["overview","概览"],["budget","经费"],["team","分工"]].map(([id,t])=>`<button data-panel="${id}" aria-pressed="${panel===id}">${t}</button>`).join("")}</div>
    <section class="card overview"><h3>${esc(label)}<button class="text" data-act="form">调整 ${icon("sliders")}</button></h3>
    <p>${icon("calendar")}${s.day}${s.slot}　${p.agenda[0].time}　·　${s.people} 人</p>
    ${panel==="overview"?`<button class="venue" data-act="catalog">${venueImage(v.code)}<div><strong>${v.name}</strong><small>${v.location} · ${v.seats} 座${v.projector?" · 投影":""}</small></div>${icon("next")}</button>`:""}
    </section>
    ${panel==="team"?teamCard():costChart(p,panel==="budget")}
    ${panel==="overview"?`<section class="card schedule"><h3>活动流程 <span>建议安排</span></h3>${p.agenda.map(x=>`<div class="step"><time>${x.time}</time>${x.task}</div>`).join("")}
    <h4>物料清单</h4><p>${s.people} 份${s.pack}（${p.supplies}），另备签到表、活动海报。</p></section>`:""}
    <button class="primary proposalBtn" data-act="document">${icon("book")}${art.draft?"预览完整策划书":"生成完整策划书"}</button>`;
}

function creativeForm(action){
  const art=current.studio||{}, idea=action==="ideas", info=idea?art.idea_profile:art.profile;
  if(!idea&&!current.plan){notify("请先填好活动条件，匹配场地后即可生成策划书。");openForm();return;}
  modal(idea?"创意工坊":"生成完整策划书",`<form id="creativeForm" class="vertical">
    <p>${idea?"根据主题和参与者，设计三种不同的玩法。":art.selected?"已采用《"+esc(art.selected.title)+"》。场地和经费将沿用当前方案。":"沿用当前活动条件，补充执行流程、招募文案与应急预案。"}</p>
    <label>活动主题<input name="topic" maxlength="80" placeholder="例如，校园摄影与光影" value="${esc(info?.topic||"")}" ${!idea&&art.selected?"readonly":""}></label>
    <label>面向人群<input name="audience" maxlength="60" placeholder="例如，零基础的大一新生" value="${esc(info?.audience||"")}"></label>
    <label>其他想法<textarea name="focus" maxlength="240" placeholder="例如，增加小组互动，减少单向讲解"></textarea></label>
    <button class="primary">${icon("spark")}${idea?"生成 3 个创意":"开始撰写"}</button></form>`);
  $("creativeForm").onsubmit=e=>{
    e.preventDefault();
    const {topic,audience,focus}=Object.fromEntries(new FormData(e.target));
    const text=[idea?"给我三个活动创意":"生成完整策划书",topic,audience,focus].filter(Boolean).join("，");
    send(text,action,{topic,audience});
  };
}
function staffForm(){
  if(!current.plan){notify("先确认活动条件，再安排工作人员。");openForm();return;}
  const team=current.studio?.team;
  modal("安排工作人员",`<form id="staffForm" class="vertical">
    <p>报名人数保持 ${current.plan.settings.people} 人。工作人员较少时可兼岗，较多时会共同负责。${config.account?"姓名保存在本账号的服务器记录中。":"这里填写的姓名仅存本机。"}导出会包含成员名单。</p>
    <label>工作人员数量<input name="size" type="number" required min="1" max="20" value="${team?.size||4}"></label>
    <label>成员姓名或代号（选填）<textarea name="members" placeholder="空格、逗号或换行分隔">${esc((team?.names||[]).filter(Boolean).join("、"))}</textarea></label>
    <button class="primary">分配六项职责</button></form>`);
  $("staffForm").onsubmit=e=>{
    e.preventDefault();
    const form=e.target, size=Number(form.elements.size.value);
    const names=form.members.value.split(/[\s、，,]+/).filter(Boolean);
    if(names.length>size||names.some(x=>x.length>20)){
      form.members.setCustomValidity("姓名数不能超过工作人员数量，每个姓名最多20字。");form.reportValidity();form.members.oninput=form.elements.size.oninput=()=>form.members.setCustomValidity("");return;
    }
    send(`安排${size}名工作人员分工`,"staff",{size,names});
  };
}
function sections(){
  const p=current.plan,s=p.settings,c=p.cost,art=current.studio||{},d=art.draft,team=art.team;
  const data=[[d?.title||art.selected?.title||current.title,
      [`${s.event} · ${s.day}${s.slot} · ${s.people} 人`,`${p.venue.name}（${p.venue.location}，${p.venue.seats} 座）`,"校园教学演练，未实际预约或采购。"]]];
  if(d)data.push(["目标与参与者",[art.profile?.audience,d.goal,art.selected?.outcome].filter(Boolean)],["前期筹备",[art.grouping?"如需分组，建议分为 "+art.grouping+"。":"",d.preparation].filter(Boolean)],["招募文案",[d.invitation]]);
  const actions=d?[d.opening,d.main,d.interaction,d.closing]:[];
  data.push(["现场流程",p.agenda.map((o,i)=>[o.time,o.task,actions[i]].filter(Boolean).join("　"))],
    ["经费明细",[`总预算 ${s.budget} 元，预计支出 ${c.total} 元，${c.balance<0?"超支":"剩余"} ${Math.abs(c.balance)} 元。`,
    `场地 ${c.rent} 元，固定物料 ${c.fixed} 元，${s.pack} ${s.people} × ${c.unit} = ${c.materials} 元。`]],
    ["物料清单",[`${p.supplies}各 ${s.people} 份，另备签到表、活动海报。`]]);
  if(team)data.push(["人员分工",team.duties.map((r,i)=>`${team.done.includes(i)?"已完成":"待办"}　${r.when} · ${r.role} · ${ownerList(team,r)}　${r.detail}`)]);
  if(d)data.push(["应急预案",[d.backup]],["复盘与跟进",[d.review]]);
  return data;
}
function preview(){
  modal("活动策划书",`<div class="paper">${sections().map(([title,items],i)=>`<section><h3>${i?String(i).padStart(2,"0")+"　":""}${esc(title)}</h3>${items.map(str=>`<p>${esc(str)}</p>`).join("")}</section>`).join("")}</div>
    <div class="paperActions"><button class="link" data-act="edit">手动校订</button><button class="link" data-act="rewrite">${config.mode==="model"?"智能改写":"调整主题"}</button><button class="link" data-act="print">打印 / 存为 PDF</button><button class="primary" data-act="export">下载 Markdown</button></div>`,"wide paperDialog");
}
function editPaper(){
  const labels={goal:"活动目标",preparation:"前期筹备",invitation:"招募文案",opening:"签到与开场",main:"主题环节",interaction:"互动交流",closing:"合影与收尾",backup:"应急预案",review:"复盘与跟进"};
  const original=current.studio.draft;
  modal("手动校订",`<form class="vertical" id="editPaper">
    <p>每段最多 500 字。保存时不调用模型，费用、场地和分工保持不变。</p>
    ${Object.entries(labels).map(([name,label])=>`<label>${label}<textarea name="${name}" rows="3" required maxlength="500">${esc(original[name])}</textarea></label>`).join("")}
    <div id="editError" role="alert"></div>
    <div class="paperActions"><button type="button" class="link" data-act="preview">取消</button><button class="primary" type="submit">保存并预览</button></div>
  </form>`,"wide");
  $("editPaper").onsubmit=async e=>{
    e.preventDefault();
    if(busy)return;
    const entries=Array.from(new FormData(e.target),([k,v])=>[k,v.trim()]);
    if(entries.some(([,v])=>!v)){
      $("editError").textContent="请补全所有段落。";return;
    }
    const edits=Object.fromEntries(entries.filter(([k,v])=>original[k]!==v));
    if(!Object.keys(edits).length){preview();return;}
    lock(true);
    try{
      const data=await plannerClient.submit(current,{text:"校订策划书",action:"edit",params:{edits}});
      current=data;
      if($("dialog").open)preview();
      else notify("校订已保存。");
    }catch(err){$("editError").textContent=err.message;}
    finally{lock(false);}
  };
}
// 对话框处于浏览器顶层，打印时将正文放入普通文档流，避免分页被裁切。
window.addEventListener("beforeprint",()=>{
  const paper=document.querySelector("dialog[open] .paper");
  if(!paper||document.getElementById("printCopy"))return;
  const copy=paper.cloneNode(true);
  copy.id="printCopy";
  document.body.append(copy);
});
window.addEventListener("afterprint",()=>document.getElementById("printCopy")?.remove());
async function toggleTask(t){
  if(busy)return;
  lock(true);
  const top=$("result").scrollTop;
  try{
    current=await plannerClient.submit(current,{text:"更新任务状态",action:"check",params:{task:Number(t.dataset.task),done:t.getAttribute("aria-pressed")!=="true"}});
    $("details").innerHTML=rightSide();
    $("result").scrollTop=top;
    $("details").querySelector(`[data-task="${t.dataset.task}"]`)?.focus({preventScroll:true});
  }catch(e){notify(e.message);}finally{lock(false);}
}
function studioClick(t){
  const d=t.dataset;
  if(d.slice!==undefined){
    const c=current.plan.cost, n=[c.rent,c.fixed,c.materials][Number(d.slice)];
    const label=t.querySelector("span").textContent;
    const center=document.querySelector(".donut>div");
    const same=center.dataset.active===d.slice;
    center.dataset.active=same?"":d.slice;
    center.innerHTML=same?`<small>人均</small><strong>¥${(c.total/current.plan.settings.people).toFixed(2)}</strong>`:
      `<small>${esc(label.split(" ×")[0])}</small><strong>${(100*n/c.total).toFixed(1)}%</strong>`;
    return true;
  }
  if(d.panel){panel=d.panel;$("details").innerHTML=rightSide();$("result").scrollTop=0;return true;}
  if(d.cycle){const n=Object.keys(config.venues).length;spotlight=(spotlight+Number(d.cycle)+n)%n;t.closest(".featured").outerHTML=venueSpotlight();return true;}
  if(d.task!==undefined){toggleTask(t);return true;}
  if(d.room){send("改用"+config.venues[d.room].name+"，其余不变。","venue",{venue:d.room});return true;}
  if(d.idea!==undefined){send("采用第"+(Number(d.idea)+1)+"个创意","adopt",{index:Number(d.idea)});return true;}
  switch(d.act){
    case "ideas":creativeForm("ideas");break;
    case "staff":staffForm();break;
    case "view-all":catalog();break;
    case "document":current.studio?.draft?preview():creativeForm("proposal");break;
    case "edit":editPaper();break;
    case "rewrite":creativeForm("proposal");break;
    case "preview":preview();break;
    case "print":window.print();break;
    default:return false;
  }
  return true;
}
