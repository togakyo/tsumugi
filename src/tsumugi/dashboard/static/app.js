'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1);
// Keep the secret in the current tab only; never send it in a URL or persist it.
if(token) history.replaceState(null,'',location.pathname);
let csrf='', project='', multi=false, indexData=null;
let rows=[], chosen='', generation=0, detailGeneration=0;
function el(tag,value,cls){const n=document.createElement(tag);if(value!==undefined)n.textContent=String(value);if(cls)n.className=cls;return n;}
function message(s){$('message').textContent=s;}
function time(v){return v?new Date(v*1000).toLocaleString('ja-JP'):'未記録';}
const labels={pending:'未承認',accepted:'承認済み',rejected:'却下',none:'未適用',staged:'下書き',applied:'適用済み',rolled_back:'取消済み',writing:'書き込み中断の可能性',undoing:'取消中断の可能性',failed:'失敗'};
const label=v=>labels[v]||v;
async function api(path){
  if(project && path!=='projects') path+=(path.includes('?')?'&':'?')+'project='+encodeURIComponent(project);
  const r=await fetch('/api/'+path,{headers:{Authorization:'Bearer '+token},cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||'データ取得失敗');return data;}
function metric(name,value){const card=el('div',undefined,'metric');card.append(el('span',name),el('strong',value));return card;}
function overview(o){
  $('project-name').textContent=o.repo.split('/').pop();
  $('repo').textContent=o.repo;
  $('live-status').textContent=o.handoff_auto?'自動更新が有効です。次のエージェントには .tsumugi/HANDOFF.live.md を指定してください。':'自動更新は停止中です。開始時に目的や決定事項を追加できます。';
  $('live-command').textContent=o.handoff_auto?'tsumugi handoff --stop-auto':'tsumugi handoff --auto';
  $('handoff-command').textContent='tsumugi handoff --goal "作業目的" --decision "決定事項" --result "確認した結果" --next "次の作業" --stdout';
  $('metrics').replaceChildren(metric('保存イベント（全期間）',o.events),metric('改善提案',o.proposal_count),
    metric('未承認',o.pending),metric('承認済み',o.accepted));
  $('summary').textContent=`最終収集: ${time(o.last_event)} ｜ 最終分析: ${time(o.last_run?.ts)} ｜ 設定上の分析期間: ${o.lookback_days}日`;
  const w=$('warnings');
  w.replaceChildren();
  w.append(el('p',o.health+' · '+o.advice,o.health==='受信済み'?'muted':'warning'));
  if(o.blocked)w.append(el('p',`${o.blocked}件の提案に却下または実行ポリシー上の制約があります。`,'warning'));
  if(o.incomplete.length)w.append(el('p',`${o.incomplete.length}件の未完了適用台帳があります。履歴と実ファイルを確認してください。`,'warning'));
  const d=$('diagnostics-content');
  d.replaceChildren(el('p',`登録: ${o.registered?'済み':'未登録'} / プロンプト数（全期間）: ${o.prompts}`),
    el('p',`hook経由の受信（全期間）: ${o.hook_events} 件（うちプロンプト ${o.hook_prompts} 件）`),
    el('p',`会話記録からの取り込み（全期間）: ${o.log_events} 件`));
  for(const h of o.hooks){
    const item=el('div',undefined,'entry');
    item.append(el('strong',!h.installed?'未設定':h.note==='OK'?'設定確認 OK':'要確認'),el('p',h.path));
    if(h.installed && h.note!=='OK')item.append(el('p',h.note,'muted'));
    d.append(item);
  }
  d.append(el('p','設定の確認だけでは Claude Code / Copilot からの受信は分かりません。受信件数も確認してください。','muted'));
}
function renderList(){const q=$('query').value.toLowerCase(),k=$('kind').value,s=$('state').value;const shown=rows.filter(p=>(!$('priority').value||p.priority===$('priority').value)&&(!k||p.kind===k)&&(!s||p.review_status===s)&&`${p.title} ${p.id}`.toLowerCase().includes(q));$('count').textContent=`${shown.length} / ${rows.length} 件`;$('list').replaceChildren();for(const p of shown){const b=el('button',undefined,'proposal');b.setAttribute('aria-current',String(p.id===chosen));b.append(el('span',p.priority,p.priority==='推奨'?'badge good':'badge'),el('strong',p.title),el('small',`${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}${p.policy_issue||p.vetoed?' · 制約あり':''}`));b.addEventListener('click',()=>show(p.id));$('list').append(b);}if(!shown.length)$('list').append(el('p',rows.length?'条件に一致する提案がありません。':'提案がありません。tsumugi run を実行してください。','muted'));}
function section(parent,title,content){parent.append(el('h3',title),el('pre',content||'（なし）'));}
async function show(id){chosen=id;renderList();const g=++detailGeneration;const d=$('detail');d.replaceChildren(el('p','詳細を読み込み中…','muted'));try{const p=await api('proposal?id='+encodeURIComponent(id));if(g!==detailGeneration)return;d.replaceChildren(el('h2',p.title),el('p',`${p.id} · ${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}`,'muted'));d.append(el('p',p.priority+' · '+p.reason,'reason'),
  el('p',evidence(p)+' ／ 確信度 '+Math.round(p.confidence*100)+'%（提案生成時）','muted'));
  for(const hit of p.matches)d.append(el('p',hit.kind+' · '+hit.path+'（適用範囲を確認）','warning'));
  if(p.vetoed)d.append(el('p','却下または関連シグナルの抑止対象です。','warning'));if(p.policy_issue)d.append(el('p',`生成保留: ${p.policy_issue}`,'warning'));if(p.conflicts.length)d.append(el('p',`既存ファイルとの競合: ${p.conflicts.join(', ')}。自動上書きは行いません。`,'warning'));section(d,'提案の根拠',p.rationale);section(d,'提案内容',p.content);section(d,'関連シグナル',p.evidence.join('\n'));section(d,'リビジョン',p.revision);if(!Object.keys(p.diffs).length)d.append(el('p','生成ファイルなし、またはポリシーにより生成保留。','muted'));for(const [path,diff] of Object.entries(p.diffs)){d.append(el('h3',path));const pre=el('pre');for(const line of (diff||'差分なし').split('\n'))pre.append(el('span',line+'\n',line.startsWith('+')?'diff-add':line.startsWith('-')?'diff-del':''));d.append(pre);}if(csrf && !p.vetoed && !p.policy_issue && ['instruction','skill','prompt'].includes(p.kind)){
    const actions=el('div',undefined,'actions');
    if(p.review_status==='accepted')actions.append(actionButton('revoke','承認を取り消す',p.id,p.revision,p.title));
    if(!p.existing && p.targets.length && p.deploy_status!=='applied'){
      const accepted=p.review_status==='accepted';
      actions.append(actionButton(accepted?'apply':'accept',accepted?'新規ファイルを作成':'この版を承認',p.id,p.revision,[p.title,...p.targets].join('\n')));
    }
    d.append(actions);
  }
  const cmds=[`tsumugi show ${p.id}`];if(!p.vetoed&&!p.policy_issue&&!p.conflicts.length&&Object.keys(p.diffs).length&&!['hook','workflow'].includes(p.kind)){if(p.review_status!=='accepted')cmds.push(`tsumugi accept ${p.id} --revision ${p.revision}`);cmds.push(`tsumugi apply --id ${p.id} --mode write`);}d.append(el('h3','CLIで確認・操作'),el('pre',cmds.join('\n')));d.append(el('p','CLIは対象リポジトリ内で実行してください。承認・適用時も安全性チェックが必要です。Hook/CIは直接適用できません。','muted'));}catch(e){if(g===detailGeneration)d.replaceChildren(el('p',e.message,'warning'));}}
function showHistory(h){const d=$('history-content');d.replaceChildren(el('h2','ローカル適用'));if(h.deployments.length)showEffects(d);if(!h.deployments.length)d.append(el('p','適用履歴なし','muted'));for(const x of h.deployments){const item=el('div',undefined,'entry');item.append(el('strong',`${label(x.status)} · ${time(x.ts)}`),el('p',x.id,'muted'),el('pre',Object.keys(x.manifest).join('\n')||'対象ファイルなし'));if(x.status==='applied')item.append(el('p',`取消コマンド: tsumugi undo ${x.id}`));if(csrf && x.status==='applied')item.append(actionButton('undo','適用を取り消す',x.id,'','今回作成した未追跡ファイルを削除します。\n'+Object.keys(x.manifest).join('\n')));
d.append(item);}d.append(el('h2','レビュー履歴'));if(!h.reviews.length)d.append(el('p','レビュー履歴なし','muted'));for(const r of h.reviews){const item=el('div',undefined,'entry');item.append(el('strong',`${label(r.action)} · ${r.proposal_id}`),el('p',`${time(r.ts)} · ${r.revision}`,'muted'));d.append(item);}}
function evidence(p){
  return p.occurrences ? '関連記録 最大'+p.occurrences+'件 · '+p.session_count+'セッション' : '関連記録の件数は不明';
}
function renderHome(){
  const {projects, recommended, review}=indexData;
  const examples=$('examples');
  examples.replaceChildren();
  for(const row of indexData.examples){
    const item=el('div',undefined,'row');
    item.append(el('small',row.name,'muted'),el('strong',row.title),el('small',row.trend,'hint'),el('code',row.preview));
    examples.append(item);
  }
  if(!examples.childElementCount)examples.append(el('p','共有できる適用例はありません。','muted'));
  const attention=p=>p.health!=='受信済み';
  const count=projects.filter(attention).length;
  const sum=key=>projects.reduce((n,p)=>n+(p[key]||0),0);
  $('totals').replaceChildren(metric('登録プロジェクト',projects.length),metric('要確認',count),
    metric('未承認の提案',sum('pending')),metric('保存イベント',sum('events')));
  const list=$('projects'), picks=$('picks');
  list.replaceChildren();
  picks.replaceChildren();
  for(const p of projects){
    if($('needs-review').checked&&!attention(p))continue;
    const item=el(p.available?'button':'div',undefined,'row');
    const top=el('div',undefined,'line');
    top.append(el('strong',p.name), el('span',p.health,'badge '+(attention(p)?'warn':'good')));
    item.append(top,el('small',p.repo,'muted'));
    if(p.available){
      item.append(el('p','最終入力 '+time(p.last_prompt)+'  ·  未承認 '+p.pending+' 件  ›'));
      item.addEventListener('click',()=>openProject(p.key));
    }
    if(attention(p))item.append(el('small',p.advice,'hint'));
    list.append(item);
  }
  if(!list.childElementCount) list.append(el('p',projects.length?'要確認のプロジェクトはありません。':'プロジェクトで tsumugi setup を実行し、画面を起動し直してください。','muted'));
  $('review-heading').hidden=!review.length;
  $('review-list').replaceChildren();
  for(const p of [...recommended,...review]){
    const item=el('button',undefined,'row');
    item.append(el('small',p.name,'muted'),el('strong',p.title),el('small',evidence(p),'hint'));
    item.addEventListener('click',()=>openProject(p.project,p.id));
    (p.priority==='推奨'?picks:$('review-list')).append(item);
  }
  if(!recommended.length) picks.append(el('p','現在、推奨に該当する提案はありません。','muted'));
}
function tab(name){
  for(const button of document.querySelectorAll('[data-tab]')){
    const active=button.dataset.tab===name;
    button.setAttribute('aria-pressed',String(active));
    $(button.dataset.tab).hidden=!active;
  }
}
function openProject(key,id=''){
  project=key; chosen=id; rows=[];
  for(const name of ['query','priority','kind','state'])$(name).value='';
  tab('proposals');
  refresh();
  window.scrollTo(0,0);
}
async function refresh(){
  if(!token){message('認証トークンがありません。端末に表示された元のURLを開き直してください。');return;}
  const g=++generation;
  ++detailGeneration;
  $('refresh').disabled=true;
  $('back').hidden=!(multi && project);
  $('home').hidden=$('project').hidden=true;
  message('読み込み中…');
  try{
    if(!project){
      const data=await api('projects');
      if(g!==generation)return;
      csrf=data.csrf||'';
      if(csrf){
        document.querySelector('header .pill').textContent='操作可能 · Local';
        document.querySelector('footer').textContent='保存済みデータを表示中。承認と適用は別の操作です。Hook・CI は下書きのみです。';
      }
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
    $('kind').replaceChildren(new Option('すべて',''),...Array.from(new Set(rows.map(p=>p.kind))).sort().map(v=>new Option(v,v)));
    if([...$('kind').options].some(x=>x.value===k))$('kind').value=k;
    renderList();
    showHistory(h);
    $('project').hidden=false;
    message('');
    if(chosen&&rows.some(p=>p.id===chosen))show(chosen);
    else{
      chosen='';
      $('detail').replaceChildren(el('h2','提案の詳細'),el('p','一覧から選択してください。','muted'));
    }
  }catch(e){if(g===generation)message('取得失敗 · '+e.message);}
  finally{if(g===generation)$('refresh').disabled=false;}
}
for(const id of ['query','kind','state','priority'])$(id).addEventListener(id==='query'?'input':'change',renderList);
for(const b of document.querySelectorAll('[data-tab]'))b.addEventListener('click',()=>tab(b.dataset.tab));
$('refresh').addEventListener('click',refresh);
$('needs-review').addEventListener('change',renderHome);
$('back').addEventListener('click',()=>openProject(''));
$('copy-handoff').addEventListener('click',async ()=>{
  try{await navigator.clipboard.writeText($('handoff-command').textContent);message('コマンドをコピーしました。');}
  catch{message('上のコマンドを選択してコピーしてください。');}
});
refresh();

function actionButton(action,title,id,revision,description){
  const button=el('button',title);
  const key=project;
  button.addEventListener('click',async()=>{
    if(key!==project || !confirm([title,$('repo').textContent,description,id].join('\n')))return;
    button.disabled=true;
    try{
      const response=await fetch('/api/action',{method:'POST',cache:'no-store',
        headers:{Authorization:'Bearer '+token,'Content-Type':'application/json','X-CSRF-Token':csrf},
        body:JSON.stringify({project:key,action,id,revision,confirm:true})});
      const result=await response.json();
      if(!response.ok)throw Error(result.error);
      if(project!==key)return;
      await refresh();
      if(project===key && !$('project').hidden)message(title+' · 完了 '+(result.warning||''));
    }catch(error){if(project===key){message(error.message);alert(error.message);}}
    finally{button.disabled=false;}
  });
  return button;
}
function rate(count,total){
  return total ? Math.round(100*count/total)+'%（'+count+'/'+total+'）' : '記録なし';
}
async function showEffects(parent){
  const panel=el('section',undefined,'panel');
  parent.append(panel);
  try{
    const data=await api('effects');
    if(!data){panel.remove();return;}
    panel.append(el('h3','直近の適用前後 · 各 '+Math.ceil(data.seconds/3600)+' 時間以内'));
    for(const [name,item] of [['適用前',data.before],['適用後',data.after]]){
      panel.append(el('p',name+'　編集後の検証率 '+rate(item.verified,item.edited)+'　ツール失敗率 '+rate(item.failures,item.calls)));
    }
    panel.append(el('small','適用時点をまたぐセッションを除いた参考値です。作業内容の違いによっても変動します。','muted'));
  }catch{panel.textContent='前後の比較を取得できませんでした。';}
}
