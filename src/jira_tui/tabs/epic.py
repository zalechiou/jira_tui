"""Epic 快速設定分頁"""

import httpx
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.widgets import Button
from textual.widgets import DataTable
from textual.widgets import Input
from textual.widgets import LoadingIndicator
from textual.widgets import Static
from textual.widgets import TabbedContent

from ..config import JiraClient
from ..models import JiraIssue
from ..models import JiraIssueType
from ..models import JiraParent
from ..models import JiraParentFields
from ..screens.epic_select import EpicSelectScreen
from ..widgets.inputs import BlurInput
from ..widgets.table import JqlDataTable
from ._mixin import JiraClientMixin

DEFAULT_JQL = 'assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC'

# 一次最多載入的卡片數，避免自訂 JQL 撈回整個站台
MAX_ISSUES = 1000


def _http_error_message(error: httpx.HTTPStatusError) -> str:
    """從 Jira 錯誤回應取出可讀的訊息"""
    try:
        data = error.response.json()
        messages = list(data.get('errorMessages') or [])
        messages.extend(str(v) for v in (data.get('errors') or {}).values())
        if messages:
            return '; '.join(messages)
    except ValueError:
        pass
    return f'HTTP {error.response.status_code}'


def _issue_key_sort_key(issue: JiraIssue) -> tuple[str, int]:
    """Issue key 的自然排序（先專案，再依編號數值），避免 DP-10 排在 DP-9 前面"""
    project, _, number = issue.key.rpartition('-')
    return (project, int(number)) if number.isdigit() else (issue.key, 0)


