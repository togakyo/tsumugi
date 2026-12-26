'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1);
// Keep the secret in the current tab only; never send it in a URL or persist it.
if(token) history.replaceState(null,'',location.pathname);
let csrf='', project='', multi=false, indexData=null;
let rows=[], chosen='', generation=0, detailGeneration=0;
function el(tag,value,cls){const n=document.createElement(tag);if(value!==undefined)n.textContent=String(value);if(cls)n.className=cls;return n;}
function message(s){$('message').textContent=s;}
function time(v){return v?new Date(v*1000).toLocaleString(english?'en-US':'ja-JP'):tr('未記録');}
const labels={pending:'未承認',accepted:'承認済み',rejected:'却下',none:'未適用',staged:'下書き',applied:'適用済み',rolled_back:'取消済み',writing:'書き込み中断の可能性',undoing:'取消中断の可能性',failed:'失敗',snoozed:'保留',restored:'復元'};
const label=v=>tr(labels[v]||v);
async function api(path){
  if(project && path!=='projects') path+=(path.includes('?')?'&':'?')+'project='+encodeURIComponent(project);
  const r=await fetch('/api/'+path,{headers:{Authorization:'Bearer '+token},cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(tr(data.error)||tr('データ取得失敗'));return data;}
function metric(name,value){const card=el('div',undefined,'metric');card.append(el('span',name),el('strong',value));return card;}
// Mirrors generation_summary in language.py: proposal counts by source, then signals that fell back to rules.
function generationText(g){
  const when=new Date(g.ts*1000).toLocaleString(english?'en-US':'ja-JP',{dateStyle:'short',timeStyle:'short'});
  const parts=[tr('直近の提案生成')+' '+when];
  for(const [key,name] of [['copilot','Copilot CLI'],['openai',tr('OpenAI 互換')],['heuristic',tr('規則ベース')]])
    if(g[key])parts.push(english?`${name} ${g[key]}`:`${name} ${g[key]} 件`);
  if(!g.copilot&&!g.openai&&!g.heuristic)parts.push(tr('新規提案なし'));
  if(g.reused)parts.push(english?`${g.reused} reused from earlier LLM answers`:`うち前回の LLM 結果を再利用 ${g.reused} 件`);
  if(g.quota)parts.push(english?`Copilot monthly quota exceeded, rules used for ${g.quota} signal(s)`:`Copilot 月間利用枠超過でシグナル ${g.quota} 件を規則ベースで処理`);
  if(g.limit)parts.push(english?`request limit reached, rules used for ${g.limit} signal(s)`:`呼び出し上限でシグナル ${g.limit} 件を規則ベースで処理`);
  if(g.errors)parts.push(english?`LLM errors, rules used for ${g.errors} signal(s)`:`LLM エラーでシグナル ${g.errors} 件を規則ベースで処理`);
  return parts.join(' · ');
}
const fellBack=g=>Boolean(g&&(g.quota||g.errors||g.limit));
function overview(o){
  $('project-name').textContent=o.repo.split('/').pop();
  $('repo').textContent=o.repo;
  $('live-status').textContent=o.handoff_auto?tr('自動更新が有効です。次のエージェントには .tsumugi/HANDOFF.live.md を指定してください。'):tr('自動更新は停止中です。開始時に目的や決定事項を追加できます。');
  $('live-command').textContent='tsumugi handoff'+(english?' --lang en':'')+(o.handoff_auto?' --stop-auto':' --auto');
  $('handoff-command').textContent=tr('tsumugi handoff --goal "作業目的" --decision "決定事項" --result "確認した結果" --next "次の作業" --stdout');
  $('metrics').replaceChildren(metric(tr('保存イベント（全期間）'),o.events),metric(tr('改善提案'),o.proposal_count),
    metric(tr('未承認'),o.pending),metric(tr('承認済み'),o.accepted));
  $('summary').textContent=(english?`Last event ${time(o.last_event)} · Last analysis ${time(o.last_run?.ts)} · Analysis window ${o.lookback_days} days`:`最終収集: ${time(o.last_event)} ｜ 最終分析: ${time(o.last_run?.ts)} ｜ 設定上の分析期間: ${o.lookback_days}日`);
  const w=$('warnings');
  w.replaceChildren();
  w.append(el('p',tr(o.health)+' · '+tr(o.advice),o.health==='受信済み'?'muted':'warning'));
  if(o.last_generation)w.append(el('p',generationText(o.last_generation),fellBack(o.last_generation)?'warning':'muted'));
  if(o.blocked)w.append(el('p',(english?`Rejected or restricted proposals · ${o.blocked}`:`${o.blocked}件の提案に却下または実行ポリシー上の制約があります。`),'warning'));
  if(o.incomplete.length)w.append(el('p',(english?`Incomplete deployments · ${o.incomplete.length}. Check history and files.`:`${o.incomplete.length}件の未完了適用台帳があります。履歴と実ファイルを確認してください。`),'warning'));
  const d=$('diagnostics-content');
  d.replaceChildren(el('p',(english?`Registered · ${o.registered?'Yes':'No'} / Prompts (all time) · ${o.prompts}`:`登録: ${o.registered?tr('済み'):tr('未登録')} / プロンプト数（全期間）: ${o.prompts}`)),
    el('p',(english?`Hook events (all time) · ${o.hook_events}, including ${o.hook_prompts} prompts`:`hook経由の受信（全期間）: ${o.hook_events} 件（うちプロンプト ${o.hook_prompts} 件）`)),
    el('p',(english?`Imported events (all time) · ${o.log_events}`:`会話記録からの取り込み（全期間）: ${o.log_events} 件`)));
  for(const h of o.hooks){
    const item=el('div',undefined,'entry');
    item.append(el('strong',!h.installed?tr('未設定'):h.note==='OK'?tr('設定確認 OK'):tr('要確認')),el('p',h.path));
    if(h.installed && h.note!=='OK')item.append(el('p',hookNote(h.note),'muted'));
    d.append(item);
  }
  d.append(el('p',tr('設定の確認だけでは Claude Code / Copilot からの受信は分かりません。受信件数も確認してください。'),'muted'));
  showAgents(d);
  showAudit(d);
}
function renderList(){const q=$('query').value.toLowerCase(),k=$('kind').value,s=$('state').value;const shown=rows.filter(p=>(!$('priority').value||p.priority===$('priority').value)&&(!k||p.kind===k)&&(!s||p.review_status===s)&&`${p.title} ${p.id}`.toLowerCase().includes(q));$('count').textContent=(english?`${shown.length} / ${rows.length} proposals`:`${shown.length} / ${rows.length} 件`);$('list').replaceChildren();for(const p of shown){const b=el('button',undefined,'proposal');b.setAttribute('aria-current',String(p.id===chosen));b.append(el('span',tr(p.priority),p.priority==='推奨'?'badge good':'badge'),el('strong',p.title),el('small',`${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}${p.policy_issue||p.vetoed?tr(' · 制約あり'):''}${p.snoozed_until?tr(' · 保留中'):''}${p.evaluation&&p.evaluation.verdict==='low'?(english?' · Possibly low effect':' · 効果が薄い可能性'):''}`));b.addEventListener('click',()=>show(p.id));$('list').append(b);}if(!shown.length)$('list').append(el('p',rows.length?tr('条件に一致する提案がありません。'):tr('提案がありません。tsumugi run を実行してください。'),'muted'));}
function section(parent,title,content){parent.append(el('h3',title),el('pre',content||tr('（なし）')));}
async function show(id){chosen=id;renderList();const g=++detailGeneration;const d=$('detail');d.replaceChildren(el('p',tr('詳細を読み込み中…'),'muted'));try{const p=await api('proposal?id='+encodeURIComponent(id));if(g!==detailGeneration)return;d.replaceChildren(el('h2',p.title),el('p',`${p.id} · ${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}`,'muted'));d.append(el('p',tr(p.priority)+' · '+tr(p.reason),'reason'),
  el('p',evidence(p)+tr(' ／ 確信度 ')+Math.round(p.confidence*100)+tr('%（提案生成時）'),'muted'));
  if(p.evaluation)d.append(evaluationBox(p.evaluation));
  for(const hit of p.matches)d.append(el('p',tr(hit.kind)+' · '+hit.path+tr('（適用範囲を確認）'),'warning'));
  if(p.snoozed_until)d.append(el('p',english?`Snoozed until ${time(p.snoozed_until)}`:`${time(p.snoozed_until)} まで保留中`,'muted'));
  if(p.vetoed)d.append(el('p',tr('却下または関連シグナルの抑止対象です。'),'warning'));if(p.policy_issue)d.append(el('p',(english?`Generation blocked · ${p.policy_issue}`:`生成保留: ${p.policy_issue}`),'warning'));if(p.conflicts.length)d.append(el('p',(english?`Existing files will not be overwritten · ${p.conflicts.join(', ')}`:`既存ファイルとの競合: ${p.conflicts.join(', ')}。自動上書きは行いません。`),'warning'));section(d,tr('提案の根拠'),p.rationale);section(d,tr('提案内容'),p.content);section(d,tr('関連シグナル'),p.evidence.join('\n'));section(d,tr('リビジョン'),p.revision);if(!Object.keys(p.diffs).length)d.append(el('p',tr('生成ファイルなし、またはポリシーにより生成保留。'),'muted'));for(const [path,diff] of Object.entries(p.diffs)){d.append(el('h3',path));const pre=el('pre');for(const line of (diff||tr('差分なし')).split('\n'))pre.append(el('span',line+'\n',line.startsWith('+')?'diff-add':line.startsWith('-')?'diff-del':''));d.append(pre);}if(csrf && !p.vetoed && !p.policy_issue && ['instruction','skill','prompt'].includes(p.kind)){
    const actions=el('div',undefined,'actions');
    if(p.review_status==='accepted')actions.append(actionButton('revoke',tr('承認を取り消す'),p.id,p.revision,p.title));
    if(!p.existing && p.targets.length && p.deploy_status!=='applied'){
      const accepted=p.review_status==='accepted';
      const low=!accepted&&p.evaluation&&p.evaluation.verdict==='low'?[english?'Pre-evaluation: possibly low effect':'事前評価: 効果が薄い可能性があります']:[];
      const write=p.targets.includes('AGENTS.md')?(english?'Write to the project':'プロジェクトに書き出す'):tr('新規ファイルを作成');
      actions.append(actionButton(accepted?'apply':'accept',accepted?write:tr('この版を承認'),p.id,p.revision,[p.title,...p.targets.map(t=>t==='AGENTS.md'?t+(english?' (appended at the end)':'（末尾に追記）'):t),...low].join('\n')));
    }
    d.append(actions);
  }
  if(csrf)decisionActions(d,p);
  const cmds=[`tsumugi show ${p.id}`];if(!p.vetoed&&!p.policy_issue&&!p.conflicts.length&&Object.keys(p.diffs).length&&!['hook','workflow'].includes(p.kind)){if(p.review_status!=='accepted')cmds.push(`tsumugi accept ${p.id} --revision ${p.revision}`);cmds.push(`tsumugi apply --id ${p.id} --mode write`);}if(p.review_status==='pending'&&!p.vetoed&&!p.snoozed_until)cmds.push(`tsumugi snooze ${p.id} --days 14`,`tsumugi reject ${p.id} --reason covered|unneeded|false-signal|poor`);if(p.review_status==='rejected'||p.snoozed_until)cmds.push(`tsumugi restore ${p.id}`);d.append(el('h3',tr('CLIで確認・操作')),el('pre',cmds.join('\n')));d.append(el('p',tr('CLIは対象リポジトリ内で実行してください。承認・適用時も安全性チェックが必要です。Hook/CIは直接適用できません。'),'muted'));}catch(e){if(g===detailGeneration)d.replaceChildren(el('p',e.message,'warning'));}}
function showHistory(h){const d=$('history-content');d.replaceChildren(el('h2',tr('ローカル適用')));if(h.deployments.length)showEffects(d);if(!h.deployments.length)d.append(el('p',tr('適用履歴なし'),'muted'));for(const x of h.deployments){const item=el('div',undefined,'entry');item.append(el('strong',`${label(x.status)} · ${time(x.ts)}`),el('p',x.id,'muted'),el('pre',Object.keys(x.manifest).join('\n')||tr('対象ファイルなし')));if(x.status==='applied')item.append(el('p',(english?`Undo with tsumugi undo ${x.id}`:`取消コマンド: tsumugi undo ${x.id}`)));if(csrf && x.status==='applied')item.append(actionButton('undo',tr('適用を取り消す'),x.id,'',tr('今回作成した未追跡ファイルを削除します。\n')+Object.entries(x.manifest).map(([rel,e])=>e.block?rel+(english?' (only the appended block)':'（追記したブロックだけ）'):rel).join('\n')));
d.append(item);}showDecisions(d);d.append(el('h2',tr('レビュー履歴')));if(!h.reviews.length)d.append(el('p',tr('レビュー履歴なし'),'muted'));for(const r of h.reviews){const item=el('div',undefined,'entry');item.append(el('strong',`${label(r.action)} · ${r.proposal_id}`),el('p',`${time(r.ts)} · ${r.revision}`,'muted'));d.append(item);}}
function evidence(p){
  return p.occurrences ? tr('関連記録 最大')+p.occurrences+tr('件 · ')+p.session_count+tr('セッション') : tr('関連記録の件数は不明');
}
function renderHome(){
  const {projects}=indexData;
  const examples=$('examples');
  examples.replaceChildren();
  for(const row of indexData.examples){
    const item=el('div',undefined,'row');
    const trend=row.recurrence?pick(verdicts[row.recurrence.verdict]).replace(/^[✓△] /,'')+' · '+change(row.recurrence):trendLabel(row.trend);
    item.append(el('small',row.name,'muted'),el('strong',row.title),el('small',trend,'hint'),el('code',row.preview));
    examples.append(item);
  }
  if(!examples.childElementCount)examples.append(el('p',tr('共有できる適用例はありません。'),'muted'));
  const attention=p=>p.health!=='受信済み';
  const count=projects.filter(attention).length;
  const sum=key=>projects.reduce((n,p)=>n+(p[key]||0),0);
  $('totals').replaceChildren(metric(tr('登録プロジェクト'),projects.length),metric(tr('要確認'),count),
    metric(tr('未承認の提案'),sum('pending')),metric(tr('保存イベント'),sum('events')));
  const list=$('projects');
  list.replaceChildren();
  for(const p of projects){
    if($('needs-review').checked&&!attention(p))continue;
    const item=el(p.available?'button':'div',undefined,'row');
    const top=el('div',undefined,'line');
    top.append(el('strong',p.name), el('span',tr(p.health),'badge '+(attention(p)?'warn':'good')));
    item.append(top,el('small',p.repo,'muted'));
    if(p.available){
      item.append(el('p',tr('最終入力 ')+time(p.last_prompt)+tr('  ·  未承認 ')+p.pending+tr(' 件  ›')));
      item.addEventListener('click',()=>openProject(p.key));
    }
    if(attention(p))item.append(el('small',tr(p.advice),'hint'));
    if(p.last_generation)item.append(el('small',generationText(p.last_generation),fellBack(p.last_generation)?'hint warn':'hint'));
    list.append(item);
  }
  if(!list.childElementCount) list.append(el('p',projects.length?tr('要確認のプロジェクトはありません。'):tr('プロジェクトで tsumugi setup を実行し、画面を起動し直してください。'),'muted'));
  if(indexData.today)renderToday($('home-today'),indexData.today,true);
  $('home-common').hidden=!indexData.common;
  if(indexData.common)renderCommon($('home-common'),indexData.common);
}
function tab(name){
  for(const button of document.querySelectorAll('[data-tab]')){
    const active=button.dataset.tab===name;
    button.setAttribute('aria-pressed',String(active));
    $(button.dataset.tab).hidden=!active;
  }
}
function openProject(key,id='',view=''){
  project=key; chosen=id; rows=[];
  for(const name of ['query','priority','kind','state'])$(name).value='';
  $('today-content').replaceChildren();
  tab(view||(id?'proposals':'today'));
  refresh();
  window.scrollTo(0,0);
}
async function refresh(){
  if(csrf)writeLabels();
  if(!token){message(tr('認証トークンがありません。端末に表示された元のURLを開き直してください。'));return;}
  const g=++generation;
  ++detailGeneration;
  $('refresh').disabled=true;
  $('back').hidden=!(multi && project);
  $('home').hidden=$('project').hidden=true;
  message(tr('読み込み中…'));
  try{
    if(!project){
      const data=await api('projects');
      if(g!==generation)return;
      csrf=data.csrf||'';
      if(csrf)writeLabels();
      multi=!data.single;
      if(multi){
        indexData=data;
        renderHome();
        $('home').hidden=false;
        message('');
        return;
      }
    }
    const {overview:o,proposals:p,history:h}=await api('dashboard');
    if(g!==generation)return;
    overview(o);
    rows=p;
    const k=$('kind').value;
    $('kind').replaceChildren(new Option(tr('すべて'),''),...Array.from(new Set(rows.map(p=>p.kind))).sort().map(v=>new Option(v,v)));
    if([...$('kind').options].some(x=>x.value===k))$('kind').value=k;
    renderList();
    showHistory(h);
    showToday();
    showWork();
    $('project').hidden=false;
    message('');
    if(chosen&&rows.some(p=>p.id===chosen))show(chosen);
    else{
      chosen='';
      $('detail').replaceChildren(el('h2',tr('提案の詳細')),el('p',tr('一覧から選択してください。'),'muted'));
    }
  }catch(e){if(g===generation)message(tr('取得失敗 · ')+e.message);}
  finally{if(g===generation)$('refresh').disabled=false;}
}
for(const id of ['query','kind','state','priority'])$(id).addEventListener(id==='query'?'input':'change',renderList);
for(const b of document.querySelectorAll('[data-tab]'))b.addEventListener('click',()=>tab(b.dataset.tab));
$('refresh').addEventListener('click',refresh);
$('needs-review').addEventListener('change',renderHome);
$('back').addEventListener('click',()=>openProject(''));
$('copy-handoff').addEventListener('click',async ()=>{
  try{await navigator.clipboard.writeText($('handoff-command').textContent);message(tr('コマンドをコピーしました。'));}
  catch{message(tr('上のコマンドを選択してコピーしてください。'));}
});
refresh();

async function runAction(action,title,id,revision,description,button){
  const key=project;
  if(!confirm([title,$('repo').textContent,description,id].join('\n')))return;
  button.disabled=true;
  try{
    const response=await fetch('/api/action',{method:'POST',cache:'no-store',
      headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','X-CSRF-Token':csrf},
      body:JSON.stringify({project:key,action,id,revision,confirm:true})});
    const result=await response.json();
    if(!response.ok)throw Error(tr(result.error));
    if(project!==key)return;
    await refresh();
    if(project===key && !$('project').hidden)message(title+tr(' · 完了 ')+(tr(result.warning)||''));
  }catch(error){if(project===key){message(error.message);alert(error.message);}}
  finally{button.disabled=false;}
}
function actionButton(action,title,id,revision,description){
  const button=el('button',title);
  const key=project;
  button.addEventListener('click',()=>{if(key===project)runAction(action,title,id,revision,description,button);});
  return button;
}
const reasons=[['covered','既存の指示で対応済み','Already covered'],['unneeded','このプロジェクトでは不要','Not needed here'],
  ['false-signal','シグナルの検出が誤り','Wrong signal'],['poor','提案内容を作り直す','Regenerate']];
const reasonLabel=value=>{const r=reasons.find(r=>r[0]===value);return r?(english?r[2]:r[1]):tr('理由なし');};
// Declining works for every kind, including hooks, workflows and findings that cannot be applied here.
function decisionActions(d,p){
  const box=el('div',undefined,'actions');
  if(p.review_status==='pending'&&!p.vetoed&&!p.snoozed_until&&p.deploy_status!=='applied'){
    box.append(actionButton('snooze',tr('あとで検討（14日）'),p.id,p.revision,p.title));
    const select=el('select');
    select.setAttribute('aria-label',tr('却下の理由'));
    for(const [value,ja,en] of reasons)select.append(new Option(english?en:ja,value));
    const reject=el('button',english?'Reject':'却下');
    reject.addEventListener('click',()=>runAction('reject:'+select.value,(english?'Reject':'却下')+' · '+reasonLabel(select.value),p.id,p.revision,p.title,reject));
    box.append(select,reject);
  }
  if(p.review_status==='rejected'||p.snoozed_until)box.append(actionButton('restore',tr('却下・保留を取り消す'),p.id,'',p.title));
  if(box.childElementCount)d.append(box);
}
async function showDecisions(parent){
  const section=el('section');
  parent.append(section);
  try{
    const rows=await api('decisions');
    section.append(el('h2',tr('却下・保留中の提案')));
    if(!rows.length){section.append(el('p',tr('却下・保留中の提案はありません。'),'muted'));return;}
    for(const r of rows){
      const item=el('div',undefined,'entry');
      const state=r.action==='rejected'?tr('却下')+' · '+reasonLabel(r.reason):(english?`Snoozed until ${time(r.until)}`:`${time(r.until)} まで保留`);
      item.append(el('strong',`${state} · ${r.title}`),el('p',`${r.id} · ${r.kind} · ${time(r.ts)}`,'muted'));
      item.append(csrf?actionButton('restore',tr('却下・保留を取り消す'),r.id,'',r.title):el('code',`tsumugi restore ${r.id}`));
      section.append(item);
    }
  }catch{section.replaceChildren(el('p',tr('却下・保留の一覧を取得できませんでした。'),'warning'));}
}
function rate(count,total){
  return total ? Math.round(100*count/total)+(english?'% (':'%（')+count+'/'+total+(english?')':'）') : tr('記録なし');
}
const verdicts={improving:['✓ 改善傾向','✓ Improving'],not_improving:['△ 改善未確認','△ No clear improvement'],
  insufficient:['データ不足','Insufficient data'],unmeasured:['個別測定なし','Not measured']};
const metrics={correction:['同じ指摘','Same correction'],review_feedback:['同じレビュー指摘','Same review comment'],
  recurring_prompt:['同じ依頼','Same request'],tool_failure:['失敗','Failures'],permission_friction:['承認要求','Approval requests'],
  routine_followup:['確認・継続だけの指示','Prompts that only approve or continue'],
  verification_gap:['検証なしの編集セッション','Edited sessions without verification']};
const units={prompts:['プロンプト','prompts'],reviews:['レビューコメント','review comments'],runs:['実行','runs'],
  tool_calls:['ツール呼び出し','tool calls'],edited_sessions:['編集セッション','edited sessions']};
const pick=pair=>pair?(english?pair[1]:pair[0]):'';
const evalVerdicts={low:['⚠ 効果が薄い可能性','⚠ Possibly low effect'],check:['△ 確認が必要','△ Worth a closer look'],
  ok:['✓ 目立った問題なし','✓ No concerns found']};
const evalMarks={ok:'✓',info:'·',check:'△',low:'⚠'};
const agentNames={claude:'Claude Code',codex:'Codex',copilot:'Copilot'};
// Mirrors evaluate.lines: what the saved records say about a proposal before it is approved.
function evaluationLines(e){
  const sep=english?', ':'・',out=[];
  const names=list=>list.map(a=>agentNames[a]).join(sep)||(english?'no agent':'どのエージェントも');
  const agents=counts=>Object.entries(counts).map(([a,n])=>english?`${agentNames[a]} ${n} session(s)`:`${agentNames[a]} ${n} セッション`).join(sep);
  for(const c of e.checks){
    let text;
    if(c.check==='reach'){
      const seen=c.basis==='evidence'?(english?'evidence':'根拠'):(english?"this project's records":'このプロジェクトの記録');
      if(!c.readers.length)text=english?`No agent reads the output (${seen}: ${agents(c.agents)}).`:`出力先を読み込むエージェントはありません（${seen}: ${agents(c.agents)}）。`;
      else if(!c.missed.length)text=english?`The output is read by ${names(c.readers)} (${seen}: ${agents(c.agents)}).`:`出力先は ${names(c.readers)} が読みます（${seen}: ${agents(c.agents)}）。`;
      else{
        text=english?`Only ${names(c.readers)} reads the output. The ${seen} is ${agents(c.agents)}; it does not reach ${names(c.missed)}.`
          :`出力先を読むのは ${names(c.readers)} だけです。${seen}は ${agents(c.agents)}で、${names(c.missed)} には届きません。`;
        if(c.add.length){const add=c.add.map(a=>`"${a}"`).join(', ');text+=english?` Choose them with [outputs] agents in .tsumugi/config.toml (add ${add}).`:`出力先は .tsumugi/config.toml の [outputs] agents で選べます（${add} を追加）。`;}
      }
    }else if(c.check==='recent'){
      const days=c.days?(english?`${c.days} days ago`:`${c.days} 日前`):(english?'within a day':'24時間以内');
      text=c.level==='ok'?(english?`Last seen ${days}.`:`最後の発生は ${days}です。`)
        :(english?`Not seen in the ${c.later} sessions since it last occurred (${days}). It may already be resolved.`
          :`最後の発生（${days}）より後の ${c.later} セッションでは起きていません。すでに解消している可能性があります。`);
    }else if(c.check==='covered'){
      text=c.level==='low'?(english?`The agents that read the output already read the same guidance (${c.count} possible duplicate(s)).`:`出力先を読むエージェントは、同じ内容の指示をすでに読んでいます（重複候補 ${c.count} 件）。`)
        :(english?`Similar guidance exists, read by other agents (${c.count} possible duplicate(s)).`:`同じ内容の指示がありますが、読むエージェントが異なります（重複候補 ${c.count} 件）。`);
    }else if(c.check==='conflict'){
      text=english?`Possibly contradicting guidance (${c.count}).`:`矛盾する可能性のある指示があります（${c.count} 件）。`;
    }else if(c.check==='cost'){
      text=c.total?(english?`Adds about ${c.tokens} tokens to every conversation (${names(c.agents)} already load about ${c.total}).`
        :`毎回読み込まれる指示が約 ${c.tokens} トークン増えます（${names(c.agents)} が毎回読む指示は現在 約 ${c.total} トークン）。`)
        :(english?`Adds about ${c.tokens} tokens to every conversation (nothing else is loaded every time for ${names(c.agents)}).`
        :`毎回読み込まれる指示が約 ${c.tokens} トークン増えます（${names(c.agents)} が毎回読む指示は今はありません）。`);
      if(c.level==='check')text+=english?` The total exceeds the ${c.limit}-token guideline.`:`合計が目安の ${c.limit} トークンを超えます。`;
    }else if(c.check==='baseline'){
      const basis=`${pick(metrics[c.signal])} ${c.count}/${c.base} ${pick(units[c.unit])} · ${english?`${c.sessions} session(s)`:`${c.sessions} セッション`}`;
      text=c.sufficient?(english?`Its effect can be measured after applying. Baseline (last 14 days): ${basis}`:`適用後の効果を測定できます。比較の基準（直近14日）: ${basis}`)
        :(english?`With the last 14 days (${basis}), the measurement after applying would show insufficient data.`:`直近14日の記録（${basis}）では、適用後の測定は「データ不足」になる見込みです。`);
    }else if(c.check==='unmeasured'){
      text=c.reason==='kind'?(english?'This kind of signal is not measured after applying.':'この種類のシグナルは、適用後の再発を測定しません。')
        :(english?'Not derived from a signal, so it is not measured after applying.':'シグナル由来でないため、適用後の個別測定はありません。');
    }else if(c.check==='previous'){
      text=english?`An earlier proposal for the same signal (${c.proposal}, ${time(c.ts)}) showed no clear improvement. The same wording may not help.`
        :`同じシグナルで以前に適用した提案（${c.proposal}、${time(c.ts)}）は改善未確認です。同じ書き方では効果が出ない可能性があります。`;
    }else continue;
    out.push([c.level,`${evalMarks[c.level]} ${text}`]);
  }
  return out;
}
function evaluationBox(e){
  const box=el('div',undefined,'evaluation '+e.verdict);
  box.append(el('strong',`${english?'Pre-evaluation':'事前評価'} · ${pick(evalVerdicts[e.verdict])}`));
  for(const [level,text] of evaluationLines(e))box.append(el('p',text,level==='low'?'warning':level==='check'?'':'muted'));
  return box;
}
// Mirrors recurrence.describe: the signal behind each deployed proposal, before and after.
function recurrenceItem(r){
  const item=el('div',undefined,'entry recurrence');
  item.append(el('strong',`${pick(verdicts[r.verdict])} · ${r.title||r.proposal}`),el('p',`${r.proposal} · ${time(r.ts)}`,'muted'));
  if(r.before){
    const u=pick(units[r.before.unit]),a=r.before,b=r.after,days=r.seconds/86400;
    item.append(el('p',`${pick(metrics[r.signal])} ${a.count}/${a.base} ${u} → ${b.count}/${b.base} ${u}`),
      el('small',english?`${days>=1?days.toFixed(0):days.toFixed(1)} days each side · sessions ${a.sessions} → ${b.sessions}`
        :`前後各 ${days>=1?days.toFixed(0):days.toFixed(1)} 日 · セッション ${a.sessions} → ${b.sessions}`,'muted'));
  }
  if(r.verdict==='not_improving')item.append(el('p',english?'Consider revising its wording or scope.':'指示の内容や適用範囲の見直しを検討してください。','warning'));
  return item;
}
async function showEffects(parent){
  const panel=el('section',undefined,'panel');
  parent.append(panel);
  try{
    const [data,items]=await Promise.all([api('effects'),api('recurrence')]);
    if(!data&&!items.length){panel.remove();return;}
    if(data){
      panel.append(el('h3',tr('直近の適用前後 · 各 ')+Math.ceil(data.seconds/3600)+tr(' 時間以内')));
      for(const [name,item] of [[tr('適用前'),data.before],[tr('適用後'),data.after]]){
        panel.append(el('p',name+tr('　編集後の検証率 ')+rate(item.verified,item.edited)+tr('　ツール失敗率 ')+rate(item.failures,item.calls)));
      }
    }
    if(items.length){
      panel.append(el('h3',english?'Recurrence per proposal':'提案ごとの再発'));
      for(const r of items)panel.append(recurrenceItem(r));
    }
    panel.append(el('small',tr('適用時点をまたぐセッションを除いた参考値です。作業内容の違いによっても変動します。'),'muted'));
  }catch{panel.textContent=tr('前後の比較を取得できませんでした。');}
}

const auditTitles={conflict:['矛盾候補','Possible contradictions'],duplicate:['重複','Duplicates'],
  dead_path:['削除・移動されたファイルやリンク切れの参照','References to deleted or moved files and broken links'],dead_scope:['一致するファイルがない適用範囲','Scopes that match no files'],
  stale_name:['要確認のコード名','Code names to review'],
  stale_command:['要確認のコマンド','Commands to review'],long:['常に読み込まれる長い指示','Long always-loaded guidance'],
  no_scope:['applyTo がない指示','Instructions without applyTo'],no_description:['description がないスキル','Skills without a description']};
// Mirrors audit.describe. Read-only: tsumugi never edits rule files.
const agentLabels={verification:['編集後の検証率','Verified after editing'],failures:['ツール失敗率','Tool failure rate'],
  corrections:['同じ指摘の繰り返し','Repeated corrections'],followups:['確認・継続だけの入力','Approve-or-continue prompts']};
const agentUnits={verification:['編集セッション','edited sessions'],failures:['回','calls'],corrections:['入力','prompts'],followups:['入力','prompts']};
// Mirrors agentstats.rate_text and describe: every rate with its counts, small samples as insufficient data.
function agentRate(r,metric){
  const u=pick(agentUnits[metric]);
  return r.enough?(english?`${Math.round(100*r.count/r.base)}% (${r.count}/${r.base} ${u})`:`${Math.round(100*r.count/r.base)}%（${r.count}/${r.base} ${u}）`)
    :(english?`insufficient data (${r.count}/${r.base} ${u})`:`データ不足（${r.count}/${r.base} ${u}）`);
}
async function showAgents(parent){
  const panel=el('section',undefined,'panel');
  parent.append(panel);
  try{
    const a=await api('agents');
    panel.append(el('h3',english?`Tendencies by agent (last ${a.days} days)`:`エージェント別の傾向（直近${a.days}日）`));
    if(!a.agents.length){panel.append(el('p',english?'No work recorded in this period.':'この期間の作業記録はありません。','muted'));return;}
    const table=el('table',undefined,'agents'),head=el('tr');
    head.append(el('th',''));
    for(const x of a.agents)head.append(el('th',workAgents[x.agent]||(english?'Unknown agent':'エージェント不明')));
    table.append(head);
    const row=(label,cells)=>{const tr=el('tr');tr.append(el('th',label));for(const c of cells)tr.append(el('td',c));table.append(tr);};
    row(english?'Sessions · prompts':'セッション · 入力',a.agents.map(x=>english?`${x.sessions} · ${x.prompts}`:`${x.sessions} · ${x.prompts} 件`));
    row(english?'Recorded from':'記録',a.agents.map(x=>Object.keys(x.sources).sort().map(k=>k==='hook'?'hooks':(english?'session logs':'会話記録')).join(english?', ':'・')));
    for(const m of ['verification','failures','corrections','followups'])row(pick(agentLabels[m]),a.agents.map(x=>agentRate(x[m],m)));
    row(english?"tsumugi's output":'tsumugi の出力',a.agents.map(x=>x.reached===null?'—':x.reached?(english?'reaches it':'届く'):(english?'does not reach it':'届かない')));
    const wrap=el('div',undefined,'scroll');wrap.append(table);panel.append(wrap);
    for(const x of a.agents)if(x.reached===0)panel.append(el('p',english?`To write proposals for ${workAgents[x.agent]} too, add "${x.agent}" to [outputs] agents in .tsumugi/config.toml.`
      :`提案を ${workAgents[x.agent]} にも届けるには、.tsumugi/config.toml の [outputs] agents に "${x.agent}" を加えてください。`,'warning'));
    panel.append(el('small',english?'Tasks and recording differ between agents: read these as tendencies, not a ranking. tsumugi agents --all-projects adds up all projects.'
      :'作業内容や記録の方法が違うため、優劣ではなく傾向として見てください。全プロジェクトの合計は tsumugi agents --all-projects で確認できます。','muted'));
  }catch{panel.replaceChildren(el('p',english?'Could not compare agents.':'エージェント別の傾向を取得できませんでした。','warning'));}
}
async function showAudit(parent){
  const panel=el('section',undefined,'panel');
  parent.append(panel);
  try{
    const a=await api('audit'),n=v=>v.toLocaleString();
    panel.append(el('h3',english?'Rule health check':'ルールの健康診断'),
      el('p',english?`Instructions ${a.rules} files (${a.always.length} always loaded) · Skills ${a.skills} · about ${n(a.tokens)} tokens (${n(a.always_tokens)} always loaded)`
        :`指示 ${a.rules} ファイル（常に読み込まれるもの ${a.always.length}）· スキル ${a.skills} · 推定 ${n(a.tokens)} トークン（常に読み込まれる分 ${n(a.always_tokens)}）`,'muted'));
    if(a.over_budget)panel.append(el('p',english?'Always-loaded guidance is long. Narrow it with applyTo or move procedures into skills.'
      :'常に読み込まれる指示が長くなっています。applyTo で対象を絞るか、手順はスキルに分けてください。','warning'));
    const check=a.name_check;
    if(check?.status==='partial')panel.append(el('p',english?
      `Code name check incomplete. Checked ${check.checked} of ${check.total}. See tsumugi audit for details.`:
      `コード名の検査は一部未完了（${check.checked}/${check.total} 件を確認）。詳細は tsumugi audit で確認してください。`,'warning'));
    if(a.reviewed?.length)panel.append(el('p',english?'Reviewed or deferred references are listed by tsumugi audit --reviewed.':'判定済み・保留中の参照は tsumugi audit --reviewed で確認できます。','muted'));
    if(!a.findings.length){if(!a.reviewed?.length&&!a.over_budget && check?.status!=='partial')panel.append(el('p',english?'No problems found.':'問題は見つかりませんでした。','muted'));return;}
    for(const f of a.findings.slice(0,30)){
      const item=el('div',undefined,'entry');
      let detail='';
      if(f.kind==='conflict'||f.kind==='duplicate')detail=f.rule+(f.cross_agent?(english?' (files for different agents; fine if deliberate)':'（別のエージェント向けのファイル間。意図的なら問題なし）'):'');
      else if(f.kind==='dead_path')detail='→ '+f.ref+(f.moved_to?(english?` (moved to ${f.moved_to})`:`（${f.moved_to} に移動）`):'');
      else if(f.kind==='stale_name')detail='→ '+f.name+(f.removed_in?(english?` (removed in ${f.removed_in} · ${f.date})`:`（${f.removed_in} · ${f.date} で削除）`)
        :(english?' (removed by uncommitted changes)':'（未コミットの変更で削除）'));
      else if(f.kind==='dead_scope')detail=`${f.key}: ${f.pattern}`+(english?' (fine if the files are yet to be created)':'（これから作るファイル向けなら問題なし）');
      else if(f.kind==='stale_command')detail='→ '+f.command;
      else if(f.kind==='long')detail=english?`about ${n(f.tokens)} tokens`:`約 ${n(f.tokens)} トークン`;
      item.append(el('strong',pick(auditTitles[f.kind])),el('p',f.places.join(', '),'muted'));
      if(detail)item.append(el('p',detail));
      for(const [place,id] of Object.entries(f.review_ids||{})){
        item.append(el('code',place+'  tsumugi audit-review '+id+' preview'));
      }
      panel.append(item);
    }
    if(a.findings.length>30)panel.append(el('p',english?`and ${a.findings.length-30} more (tsumugi audit lists all)`:`ほか ${a.findings.length-30} 件（tsumugi audit で全件）`,'muted'));
    if(a.findings.some(f=>f.review_ids))panel.append(el('p',english?
      'Decide based on project intent. Replace preview with keep, mute or later (7 days) to record your choice.':
      'プロジェクトの意図に合わせて判断してください。preview（修正案）を keep（維持）、mute（非表示）、later（7日保留）に替えると判断を保存します。'));
    if(a.savings)panel.append(el('p',english?`Merging duplicates saves about ${n(a.savings)} tokens.`:`重複をまとめると約 ${n(a.savings)} トークン減らせます。`));
    if(a.findings.some(f=>f.kind==='stale_name'))panel.append(el('p',english?'When the code a rule names is gone, the convention itself may have been withdrawn. Read the commit that removed it before renaming the code in the rule or keeping the rule.'
      :'コードが消えた規則は、名前だけでなく規約そのものが撤回された可能性があります。名前を書き換える前に、削除したコミットを読んで規則を残すか決めてください。'));
    panel.append(el('small',english?'tsumugi never edits rule files. Edit by hand if needed.':'tsumugi はルールファイルを変更しません。必要な場合だけ手で修正してください。','muted'));
  }catch{panel.replaceChildren(el('p',english?'Could not run the rule health check.':'ルールの健康診断を実行できませんでした。','warning'));}
}
function writeLabels(){
  document.querySelector('header .pill').textContent=tr('操作可能 · Local');
  document.querySelector('footer').textContent=tr('保存済みデータを表示中。承認と適用は別の操作です。Hook・CI は下書きのみです。');
}

// Mirrors today.describe: the last seven days, a few next actions and recent results.
const pct=(count,total)=>total?Math.round(100*count/total)+'%':'—';
const topics={conflict:['矛盾する可能性のある指示を確認する','Check rules that may contradict each other'],
  duplicate:['重複している指示を整理する','Merge duplicated rules'],stale:['参照やコマンドを確認する','Review references and commands']};
function recentText(x){
  const recent=x.recent_sessions?(english?` (${x.recent_sessions} in the last 7 days)`:`（うち直近7日間 ${x.recent_sessions}）`)
    :(english?' (none in the last 7 days)':'（直近7日間は記録なし）');
  return evidence(x)+recent;
}
function cleanupText(x){
  const parts=[];
  if(x.conflicts)parts.push(english?`${x.conflicts} possible contradiction(s)`:`矛盾候補 ${x.conflicts}`);
  if(x.duplicates)parts.push((english?`${x.duplicates} duplicate(s)`:`重複 ${x.duplicates}`)+(x.savings?(english?` (saves about ${x.savings.toLocaleString()} tokens)`:`（約 ${x.savings.toLocaleString()} トークン削減見込み）`):''));
  if(x.stale)parts.push(english?`${x.stale} reference(s) to review`:`要確認の参照 ${x.stale}`);
  return parts.join(' · ');
}
const change=r=>{const u=pick(units[r.before.unit]);return `${pick(metrics[r.signal])} ${r.before.count}/${r.before.base} ${u} → ${r.after.count}/${r.after.base} ${u}`;};
function todayMetric(name,value,note){const card=metric(name,value);card.append(el('small',note,'hint'));return card;}
function goTo(x,home){
  const view=x.kind==='proposal'?'proposals':x.kind==='revise'?'history':'diagnostics';
  if(home){openProject(x.project,x.kind==='proposal'?x.id:'',view);return;}
  tab(view);
  if(x.kind==='proposal'){for(const name of ['query','priority','kind','state'])$(name).value='';show(x.id);}
}
function renderToday(box,t,home){
  const a=t.activity,c=a.current,p=a.previous,prev=english?'previous 7 days ':'その前の7日間 ';
  const head=el('div',undefined,'line');
  head.append(el('h2',english?"Today's improvements":'今日の改善'),el('span',english?`Last ${t.days} days`:`直近${t.days}日間`,'badge'));
  const numbers=el('div',undefined,'metrics today-metrics');
  numbers.append(todayMetric(english?'Collected':'収集',a.events.toLocaleString(),english?`events · ${a.sessions} sessions`:`件 · ${a.sessions} セッション`),
    todayMetric(english?'Verified after edits':'編集後の検証率',pct(c.verified,c.edited),`${c.verified}/${c.edited} · ${prev}${pct(p.verified,p.edited)}`),
    todayMetric(english?'Tool failure rate':'ツール失敗率',pct(c.failures,c.calls),`${c.failures}/${c.calls} · ${prev}${pct(p.failures,p.calls)}`));
  box.replaceChildren(head,...(t.waiting?[el('p',waitingText(t.waiting).replaceAll('`',''),'warning')]:[]),numbers);
  const list=el('ol',undefined,'today');
  t.actions.forEach((x,n)=>{
    const item=el('li',undefined,'entry'),text=el('div');
    if(home)text.append(el('small',x.name,'muted'));
    if(x.kind==='proposal'){
      const line=el('div',undefined,'line');
      line.append(el('strong',`${n+1}. ${x.title}`),el('span',tr(x.priority),x.priority==='推奨'?'badge good':'badge'));
      text.append(line,el('small',recentText(x),'hint'),el('small',tr(x.reason),'hint'));
    }else if(x.kind==='revise'){
      text.append(el('strong',`${n+1}. `+(english?'Revisit a deployed proposal with no clear effect: ':'効果が見えない指示を見直す: ')+x.title),el('small',change(x),'hint'));
    }else{
      text.append(el('strong',`${n+1}. ${pick(topics[x.topic])}`),el('small',cleanupText(x),'hint'));
    }
    const button=el('button',english?'Review':'確認する');
    button.addEventListener('click',()=>goTo(x,home));
    item.append(text,button);
    list.append(item);
  });
  if(t.audit_pending)box.append(el('small',english?
    `Checking ${t.audit_pending} project(s) in the background. Refresh to see results.`:
    `${t.audit_pending} 件をバックグラウンドで監査中です。更新すると結果が表示されます。`,'hint'));
  if(t.audit_partial)box.append(el('small',english?'Some rule checks are incomplete. See Diagnostics.':
    '一部の監査が未完了です。診断画面で確認してください。','warning'));
  if(t.actions.length)box.append(list);
  else if(t.state&&t.state.kind!=='quiet')t.waiting||box.append(el('p',stateText(t.state.kind),'muted'));
  else if(!t.audit_pending&&!t.audit_partial)box.append(el('p',english?'Nothing needs your attention right now.':'今すぐ確認したい提案や整理はありません。','muted'));
  if(t.more)box.append(el('p',english?`and ${t.more} more`:`ほか ${t.more} 件`,'muted'));
  if(t.deployed){
    box.append(el('h3',english?'Recent results':'最近の改善成果'));
    for(const r of t.results)box.append(el('p',`✓ ${home?r.name+' · ':''}${r.title||r.proposal} · ${change(r)}`,'result'));
    if(!t.results.length)box.append(el('p',english?`None of the ${t.deployed} deployment(s) shows a clear improvement yet.`:`適用 ${t.deployed} 件のうち、改善傾向を確認できたものはまだありません。`,'muted'));
  }
  box.append(el('small',(english?'Saved data only.':'保存済みデータに基づきます。')+(!t.deployed?'':english?' Results compare equal periods before and after deployment; they are descriptive and do not establish causes.'
    :'改善成果は適用前後の同じ長さの期間を比べた参考値で、原因は断定できません。'),'muted'));
}
// Mirrors common.describe: guidance several projects share, for each agent's user-level instructions.
function placeText(p){
  const parts=[];
  if(p.proposal)parts.push((english?'proposal ':'提案 ')+p.proposal.id+(english?', ':'・')+label(p.proposal.status));
  parts.push(...p.rules.slice(0,3));
  if(p.rules.length>3)parts.push('…');
  return p.name+(english?` (${parts.join(', ')})`:`（${parts.join(', ')}）`);
}
function renderCommon(box,c){
  const head=el('div',undefined,'line');
  head.append(el('h2',english?'Shared across projects':'プロジェクト共通の候補'),el('span',english?`${c.projects} registered`:`登録 ${c.projects}`,'badge'));
  box.replaceChildren(head);
  if(c.projects<2){
    box.append(el('p',english?'Register two or more projects to see guidance they share.':'登録プロジェクトが2件以上になると、共通する指示や提案を表示します。','muted'));
    return;
  }
  const list=el('ol',undefined,'common');
  for(const x of c.candidates.slice(0,5)){
    const item=el('li',undefined,'entry'),lines=el('ul',undefined,'lines');
    if(x.lines.join('\n')!==x.title)for(const line of x.lines.slice(0,3))lines.append(el('li',line));
    item.append(el('strong',x.title),...(lines.childElementCount?[lines]:[]),el('small',(english?`${x.count} of ${c.projects} projects: `:`${x.count}/${c.projects} プロジェクト: `)+x.places.map(placeText).join(', '),'hint'));
    if(x.notes.includes('varies'))item.append(el('small',english?`The wording differs between projects (shown: ${x.source}).`
      :`文面はプロジェクトごとに異なります（上は ${x.source} の文面）。`,'hint warn'));
    if(x.commands.length)item.append(el('small',(english?'Quotes build or test commands: ':'ビルド・テストのコマンドを含みます: ')+x.commands.join(', ')
      +(english?'. Word it so that it fits every project.':'。どのプロジェクトにも当てはまる書き方にしてください。'),'hint warn'));
    if(x.promoted.length){
      item.append(el('small',(english?'✓ Already in user-level instructions: ':'✓ ユーザー共通の指示に記載済み: ')+x.promoted.map(p=>p.label+' '+p.path).join(', '),'hint'));
      if(x.redundant.length)item.append(el('small',(english?'Duplicates you can remove: ':'削除できる重複: ')+x.redundant.map(r=>r.name+' '+r.place).join(', '),'hint'));
      if(x.covered.length)item.append(el('small',(english?'Proposals you can reject as already covered: ':'「既存の指示で対応済み」で却下できる提案: ')+x.covered.map(r=>r.name+' '+r.id).join(', '),'hint'));
    }
    list.append(item);
  }
  box.append(list.childElementCount?list:el('p',english?'No guidance is shared by several projects.':'複数のプロジェクトに共通する指示や提案はありません。','muted'));
  const more=c.candidates.length-5,rest=[];
  if(more>0)rest.push(english?`${more} more`:`ほか ${more} 件`);
  if(c.excluded.length)rest.push(english?`${c.excluded.length} left out as project-specific`:`プロジェクト固有のため除外 ${c.excluded.length} 件`);
  if(rest.length)box.append(el('p',rest.join(' · ')+(english?' · run tsumugi common for details':'（詳細は tsumugi common）'),'muted'));
  box.append(el('h3',english?'User-level instruction files (loaded in every project)':'ユーザー共通の指示ファイル（すべてのプロジェクトで読み込まれます）'));
  const where=el('div',undefined,'destinations');
  for(const d of c.destinations)where.append(el('small',d.label+' · '+d.paths.join(' · '),'hint path'));
  box.append(where,el('small',english?'tsumugi never edits these files or project rule files. Review the text and add it by hand.'
    :'tsumugi はこれらのファイルもプロジェクトのルールファイルも変更しません。内容を確認して手で追加してください。','muted'));
}
const workAgents={claude:'Claude Code',codex:'Codex',copilot:'Copilot'};
// Mirrors worklog.lines: the recent-work section of the handoff, from saved metadata only.
function stateText(kind){ // mirrors state.py
  const text={setup:['このプロジェクトはまだ設定していません。端末で tsumugi を実行してください。','This project is not set up yet. Run tsumugi in a terminal.'],
    empty:['まだ記録がありません。このフォルダで新しいセッションを始めて、何か依頼してください。','No records yet. Start a new agent session in this folder and ask for something.'],
    waiting:['取り込みを待っている記録があります。端末で tsumugi を実行してください。','Captured records are waiting to be imported. Run tsumugi in a terminal.'],
    analyze:['前回の分析より後の記録があります。端末で tsumugi を実行してください。','There are records newer than the last analysis. Run tsumugi in a terminal.']}[kind];
  return text?text[english?1:0]:'';
}
function waitingText(w){
  const d=new Date(w.latest*1000),pad=n=>String(n).padStart(2,'0');
  const at=`${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return english?`⚠ ${w.events} captured event(s) not imported yet (latest ${at}). What follows may be out of date. Run \`tsumugi ingest\`.`
    :`⚠ 未取り込みの記録が ${w.events} 件あります（最新 ${at}）。以下は古い可能性があります。\`tsumugi ingest\` で取り込めます。`;
}
function recentWorkLines(w){
  const out=[],pad=n=>String(n).padStart(2,'0'),hm=ts=>{const d=new Date(ts*1000);return pad(d.getHours())+':'+pad(d.getMinutes());},
    day=ts=>{const d=new Date(ts*1000);return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;};
  const names=(items,more)=>items.map(x=>Array.isArray(x)?'`'+x[0]+'`'+x[1]:'`'+x+'`').join(', ')+(more?(english?` and ${more} more`:` ほか ${more} 件`):'');
  const times=n=>n>1?(english?` (${n}×)`:`（${n}回）`):'';
  if(w.waiting)out.push(waitingText(w.waiting));
  const s=w.session;
  if(s){
    const span=`${day(s.start)} ${hm(s.start)}`+(english?'–':'〜')+(day(s.start)===day(s.end)?hm(s.end):`${day(s.end)} ${hm(s.end)}`);
    const agent=workAgents[s.agent]||(english?'agent unknown':'エージェント不明');
    out.push(english?`Last session: ${span} · ${agent} · ${s.prompts} prompt(s) · ${s.edits} edit(s)`:`最後のセッション: ${span} · ${agent} · 入力 ${s.prompts} 件 · 編集 ${s.edits} 回`);
  }else out.push(english?`No work recorded in the last ${w.days} days.`:`直近${w.days}日間の作業記録はありません。`);
  const today=Object.entries(w.today||{});
  if(today.length)out.push((english?'Last 24 hours: ':'直近24時間: ')+today.map(([a,n])=>english?`${workAgents[a]||'unknown'} ${n} session(s)`:`${workAgents[a]||'不明'} ${n} セッション`).join(english?', ':'・'));
  if(w.files&&w.files.length)out.push((english?'Files edited: ':'編集したファイル: ')+names(w.files.map(f=>[f.path,times(f.count)]),w.more_files));
  const v=w.verification;
  if(v){
    const at=hm(v.ts);
    out.push({passed:english?`Last check: ✓ passed \`${v.command}\` (${at})`:`最後の検証: ✓ 成功 \`${v.command}\`（${at}）`,
      failed:english?`Last check: ✗ failed \`${v.command}\` (${at})`:`最後の検証: ✗ 失敗 \`${v.command}\`（${at}）`,
      unknown:english?`Last check: ran \`${v.command}\` (${at}); the records do not show whether it passed`:`最後の検証: \`${v.command}\`（${at}）を実行。成否は記録から分かりません`,
      stale:english?`Last check: ⚠ files were edited after \`${v.command}\` (${at})`:`最後の検証: ⚠ \`${v.command}\`（${at}）の後に編集があります`,
      missing:english?`Last check: ⚠ no test or build after the last edit (${at})`:`最後の検証: ⚠ 編集（${at}）の後にテストやビルドを実行していません`}[v.status]);
  }
  if(w.failing&&w.failing.length)out.push((english?'Commands that last failed: ':'失敗したまま終わったコマンド: ')+w.failing.map(f=>'`'+f.command+'`'+times(f.count)).join(', '));
  return out;
}
async function showWork(){
  const box=$('handoff-work'),g=generation;
  try{
    const w=await api('work');
    if(g!==generation)return;
    const list=el('ul',undefined,'work');
    for(const line of recentWorkLines(w)){const li=el('li');line.split('`').forEach((part,i)=>li.append(i%2?el('code',part):part));list.append(li);}
    box.replaceChildren(el('h2',english?'Recent work':'直近の作業'),
      el('p',english?'From saved records: file names, command names, counts and times. The handoff includes this; prompts and answers are left out.'
        :'保存済みの記録から、ファイル名・コマンド名・回数・時刻だけをまとめます。引き継ぎにもこの内容が入ります。会話の本文は入れません。','muted'),list);
  }catch(e){if(g===generation)box.replaceChildren(el('p',(english?'Could not load recent work · ':'直近の作業を取得できませんでした · ')+e.message,'warning'));}
}
async function showToday(){
  const box=$('today-content'),g=generation;
  if(!box.childElementCount)box.append(el('p',tr('読み込み中…'),'muted'));
  try{const t=await api('today');if(g===generation)renderToday(box,t,false);}
  catch(e){if(g===generation)box.replaceChildren(el('p',(english?"Could not load today's improvements · ":'今日の改善を取得できませんでした · ')+e.message,'warning'));}
}
