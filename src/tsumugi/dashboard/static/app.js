'use strict';
const $=id=>document.getElementById(id);
let token=location.hash.slice(1);
// Keep the secret in the current tab only; never send it in a URL or persist it.
if(token) history.replaceState(null,'',location.pathname);
let rows=[], chosen='', generation=0, detailGeneration=0;
function el(tag,value,cls){const n=document.createElement(tag);if(value!==undefined)n.textContent=String(value);if(cls)n.className=cls;return n;}
function message(s){$('message').textContent=s;}
function time(v){return v?new Date(v*1000).toLocaleString('ja-JP'):'未記録';}
const labels={pending:'未承認',accepted:'承認済み',rejected:'却下',none:'未適用',staged:'下書き',applied:'適用済み',rolled_back:'取消済み',writing:'書き込み中断の可能性',undoing:'取消中断の可能性',failed:'失敗'};
const label=v=>labels[v]||v;
async function api(path){const r=await fetch('/api/'+path,{headers:{Authorization:'Bearer '+token},cache:'no-store'});const data=await r.json();if(!r.ok)throw Error(data.error||'データ取得失敗');return data;}
function metric(name,value){const card=el('div',undefined,'metric');card.append(el('span',name),el('strong',value));return card;}
function overview(o){
  $('repo').textContent=o.repo;
  $('metrics').replaceChildren(metric('保存イベント（全期間）',o.events),metric('改善提案',o.proposal_count),
    metric('未承認',o.pending),metric('承認済み',o.accepted));
  $('summary').textContent=`最終収集: ${time(o.last_event)} ｜ 最終分析: ${time(o.last_run?.ts)} ｜ 設定上の分析期間: ${o.lookback_days}日`;
  const w=$('warnings');
  w.replaceChildren();
  if(!o.registered){
    w.append(el('p','未登録のプロジェクトです。tsumugi setup で収集先を選択してください。','warning'));
  }else if(!o.hook_events && o.log_events){
    w.append(el('p',`hook 経由の記録はなく、Claude Code / Codex の会話記録から ${o.log_events} 件を取り込んでいます。`,'muted'));
  }else if(!o.hook_events){
    const note=o.events?'保存済みの履歴に hook 経由の記録がありません。':'保存済みイベントがありません。';
    w.append(el('p',note+'tsumugi doctor --self-test で収集経路を確認し、Claude Code または Copilot で作業した後に tsumugi doctor を実行してください。','warning'));
  }else if(!o.hook_prompts){
    w.append(el('p','hook 経由のプロンプトは未確認です。入力後に tsumugi doctor で受信件数を確認してください。','warning'));
  }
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
function renderList(){const q=$('query').value.toLowerCase(),k=$('kind').value,s=$('state').value;const shown=rows.filter(p=>(!k||p.kind===k)&&(!s||p.review_status===s)&&`${p.title} ${p.id}`.toLowerCase().includes(q));$('count').textContent=`${shown.length} / ${rows.length} 件`;$('list').replaceChildren();for(const p of shown){const b=el('button',undefined,'proposal');b.setAttribute('aria-current',String(p.id===chosen));b.append(el('strong',p.title),el('small',`${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}${p.policy_issue||p.vetoed?' · 制約あり':''}`));b.addEventListener('click',()=>show(p.id));$('list').append(b);}if(!shown.length)$('list').append(el('p',rows.length?'条件に一致する提案がありません。':'提案がありません。tsumugi run を実行してください。','muted'));}
function section(parent,title,content){parent.append(el('h3',title),el('pre',content||'（なし）'));}
async function show(id){chosen=id;renderList();const g=++detailGeneration;const d=$('detail');d.replaceChildren(el('p','詳細を読み込み中…','muted'));try{const p=await api('proposal?id='+encodeURIComponent(id));if(g!==detailGeneration)return;d.replaceChildren(el('h2',p.title),el('p',`${p.id} · ${p.kind} · risk ${p.risk} · ${label(p.review_status)} / ${label(p.deploy_status)}`,'muted'));if(p.vetoed)d.append(el('p','却下または関連シグナルの抑止対象です。','warning'));if(p.policy_issue)d.append(el('p',`生成保留: ${p.policy_issue}`,'warning'));if(p.conflicts.length)d.append(el('p',`既存ファイルとの競合: ${p.conflicts.join(', ')}。自動上書きは行いません。`,'warning'));section(d,'提案の根拠',p.rationale);section(d,'提案内容',p.content);section(d,'関連シグナル',p.evidence.join('\n'));section(d,'リビジョン',p.revision);if(!Object.keys(p.diffs).length)d.append(el('p','生成ファイルなし、またはポリシーにより生成保留。','muted'));for(const [path,diff] of Object.entries(p.diffs)){d.append(el('h3',path));const pre=el('pre');for(const line of (diff||'差分なし').split('\n'))pre.append(el('span',line+'\n',line.startsWith('+')?'diff-add':line.startsWith('-')?'diff-del':''));d.append(pre);}const cmds=[`tsumugi show ${p.id}`];if(!p.vetoed&&!p.policy_issue&&!p.conflicts.length&&Object.keys(p.diffs).length&&!['hook','workflow'].includes(p.kind)){if(p.review_status!=='accepted')cmds.push(`tsumugi accept ${p.id} --revision ${p.revision}`);cmds.push(`tsumugi apply --id ${p.id} --mode write`);}d.append(el('h3','CLIで確認・操作'),el('pre',cmds.join('\n')));d.append(el('p','CLIは対象リポジトリ内で実行してください。承認・適用時も安全性チェックが必要です。Hook/CIは直接適用できません。','muted'));}catch(e){if(g===detailGeneration)d.replaceChildren(el('p',e.message,'warning'));}}
function showHistory(h){const d=$('history-content');d.replaceChildren(el('h2','ローカル適用'));if(!h.deployments.length)d.append(el('p','適用履歴なし','muted'));for(const x of h.deployments){const item=el('div',undefined,'entry');item.append(el('strong',`${label(x.status)} · ${time(x.ts)}`),el('p',x.id,'muted'),el('pre',Object.keys(x.manifest).join('\n')||'対象ファイルなし'));if(x.status==='applied')item.append(el('p',`取消コマンド: tsumugi undo ${x.id}`));d.append(item);}d.append(el('h2','レビュー履歴'));if(!h.reviews.length)d.append(el('p','レビュー履歴なし','muted'));for(const r of h.reviews){const item=el('div',undefined,'entry');item.append(el('strong',`${label(r.action)} · ${r.proposal_id}`),el('p',`${time(r.ts)} · ${r.revision}`,'muted'));d.append(item);}}
async function refresh(){if(!token){message('認証トークンがありません。端末に表示された元のURLを開き直してください。');return;}const g=++generation;++detailGeneration;message('読み込み中…');$('refresh').disabled=true;try{const {overview:o,proposals:p,history:h}=await api('dashboard');if(g!==generation)return;overview(o);rows=p;const k=$('kind').value;$('kind').replaceChildren(new Option('すべて',''),...Array.from(new Set(rows.map(p=>p.kind))).sort().map(v=>new Option(v,v)));if([...$('kind').options].some(x=>x.value===k))$('kind').value=k;renderList();showHistory(h);if(chosen&&rows.some(p=>p.id===chosen))show(chosen);else{chosen='';$('detail').replaceChildren(el('h2','提案の詳細'),el('p','一覧から選択してください。','muted'));}message('');}catch(e){if(g===generation){message('取得失敗: '+e.message);rows=[];chosen='';$('metrics').replaceChildren();$('summary').textContent='';$('repo').textContent='';$('warnings').replaceChildren();$('list').replaceChildren();$('count').textContent='';$('detail').replaceChildren();$('history-content').replaceChildren();$('diagnostics-content').replaceChildren();}}finally{if(g===generation)$('refresh').disabled=false;}}
for(const id of ['query','kind','state'])$(id).addEventListener(id==='query'?'input':'change',renderList);for(const b of document.querySelectorAll('[data-tab]'))b.addEventListener('click',()=>{for(const x of document.querySelectorAll('[data-tab]')){const selected=x===b;x.setAttribute('aria-pressed',String(selected));$(x.dataset.tab).hidden=!selected;}});$('refresh').addEventListener('click',refresh);refresh();