class EpicTab(JiraClientMixin, Vertical):
    """Epic 快速設定分頁：列出卡片，快速設定/清除它們的 Epic"""

    BINDINGS = [
        Binding('e', 'edit_epic', '設定 Epic'),
        Binding('space', 'toggle_mark', '標記'),
        Binding('a', 'toggle_mark_all', '全選/取消'),
        Binding('n', 'toggle_no_epic', '只顯示無 Epic'),
        Binding('/', 'focus_jql', '編輯 JQL'),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._jql = DEFAULT_JQL
        self._issues: list[JiraIssue] = []
        self._truncated = False
        self._marked: set[str] = set()
        self._only_no_epic = False
        self._loaded = False
        self._loading = False
        self._epics_cache: dict[str, list[JiraIssue]] = {}  # project_key -> epics

    def compose(self) -> ComposeResult:
        with Horizontal(id='epic-jql-bar'):
            yield BlurInput(value=self._jql, placeholder='JQL', id='epic-jql-input')
            yield Button('搜尋', id='epic-search-btn', variant='primary')
        yield LoadingIndicator(id='epic-loading', classes='hidden')
        yield JqlDataTable(id='epic-table', cursor_type='row')
        yield Static('', id='epic-status')

    def on_mount(self) -> None:
        """初始化表格欄位"""
        table = self.query_one('#epic-table', DataTable)
        table.add_column('', key='mark')
        table.add_column('Key', key='key')
        table.add_column('Type', key='type')
        table.add_column('Status', key='status')
        table.add_column('Epic', key='epic')
        table.add_column('Summary', key='summary')

    def on_show(self) -> None:
        """第一次切到此分頁時才載入"""
        if not self._loaded and not self._loading:
            self.run_search()

    # === 載入卡片 ===

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'epic-search-btn':
            self.run_search()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == 'epic-jql-input':
            self.run_search()

    def run_search(self) -> None:
        """依 JQL 重新載入卡片"""
        if self._loading:
            return
        client = self._get_jira_client(silent=True)
        if not client:
            return

        jql_input = self.query_one('#epic-jql-input', Input)
        jql = jql_input.value.strip()
        if not jql:
            jql = DEFAULT_JQL
            jql_input.value = jql
        self._jql = jql

        self._loading = True
        self._marked.clear()
        self.query_one('#epic-loading', LoadingIndicator).remove_class('hidden')
        self.query_one('#epic-table', DataTable).add_class('hidden')
        self.query_one('#epic-status', Static).update('Loading...')
        self._do_search(client, jql)

    @work(thread=True)
    def _do_search(self, client: JiraClient, jql: str) -> None:
        """背景載入所有符合 JQL 的卡片"""
        issues: list[JiraIssue] = []
        truncated = False
        try:
            next_token: str | None = None
            while True:
                result = client.search_jql(jql, next_page_token=next_token)
                issues.extend(result.issues)
                if result.is_last or not result.next_page_token:
                    break
                if len(issues) >= MAX_ISSUES:
                    truncated = True
                    break
                next_token = result.next_page_token
        except httpx.HTTPStatusError as e:
            self.app.call_from_thread(
                self.app.notify,
                f'搜尋失敗: {_http_error_message(e)}',
                severity='error',
            )
        except httpx.RequestError as e:
            self.app.call_from_thread(self.app.notify, f'搜尋錯誤: {e}', severity='error')
        self.app.call_from_thread(self._on_search_complete, issues, truncated)

    def _on_search_complete(self, issues: list[JiraIssue], truncated: bool) -> None:
        """搜尋完成"""
        self._loading = False
        self._loaded = True
        self._truncated = truncated
        # 只有標準層級的卡（Story/Task/Bug...）可以掛 Epic；Epic 本身與 Sub-task 不行
        self._issues = sorted(
            (
                i for i in issues
                if i.fields.issuetype is None or i.fields.issuetype.hierarchy_level == 0
            ),
            key=_issue_key_sort_key,
        )
        self._render_table()

        table = self.query_one('#epic-table', DataTable)
        self.query_one('#epic-loading', LoadingIndicator).add_class('hidden')
        table.remove_class('hidden')
        if self.app.query_one(TabbedContent).active == 'epic-tab':
            table.focus()

    # === 表格 ===

    def _visible_issues(self) -> list[JiraIssue]:
        if self._only_no_epic:
            # 已標記的卡即使有 Epic 也保留，避免標記了卻看不到
            return [i for i in self._issues if i.fields.parent is None or i.key in self._marked]
        return self._issues

    def _mark_cell(self, issue_key: str) -> Text:
        return Text('●', style='bold yellow') if issue_key in self._marked else Text(' ')

    def _epic_cell(self, issue: JiraIssue) -> Text:
        parent = issue.fields.parent
        if parent is None:
            return Text('—', style='dim')
        summary = parent.fields.summary if parent.fields else ''
        return Text(f'{parent.key} {summary}'.strip())

    def _render_table(self) -> None:
        """重繪整張表格（保留游標位置）"""
        table = self.query_one('#epic-table', DataTable)
        cursor_row = table.cursor_row
        table.clear()
        for issue in self._visible_issues():
            fields = issue.fields
            table.add_row(
                self._mark_cell(issue.key),
                issue.key,
                fields.issuetype.name if fields.issuetype else '',
                fields.status.name if fields.status else '',
                self._epic_cell(issue),
                fields.summary,
                key=issue.key,
            )
        if table.row_count:
            table.move_cursor(row=min(cursor_row, table.row_count - 1))
        self._update_status()

    def _update_status(self) -> None:
        visible = len(self._visible_issues())
        parts = [f'{visible} 張卡']
        if self._only_no_epic:
            parts.append(f'只顯示無 Epic (共 {len(self._issues)})')
        if self._marked:
            parts.append(f'已標記 {len(self._marked)}')
        if self._truncated:
            parts.append(f'結果過多，只載入前 {MAX_ISSUES} 筆')
        self.query_one('#epic-status', Static).update(' · '.join(parts))

    def _cursor_issue(self) -> JiraIssue | None:
        table = self.query_one('#epic-table', DataTable)
        visible = self._visible_issues()
        if not visible or not (0 <= table.cursor_row < len(visible)):
            return None
        return visible[table.cursor_row]

    # === Actions ===

    def action_focus_jql(self) -> None:
        self.query_one('#epic-jql-input', Input).focus()

    def action_toggle_mark(self) -> None:
        """標記/取消標記游標所在的卡，並移到下一列"""
        issue = self._cursor_issue()
        if issue is None:
            return
        self._marked.symmetric_difference_update({issue.key})
        table = self.query_one('#epic-table', DataTable)
        table.update_cell(issue.key, 'mark', self._mark_cell(issue.key))
        table.action_cursor_down()
        self._update_status()

    def action_toggle_mark_all(self) -> None:
        """全選目前顯示的卡；若已全選則全部取消"""
        visible_keys = {i.key for i in self._visible_issues()}
        if visible_keys and visible_keys <= self._marked:
            self._marked.clear()
        else:
            self._marked |= visible_keys
        self._render_table()

    def action_toggle_no_epic(self) -> None:
        self._only_no_epic = not self._only_no_epic
        self._render_table()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        """在列上按 Enter 等同設定 Epic"""
        self.action_edit_epic()

    def action_edit_epic(self) -> None:
        """設定已標記（或游標所在）卡片的 Epic"""
        if self._loading:
            return
        if self._marked:
            targets = [i for i in self._issues if i.key in self._marked]
        else:
            issue = self._cursor_issue()
            targets = [issue] if issue else []
        if not targets:
            return

        client = self._get_jira_client()
        if not client:
            return

        project_keys = sorted({i.fields.project.key for i in targets if i.fields.project})
        missing = [p for p in project_keys if p not in self._epics_cache]
        if missing:
            self.app.notify('載入 Epic 列表中...', timeout=2)
            self._do_load_epics(client, missing, [i.key for i in targets])
        else:
            self._show_epic_select([i.key for i in targets])

    @work(thread=True)
    def _do_load_epics(self, client: JiraClient, project_keys: list[str], target_keys: list[str]) -> None:
        """背景載入指定專案中未完成的 Epic"""
        epics_by_project: dict[str, list[JiraIssue]] = {p: [] for p in project_keys}
        projects = ', '.join(f'"{p}"' for p in project_keys)
        jql = f'project in ({projects}) AND hierarchyLevel = 1 AND statusCategory != Done ORDER BY updated DESC'
        try:
            next_token: str | None = None
            while True:
                result = client.search_jql(jql, next_page_token=next_token)
                for epic in result.issues:
                    project_key = epic.fields.project.key if epic.fields.project else ''
                    epics_by_project.setdefault(project_key, []).append(epic)
                if result.is_last or not result.next_page_token:
                    break
                next_token = result.next_page_token
        except httpx.HTTPStatusError as e:
            self.app.call_from_thread(
                self.app.notify,
                f'載入 Epic 失敗: {_http_error_message(e)}',
                severity='error',
            )
            return
        except httpx.RequestError as e:
            self.app.call_from_thread(self.app.notify, f'載入 Epic 錯誤: {e}', severity='error')
            return
        self.app.call_from_thread(self._on_epics_loaded, epics_by_project, target_keys)

    def _on_epics_loaded(self, epics_by_project: dict[str, list[JiraIssue]], target_keys: list[str]) -> None:
        self._epics_cache.update(epics_by_project)
        self._show_epic_select(target_keys)

    def _show_epic_select(self, target_keys: list[str]) -> None:
        """顯示 Epic 選擇對話框"""
        targets = [i for i in self._issues if i.key in set(target_keys)]
        if not targets:
            return

        project_keys = sorted({i.fields.project.key for i in targets if i.fields.project})
        epics = sorted(
            (epic for p in project_keys for epic in self._epics_cache.get(p, [])),
            key=_issue_key_sort_key,
        )

        current_keys = {i.fields.parent.key if i.fields.parent else None for i in targets}
        current_epic_key = next(iter(current_keys)) if len(current_keys) == 1 else None

        if len(targets) == 1:
            title = f'設定 {targets[0].key} 的 Epic\n{targets[0].fields.summary}'
        else:
            title = f'設定 {len(targets)} 張卡的 Epic\n{", ".join(i.key for i in targets)}'

        def on_selected(result: tuple[str | None, str] | None) -> None:
            if result is None:
                return
            epic_key, epic_summary = result
            client = self._get_jira_client()
            if not client:
                return
            # 已經是該 Epic 的卡不必再送 API
            keys = [
                i.key for i in targets
                if (i.fields.parent.key if i.fields.parent else None) != epic_key
            ]
            if not keys:
                self.app.notify('Epic 沒有變更', timeout=2)
                return
            self._do_set_epic(client, keys, epic_key, epic_summary)

        self.app.push_screen(
            EpicSelectScreen(title=title, epics=epics, current_epic_key=current_epic_key),
            on_selected,
        )

    @work(thread=True)
    def _do_set_epic(
        self,
        client: JiraClient,
        issue_keys: list[str],
        epic_key: str | None,
        epic_summary: str,
    ) -> None:
        """背景更新卡片的 Epic（parent）"""
        parent_value = {'key': epic_key} if epic_key else None
        succeeded: list[str] = []
        failures: list[str] = []
        for issue_key in issue_keys:
            try:
                client.update_issue(issue_key, {'parent': parent_value})
                succeeded.append(issue_key)
            except httpx.HTTPStatusError as e:
                failures.append(f'{issue_key}: {_http_error_message(e)}')
            except httpx.RequestError as e:
                failures.append(f'{issue_key}: {e}')
        self.app.call_from_thread(self._on_epic_updated, succeeded, epic_key, epic_summary, failures)

    def _on_epic_updated(
        self,
        succeeded: list[str],
        epic_key: str | None,
        epic_summary: str,
        failures: list[str],
    ) -> None:
        """Epic 更新完成，同步本地資料與表格"""
        succeeded_set = set(succeeded)
        for issue in self._issues:
            if issue.key not in succeeded_set:
                continue
            if epic_key:
                issue.fields.parent = JiraParent(
                    key=epic_key,
                    fields=JiraParentFields(
                        summary=epic_summary,
                        issuetype=JiraIssueType(name='Epic', hierarchy_level=1),
                    ),
                )
            else:
                issue.fields.parent = None
        # 成功的卡取消標記；失敗的保留標記方便重試
        self._marked -= succeeded_set
        self._render_table()

        if succeeded:
            target = succeeded[0] if len(succeeded) == 1 else f'{len(succeeded)} 張卡'
            if epic_key:
                self.app.notify(f'{target} 的 Epic 已設為 {epic_key}', timeout=2)
            else:
                self.app.notify(f'{target} 的 Epic 已清除', timeout=2)
        if failures:
            self.app.notify('更新失敗:\n' + '\n'.join(failures), severity='error', timeout=10)
