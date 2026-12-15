"""Epic 快速設定分頁"""

from datetime import date
from datetime import datetime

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
from ..screens.date_edit import DateEditModal
from ..screens.epic_select import EpicSelectScreen
from ..screens.epic_select import issue_key_sort_key
from ..widgets.inputs import BlurInput
from ..widgets.table import JqlDataTable
from ._mixin import JiraClientMixin

DEFAULT_JQL = 'assignee = currentUser() AND statusCategory != Done ORDER BY updated DESC'

# Epic 可編輯的日期欄位：field -> (顯示名稱, Jira API 欄位, model 屬性)
EPIC_DATE_FIELDS: dict[str, tuple[str, str, str]] = {
    'start': ('Start Date', 'customfield_10015', 'start_date'),
    'due': ('Due Date', 'duedate', 'duedate'),
}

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


class EpicTab(JiraClientMixin, Vertical):
    """Epic 快速設定分頁：列出卡片，快速設定/清除它們的 Epic"""

    BINDINGS = [
        Binding('e', 'edit_epic', '設定 Epic'),
        Binding('S', 'edit_epic_date("start")', '編輯 Epic Start'),
        Binding('D', 'edit_epic_date("due")', '編輯 Epic Due'),
        Binding('space', 'toggle_mark', '標記'),
        Binding('a', 'toggle_mark_all', '全選/取消', show=False),
        Binding('n', 'toggle_no_epic', '只顯示無 Epic', show=False),
        Binding('/', 'focus_jql', '編輯 JQL', show=False),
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
        # epic_key -> {'start': ..., 'due': ...}（不在裡面表示還不知道）
        self._epic_dates: dict[str, dict[str, date | None]] = {}
        self._epic_status: dict[str, str] = {}  # epic_key -> status 名稱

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
        table.add_column('Epic Status', key='epic_status')
        table.add_column('Epic Start', key='epic_start')
        table.add_column('Epic Due', key='epic_due')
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
        # 搜尋結果的 parent 不帶 start / due date，另外查一次
        epic_keys = sorted({i.fields.parent.key for i in issues if i.fields.parent})
        epics = self._fetch_issues_by_key(client, epic_keys)
        self.app.call_from_thread(self._on_search_complete, issues, truncated, epics)

    def _fetch_issues_by_key(self, client: JiraClient, keys: list[str]) -> list[JiraIssue]:
        """依 key 批次查 issue；失敗時回傳已查到的部分（日期會顯示為未知）"""
        found: list[JiraIssue] = []
        try:
            for start in range(0, len(keys), 100):
                chunk = ', '.join(keys[start:start + 100])
                found.extend(client.search_jql(f'key in ({chunk})').issues)
        except (httpx.HTTPStatusError, httpx.RequestError):
            pass
        return found

    def _remember_epic_dates(self, epics: list[JiraIssue]) -> None:
        for epic in epics:
            dates: dict[str, date | None] = {}
            for field, (_, _, attr) in EPIC_DATE_FIELDS.items():
                value = getattr(epic.fields, attr)
                dates[field] = value.date() if value else None
            self._epic_dates[epic.key] = dates
            if epic.fields.status:
                self._epic_status[epic.key] = epic.fields.status.name

    def _on_search_complete(self, issues: list[JiraIssue], truncated: bool, epics: list[JiraIssue]) -> None:
        """搜尋完成"""
        self._loading = False
        self._loaded = True
        self._truncated = truncated
        self._remember_epic_dates(epics)
        # 只有標準層級的卡（Story/Task/Bug...）可以掛 Epic；Epic 本身與 Sub-task 不行
        self._issues = sorted(
            (
                i for i in issues
                if i.fields.issuetype is None or i.fields.issuetype.hierarchy_level == 0
            ),
            key=issue_key_sort_key,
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

    def _epic_status_cell(self, issue: JiraIssue) -> Text:
        parent = issue.fields.parent
        if parent is None:
            return Text('')
        status = self._epic_status.get(parent.key)
        if status is None and parent.fields and parent.fields.status:
            # 還沒查到 Epic 的完整資料時，退回搜尋結果裡 parent 自帶的 status
            status = parent.fields.status.name
        return Text(status) if status else Text('?', style='dim')

    def _epic_date_cell(self, issue: JiraIssue, field: str) -> Text:
        parent = issue.fields.parent
        if parent is None:
            return Text('')
        if parent.key not in self._epic_dates:
            return Text('?', style='dim')
        value = self._epic_dates[parent.key][field]
        if value is None:
            return Text('未設定', style='bold red')
        overdue = field == 'due' and value < date.today()
        return Text(value.isoformat(), style='red' if overdue else '')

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
                self._epic_status_cell(issue),
                self._epic_date_cell(issue, 'start'),
                self._epic_date_cell(issue, 'due'),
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
        try:
            for epic in client.search_open_epics(project_keys):
                project_key = epic.fields.project.key if epic.fields.project else ''
                epics_by_project.setdefault(project_key, []).append(epic)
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
        for epics in epics_by_project.values():
            self._remember_epic_dates(epics)
        self._show_epic_select(target_keys)

    def _show_epic_select(self, target_keys: list[str]) -> None:
        """顯示 Epic 選擇對話框"""
        targets = [i for i in self._issues if i.key in set(target_keys)]
        if not targets:
            return

        project_keys = sorted({i.fields.project.key for i in targets if i.fields.project})
        epics = [epic for p in project_keys for epic in self._epics_cache.get(p, [])]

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

    # === Epic Start / Due Date ===

    def action_edit_epic_date(self, field: str) -> None:
        """編輯游標所在卡片的 Epic 的 Start / Due Date"""
        if self._loading:
            return
        issue = self._cursor_issue()
        if issue is None:
            return
        parent = issue.fields.parent
        if parent is None:
            self.app.notify(f'{issue.key} 還沒有 Epic，請先按 e 設定', severity='warning', timeout=3)
            return

        epic_key = parent.key
        label, _, _ = EPIC_DATE_FIELDS[field]
        known = epic_key in self._epic_dates
        current = self._epic_dates[epic_key][field] if known else None

        def on_edited(result: str | None) -> None:
            if result is None:
                return  # 取消
            new_value = datetime.strptime(result, '%Y-%m-%d').date() if result else None  # noqa: DTZ007
            if known and new_value == current:
                self.app.notify(f'{label} 沒有變更', timeout=2)
                return
            # Start 不能晚於 Due
            dates = {**self._epic_dates.get(epic_key, {}), field: new_value}
            start, due = dates.get('start'), dates.get('due')
            if start and due and start > due:
                self.app.notify(
                    f'Start Date ({start.isoformat()}) 不能晚於 Due Date ({due.isoformat()})',
                    severity='error',
                )
                return
            client = self._get_jira_client()
            if not client:
                return
            self._do_set_epic_date(client, epic_key, field, new_value)

        self.app.push_screen(
            DateEditModal(
                issue_key=f'Epic {epic_key}',
                field_name=f'{field}_date',
                field_label=label,
                current_value=datetime(current.year, current.month, current.day) if current else None,
            ),
            on_edited,
        )

    @work(thread=True)
    def _do_set_epic_date(self, client: JiraClient, epic_key: str, field: str, value: date | None) -> None:
        """背景更新 Epic 的 Start / Due Date"""
        _, api_field, _ = EPIC_DATE_FIELDS[field]
        try:
            client.update_issue(epic_key, {api_field: value.isoformat() if value else None})
        except httpx.HTTPStatusError as e:
            self.app.call_from_thread(
                self.app.notify,
                f'{epic_key} 更新失敗: {_http_error_message(e)}',
                severity='error',
            )
            return
        except httpx.RequestError as e:
            self.app.call_from_thread(self.app.notify, f'{epic_key} 更新錯誤: {e}', severity='error')
            return
        self.app.call_from_thread(self._on_epic_date_updated, epic_key, field, value)

    def _on_epic_date_updated(self, epic_key: str, field: str, value: date | None) -> None:
        """Epic 日期更新完成，同一個 Epic 底下的所有列一起更新"""
        label, _, attr = EPIC_DATE_FIELDS[field]
        self._epic_dates.setdefault(epic_key, dict.fromkeys(EPIC_DATE_FIELDS))[field] = value
        # 讓 Epic 選單的快取也拿到新日期，之後重新記錄時才不會被舊值蓋回去
        for epics in self._epics_cache.values():
            for epic in epics:
                if epic.key == epic_key:
                    setattr(epic.fields, attr, datetime(value.year, value.month, value.day) if value else None)
        self._render_table()
        if value:
            self.app.notify(f'{epic_key} {label} 已更新為 {value.isoformat()}', timeout=2)
        else:
            self.app.notify(f'{epic_key} {label} 已清除', timeout=2)
