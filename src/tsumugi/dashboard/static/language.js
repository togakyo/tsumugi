'use strict';
// Only translate interface strings. Repository text and diffs are never rewritten.
const translations = {
  "未記録": "Not recorded",
  "未承認": "Pending",
  "承認済み": "Approved",
  "却下": "Rejected",
  "未適用": "Not applied",
  "下書き": "Staged",
  "適用済み": "Applied",
  "取消済み": "Rolled back",
  "書き込み中断の可能性": "Write possibly interrupted",
  "取消中断の可能性": "Rollback possibly interrupted",
  "失敗": "Failed",
  "データ取得失敗": "Could not retrieve data",
  "自動更新が有効です。次のエージェントには .tsumugi/HANDOFF.live.md を指定してください。": "Automatic updates are on. Point the next agent to .tsumugi/HANDOFF.live.md.",
  "自動更新は停止中です。開始時に目的や決定事項を追加できます。": "Automatic updates are off. You can add your goal and decisions when enabling them.",
  "tsumugi handoff --goal \"作業目的\" --decision \"決定事項\" --result \"確認した結果\" --next \"次の作業\" --stdout": "tsumugi handoff --lang en --goal \"Goal\" --decision \"Decision\" --result \"Result\" --next \"Next step\" --stdout",
  "保存イベント（全期間）": "Saved events (all time)",
  "改善提案": "Proposals",
  "受信済み": "Active",
  "済み": "Yes",
  "未登録": "Unregistered",
  "未設定": "Not configured",
  "設定確認 OK": "Configuration OK",
  "要確認": "Needs attention",
  "設定の確認だけでは Claude Code / Copilot からの受信は分かりません。受信件数も確認してください。": "Check event counts to confirm that Claude Code or Copilot is sending data.",
  "推奨": "Recommended",
  " · 制約あり": " · Restricted",
  "条件に一致する提案がありません。": "No matching proposals.",
  "提案がありません。tsumugi run を実行してください。": "No proposals yet. Run tsumugi run.",
  "（なし）": "(None)",
  "詳細を読み込み中…": "Loading details…",
  " ／ 確信度 ": " / Confidence ",
  "%（提案生成時）": "% at generation",
  "（適用範囲を確認）": " (check scope)",
  "却下または関連シグナルの抑止対象です。": "Rejected or linked to a suppressed signal.",
  "提案の根拠": "Rationale",
  "提案内容": "Proposal",
  "関連シグナル": "Related signals",
  "リビジョン": "Revision",
  "生成ファイルなし、またはポリシーにより生成保留。": "No output files or generation blocked by policy.",
  "差分なし": "No differences",
  "承認を取り消す": "Revoke approval",
  "新規ファイルを作成": "Create new files",
  "この版を承認": "Approve this revision",
  "CLIで確認・操作": "Review and manage in the CLI",
  "CLIは対象リポジトリ内で実行してください。承認・適用時も安全性チェックが必要です。Hook/CIは直接適用できません。": "Run these commands in the repository. Safety checks apply to approval and deployment. Hooks and CI are drafts only.",
  "ローカル適用": "Local deployments",
  "適用履歴なし": "No deployments",
  "対象ファイルなし": "No files",
  "適用を取り消す": "Undo deployment",
  "今回作成した未追跡ファイルを削除します。\n": "This deletes the untracked files created by this deployment.\n",
  "レビュー履歴": "Review history",
  "レビュー履歴なし": "No reviews",
  "関連記録 最大": "Up to ",
  "件 · ": " records · ",
  "セッション": " sessions",
  "関連記録の件数は不明": "Record count unavailable",
  "共有できる適用例はありません。": "No examples available for reuse.",
  "登録プロジェクト": "Registered projects",
  "未承認の提案": "Pending proposals",
  "保存イベント": "Saved events",
  "最終入力 ": "Last input ",
  "  ·  未承認 ": "  ·  Pending ",
  " 件  ›": "  ›",
  "要確認のプロジェクトはありません。": "No projects need attention.",
  "プロジェクトで tsumugi setup を実行し、画面を起動し直してください。": "Run tsumugi setup in a project and restart the dashboard.",
  "現在、推奨に該当する提案はありません。": "No recommendations yet.",
  "認証トークンがありません。端末に表示された元のURLを開き直してください。": "Missing authentication token. Reopen the original URL from your terminal.",
  "読み込み中…": "Loading…",
  "操作可能 · Local": "Actions enabled · Local",
  "保存済みデータを表示中。承認と適用は別の操作です。Hook・CI は下書きのみです。": "Showing saved data. Approval and deployment are separate actions. Hooks and CI are drafts only.",
  "すべて": "All",
  "提案の詳細": "Proposal details",
  "一覧から選択してください。": "Select a proposal from the list.",
  "取得失敗 · ": "Could not load data · ",
  "コマンドをコピーしました。": "Command copied.",
  "上のコマンドを選択してコピーしてください。": "Select and copy the command above.",
  " · 完了 ": " · Done ",
  "記録なし": "No data",
  "直近の適用前後 · 各 ": "Latest deployment · Up to ",
  " 時間以内": " h on each side",
  "適用前": "Before",
  "適用後": "After",
  "　編集後の検証率 ": " · Verification after edits ",
  "　ツール失敗率 ": " · Tool failures ",
  "適用時点をまたぐセッションを除いた参考値です。作業内容の違いによっても変動します。": "Excludes sessions spanning deployment. Differences in tasks may also affect these rates.",
  "前後の比較を取得できませんでした。": "Could not load the comparison.",
  "要検討": "Review",
  "参考情報": "For reference",
  "未確認": "Unconfirmed",
  "最近の記録なし": "No recent activity",
  "却下・抑止または実行制限あり": "Rejected, suppressed or restricted",
  "観測結果のみ": "Observation only",
  "承認済み。適用状況を確認": "Approved. Check deployment status.",
  "影響範囲と権限を確認": "Review scope and permissions.",
  "既存ルールと照合し、適用範囲を確認": "Compare existing rules and check scope.",
  "対象ファイルが存在。差分を確認": "Target already exists. Review the diff.",
  "複数のセッションで繰り返し発生し、リスクが低い": "Repeated across sessions with low risk.",
  "頻度または確信度の根拠が限られる": "Limited evidence for frequency or confidence.",
  "記録のあるエージェントは出力先を読まない": "The agents in the records do not read the output.",
  "勧めるコマンドが最近使われていない": "The suggested command has not been used recently.",
  "最近のセッションでは発生していない": "Not seen in recent sessions.",
  "未完了の適用があります。履歴と実ファイルを確認してください。": "Incomplete deployment. Check history and files.",
  "収集設定に警告があります。tsumugi doctor で確認してください。": "Collection configuration warning. Run tsumugi doctor.",
  "tsumugi setup で収集先を設定してください。": "Run tsumugi setup to register this project.",
  "入力の受信実績がありません。tsumugi doctor --self-test で収集経路を確認できます。": "No input yet. Run tsumugi doctor --self-test to check collection.",
  "未取り込みの記録があります。tsumugi ingest で取り込んでください。": "Captured events are not imported yet. Run tsumugi ingest.",
  "7日以上入力の記録がありません。作業していた場合は tsumugi doctor を実行してください。": "No input for seven days. If you worked here, run tsumugi doctor.",
  "過去7日間に入力の記録があります。": "Input received in the past seven days.",
  "登録先と設定、保存データを確認してください。": "Check registration, settings and saved data.",
  "矛盾候補": "Possible conflict",
  "重複候補": "Possible duplicate",
  "形式を読めません": "Unreadable format",
  "コマンド形式が不正です": "Invalid command format",
  "操作できません。更新して提案の版、承認状態、ファイルの競合を確認してください。": "Refresh and check revision, approval and file conflicts.",
  "操作に失敗しました。履歴を確認してください。": "Action failed. Check the history.",
  "適用済み・個別測定なし": "Applied · No individual measurement",
  "改善傾向": "Improving",
  "改善未確認": "No clear improvement",
  "データ不足": "Insufficient data",
  "検証": "Verified",
  "保留": "Snoozed",
  "復元": "Restored",
  "保留中": "Snoozed",
  " · 保留中": " · Snoozed",
  "あとで検討（14日）": "Snooze for 14 days",
  "却下の理由": "Reason for rejection",
  "却下・保留を取り消す": "Undo rejection or snooze",
  "却下・保留中の提案": "Rejected and snoozed proposals",
  "却下・保留中の提案はありません。": "No rejected or snoozed proposals.",
  "却下・保留の一覧を取得できませんでした。": "Could not load rejected and snoozed proposals.",
  "理由なし": "No reason",
  "直近の提案生成": "Last proposal generation",
  "OpenAI 互換": "OpenAI-compatible",
  "規則ベース": "Rules",
  "新規提案なし": "No new proposals",
  "HANDOFF.live.md を更新できませんでした。tsumugi handoff --auto で状態を確認してください。": "Could not update HANDOFF.live.md. Run tsumugi handoff --auto."
};
let english=document.documentElement.lang==='en';
function tr(value){
  return english && Object.hasOwn(translations,value) ? translations[value] : value;
}
function trendLabel(value){
  return english ? value.replace(/適用済み・個別測定なし|改善傾向|改善未確認|データ不足|検証|失敗/g,tr) : value;
}
function hookNote(note){
  return english ? tr(note).replace('Pythonが見つかりません: ','Missing Python: ')
    .replace('未設定のイベント: ','Missing events: ').replace('（tsumugi',' (tsumugi').replace(' で再設定）',' to reinstall)') : note;
}
const language=document.getElementById('language');
const bindings=[];
for(const [attr,prop] of [['en','textContent'],['aria','ariaLabel'],['placeholder','placeholder']]){
  for(const node of document.querySelectorAll('[data-'+attr+']')){
    const original=node[prop];
    bindings.push(()=>{node[prop]=english?node.dataset[attr]:original;});
  }
}
function applyLanguage(){
  document.documentElement.lang=language.value;
  english=language.value==='en';
  for(const update of bindings)update();
}
language.value=document.documentElement.lang;
applyLanguage();
language.addEventListener('change',()=>{
  applyLanguage();
  refresh();
});
