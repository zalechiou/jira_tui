"""Jira Dashboard TUI 主應用程式"""

from datetime import datetime
from pathlib import Path

from textual import on
from textual import work
from textual.app import App
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer
from textual.widgets import TabbedContent
from textual.widgets import TabPane

from .config import Config
from .config import JiraClient
from .tabs.api import ApiTab
from .tabs.epic import EpicTab
from .tabs.jql import JqlTab
from .tabs.my_issues import MyIssuesTab
from .tabs.worklog import WorklogTab
from .widgets.tree import JiraTree


class JiraDashboard(App):
    """Jira Dashboard TUI 應用程式"""

    CSS_PATH = Path(__file__).parent / 'styles' / 'app.tcss'

    # Footer 只顯示最常用的幾個鍵；其餘 show=False，完整說明在 HelpScreen（按 ?）
    BINDINGS = [
        Binding('S', 'edit_start_date', '設定 Start'),
        Binding('D', 'edit_due_date', '設定 Due'),
        Binding('T', 'edit_status', '變更 Status'),
        Binding('W', 'log_spent_time', '填 Spent Time'),
        Binding('r', 'refresh', '重新整理'),
        Binding('question_mark', 'show_help', '快捷鍵說明', key_display='?'),
        Binding('q', 'quit', '離開'),
        Binding('-', 'decrease_summary_width', '縮小 Summary', show=False),
        Binding('=', 'increase_summary_width', '放大 Summary', show=False),
        Binding('c', 'toggle_siblings', '展開/收合同層', show=False),
        Binding('C', 'collapse_all', '收合/展開全部', show=False),
        Binding('p', 'toggle_sp', '顯示/隱藏 SP', show=False),
        Binding('e', 'toggle_est', '顯示/隱藏 A/TOEst', show=False),
        Binding('w', 'toggle_spent', '顯示/隱藏 A/Spent', show=False),
        Binding('s', 'toggle_status', '顯示/隱藏 Status', show=False),
        Binding('d', 'toggle_dates', '顯示/隱藏 Dates', show=False),
        Binding('g', 'toggle_epic', '顯示/隱藏 Epic', show=False),
        Binding('G', 'edit_epic', '設定 Epic', show=False),
        Binding('P', 'edit_sp', '編輯 SP', show=False),
        Binding('E', 'edit_time_estimate', '編輯 Time Est', show=False),
        Binding('m', 'move_mark', '移動 Issue', show=False),
        Binding('l', 'add_worklog', 'Add Worklog', show=False),
    ]

    # 只在 my-issues-tab 有效的 actions
    _ISSUES_TAB_ACTIONS = {
        'decrease_summary_width',
        'increase_summary_width',
        'toggle_siblings',
        'collapse_all',
        'toggle_sp',
        'toggle_est',
        'toggle_spent',
        'toggle_status',
        'toggle_dates',
        'toggle_epic',
        'edit_start_date',
        'edit_due_date',
        'edit_sp',
        'edit_time_estimate',
        'move_mark',
        'edit_status',
        'edit_epic',
        'log_spent_time',
        'add_worklog',
    }
    _WORKLOG_TAB_ACTIONS = {
        'worklog_prev_day',
        'worklog_next_day',
        'worklog_today',
    }

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        """檢查 action 是否可用"""
        if action in self._ISSUES_TAB_ACTIONS:
            try:
                return self.query_one(TabbedContent).active == 'my-issues-tab'
            except Exception:
                return False
        if action in self._WORKLOG_TAB_ACTIONS:
            try:
                return self.query_one(TabbedContent).active == 'worklog-tab'
            except Exception:
                return False
        return True

    def compose(self) -> ComposeResult:
        with TabbedContent():
            with TabPane('API', id='home-tab'):
                yield ApiTab()
            with TabPane('Issues', id='my-issues-tab'):
                yield MyIssuesTab()
            with TabPane('Worklog', id='worklog-tab'):
                yield WorklogTab()
            with TabPane('JQL', id='jql-tab'):
                yield JqlTab()
            with TabPane('Epic', id='epic-tab'):
                yield EpicTab()
        yield Footer()

    def __init__(self):
        super().__init__()
        self.config = Config()
        self.myself: dict | None = None

    def _get_jira_client(self) -> JiraClient:
        """建立 JiraClient"""
        return JiraClient(
            host=self.config.host,
            user=self.config.user,
            token=self.config.token,
        )

    # === JiraTree Message Handlers ===

    @on(JiraTree.UpdateIssueDate)
    def handle_update_issue_date(self, event: JiraTree.UpdateIssueDate) -> None:
        """處理日期更新請求"""
        self._do_update_issue_date(event.issue_key, event.field, event.date_str)

    @work(thread=True)
    def _do_update_issue_date(self, issue_key: str, field: str, date_str: str | None) -> None:
        """背景更新 issue 日期"""
        try:
            client = self._get_jira_client()
            api_field = 'customfield_10015' if field == 'start_date' else 'duedate'
            client.update_issue(issue_key, {api_field: date_str})
            if date_str:
                msg = f'{issue_key} {field} 已更新為 {date_str}'
            else:
                msg = f'{issue_key} {field} 已清除'
            self.call_from_thread(self.notify, msg, timeout=2)
        except Exception as e:
            self.call_from_thread(self.notify, f'更新失敗: {e}', severity='error')

    @on(JiraTree.UpdateIssueSP)
    def handle_update_issue_sp(self, event: JiraTree.UpdateIssueSP) -> None:
        """處理 Story Points 更新請求"""
        self._do_update_issue_sp(event.issue_key, event.sp_value)

    @work(thread=True)
    def _do_update_issue_sp(self, issue_key: str, sp_value: float | None) -> None:
        """背景更新 issue Story Points"""
        try:
            client = self._get_jira_client()
            client.update_issue(issue_key, {'customfield_10033': sp_value})
            if sp_value is not None:
                msg = f'{issue_key} SP 已更新為 {sp_value}'
            else:
                msg = f'{issue_key} SP 已清除'
            self.call_from_thread(self.notify, msg, timeout=2)
        except Exception as e:
            self.call_from_thread(self.notify, f'更新失敗: {e}', severity='error')

    @on(JiraTree.UpdateIssueTimeEstimate)
    def handle_update_issue_time_estimate(self, event: JiraTree.UpdateIssueTimeEstimate) -> None:
        """處理 Time Estimate 更新請求"""
        self._do_update_issue_time_estimate(event.issue_key, event.seconds)

    @work(thread=True)
    def _do_update_issue_time_estimate(self, issue_key: str, seconds: int | None) -> None:
        """背景更新 issue Time Original Estimate"""
        try:
            client = self._get_jira_client()
            time_str = self._seconds_to_jira_format(seconds) if seconds else None
            client.update_issue_timetracking(issue_key, time_str)
            if seconds is not None:
                msg = f'{issue_key} Time Estimate 已更新'
            else:
                msg = f'{issue_key} Time Estimate 已清除'
            self.call_from_thread(self.notify, msg, timeout=2)
        except Exception as e:
            self.call_from_thread(self.notify, f'更新失敗: {e}', severity='error')

    def _seconds_to_jira_format(self, seconds: int) -> str:
        """將秒數轉換成 Jira API 接受的格式 (如 '1d 2h 30m')"""
        if seconds <= 0:
            return ''
        total_minutes = seconds // 60
        hours = total_minutes // 60
        minutes = total_minutes % 60
        days = hours // 8
        remaining_hours = hours % 8
        parts = []
        if days > 0:
            parts.append(f'{days}d')
        if remaining_hours > 0:
            parts.append(f'{remaining_hours}h')
        if minutes > 0:
            parts.append(f'{minutes}m')
        return ' '.join(parts) if parts else ''

    @on(JiraTree.UpdateIssueRank)
    def handle_update_issue_rank(self, event: JiraTree.UpdateIssueRank) -> None:
        """處理 Rank 更新請求"""
        self._do_update_issue_rank(event.issue_key, event.rank_before, event.rank_after)

    @work(thread=True)
    def _do_update_issue_rank(
        self,
        issue_key: str,
        rank_before: str | None,
        rank_after: str | None,
    ) -> None:
        """背景更新 issue rank"""
        try:
            client = self._get_jira_client()
            client.rank_issue(issue_key, rank_before=rank_before, rank_after=rank_after)
            self.call_from_thread(self.notify, f'{issue_key} 已移動', timeout=2)
        except Exception as e:
            self.call_from_thread(self.notify, f'移動失敗: {e}', severity='error')

    @on(JiraTree.RequestTransitions)
    def handle_request_transitions(self, event: JiraTree.RequestTransitions) -> None:
        """處理取得 transitions 請求"""
        self._do_get_transitions(event.issue_key, event.current_status)

    @work(thread=True)
    def _do_get_transitions(self, issue_key: str, current_status: str) -> None:
        """背景取得 issue transitions"""
        try:
            client = self._get_jira_client()
            transitions = client.get_transitions(issue_key)
            # 回到主線程顯示 modal
            self.call_from_thread(
                self._show_status_modal,
                issue_key,
                current_status,
                transitions,
            )
        except Exception as e:
            self.call_from_thread(self.notify, f'取得狀態失敗: {e}', severity='error')

    def _show_status_modal(self, issue_key: str, current_status: str, transitions: list) -> None:
        """顯示 status 編輯 modal"""
        for tree in self.query(JiraTree):
            tree.show_status_modal(
                issue_key=issue_key,
                current_status=current_status,
                transitions=transitions,
            )
            break  # 只需要一個 tree 處理

    @on(JiraTree.UpdateIssueStatus)
    def handle_update_issue_status(self, event: JiraTree.UpdateIssueStatus) -> None:
        """處理 Status 更新請求"""
        self._do_update_issue_status(event.issue_key, event.transition_id, event.new_status_name)

    @work(thread=True)
    def _do_update_issue_status(
        self,
        issue_key: str,
        transition_id: str,
        new_status_name: str,
    ) -> None:
        """背景更新 issue status"""
        try:
            client = self._get_jira_client()
            client.transition_issue(issue_key, transition_id)
            self.call_from_thread(
                self.notify,
                f'{issue_key} 狀態已變更為 {new_status_name}',
                timeout=2,
            )
        except Exception as e:
            self.call_from_thread(self.notify, f'變更狀態失敗: {e}', severity='error')

    @on(JiraTree.RequestEpics)
    def handle_request_epics(self, event: JiraTree.RequestEpics) -> None:
        """處理取得 Epic 列表請求"""
        self._do_get_epics(event.issue_key, event.project_key)

    @work(thread=True)
    def _do_get_epics(self, issue_key: str, project_key: str) -> None:
        """背景取得專案中未完成的 Epic"""
        try:
            client = self._get_jira_client()
            epics = client.search_open_epics([project_key] if project_key else [])
            self.call_from_thread(self._show_epic_modal, issue_key, epics)
        except Exception as e:
            self.call_from_thread(self.notify, f'取得 Epic 列表失敗: {e}', severity='error')

    def _show_epic_modal(self, issue_key: str, epics: list) -> None:
        """顯示 Epic 選擇 modal"""
        for tree in self.query(JiraTree):
            tree.show_epic_modal(issue_key=issue_key, epics=epics)
            break  # 只需要一個 tree 處理

    @on(JiraTree.UpdateIssueEpic)
    def handle_update_issue_epic(self, event: JiraTree.UpdateIssueEpic) -> None:
        """處理 Epic 更新請求"""
        self._do_update_issue_epic(event.issue_key, event.epic_key)

    @work(thread=True)
    def _do_update_issue_epic(self, issue_key: str, epic_key: str | None) -> None:
        """背景更新 issue 的 Epic（parent）"""
        try:
            client = self._get_jira_client()
            client.update_issue(issue_key, {'parent': {'key': epic_key} if epic_key else None})
            if epic_key:
                msg = f'{issue_key} 的 Epic 已設為 {epic_key}'
            else:
                msg = f'{issue_key} 的 Epic 已清除'
            self.call_from_thread(self.notify, msg, timeout=2)
        except Exception as e:
            self.call_from_thread(self.notify, f'設定 Epic 失敗: {e}', severity='error')

    @on(JiraTree.LogIssueSpentTime)
    def handle_log_issue_spent_time(self, event: JiraTree.LogIssueSpentTime) -> None:
        """處理填寫 Spent Time 請求"""
        self._do_log_issue_spent_time(
            event.issue_key,
            event.started,
            event.time_spent_seconds,
            event.comment_text,
        )

    @work(thread=True)
    def _do_log_issue_spent_time(
        self,
        issue_key: str,
        started: datetime,
        time_spent_seconds: int,
        comment_text: str,
    ) -> None:
        """背景新增 worklog"""
        try:
            client = self._get_jira_client()
            client.add_issue_worklog(
                issue_key,
                started=started,
                time_spent_seconds=time_spent_seconds,
                comment_text=comment_text,
            )
            self.call_from_thread(self._after_spent_time_logged, issue_key, time_spent_seconds)
        except Exception as e:
            self.call_from_thread(self.notify, f'{issue_key} 填寫 Spent Time 失敗: {e}', severity='error')

    def _after_spent_time_logged(self, issue_key: str, time_spent_seconds: int) -> None:
        """Spent Time 填寫成功：就地更新樹上的數字，不重新載入以保留游標位置"""
        from .worklog import format_duration_label

        for tree in self.query(JiraTree):
            tree.apply_spent_time(issue_key, time_spent_seconds)
        self.notify(f'{issue_key} 已記錄 {format_duration_label(time_spent_seconds)}', timeout=2)
        try:
            self.query_one(WorklogTab).refresh_day()
        except Exception:
            pass

    @on(JiraTree.AddIssueWorklog)
    def handle_add_issue_worklog(self, event: JiraTree.AddIssueWorklog) -> None:
        self._do_add_issue_worklog(
            event.issue_key,
            event.started,
            event.time_spent_seconds,
            event.comment_text,
        )

    @work(thread=True)
    def _do_add_issue_worklog(
        self,
        issue_key: str,
        started: datetime,
        time_spent_seconds: int,
        comment_text: str,
    ) -> None:
        try:
            client = self._get_jira_client()
            client.add_issue_worklog(
                issue_key,
                started=started,
                time_spent_seconds=time_spent_seconds,
                comment_text=comment_text,
            )
            self.call_from_thread(self._after_issue_worklog_added, issue_key)
        except Exception as e:
            self.call_from_thread(self.notify, f'新增 worklog 失敗: {e}', severity='error')

    def _after_issue_worklog_added(self, issue_key: str) -> None:
        self.notify(f'{issue_key} worklog 已新增', timeout=2)
        try:
            self.query_one(MyIssuesTab).run_search()
        except Exception:
            pass
        try:
            self.query_one(WorklogTab).refresh_day()
        except Exception:
            pass


    def action_open_link(self, url: str) -> None:
        """開啟網址"""
        import webbrowser
        webbrowser.open(url)

    def action_show_help(self) -> None:
        """顯示快捷鍵說明"""
        from .screens.help import HelpScreen

        if isinstance(self.screen, HelpScreen):
            return
        self.push_screen(HelpScreen(active_tab=self.query_one(TabbedContent).active))

    def action_switch_to_issues(self) -> None:
        """切換到 Issues Tab"""
        self.set_focus(None)  # 先移除 focus，避免 focus 導致 tab 切回去
        self.query_one(TabbedContent).active = 'my-issues-tab'

    def action_refresh(self) -> None:
        """重新整理資料"""
        active_tab = self.query_one(TabbedContent).active
        if active_tab == 'my-issues-tab':
            self.query_one(MyIssuesTab).start_loading()
        elif active_tab == 'jql-tab':
            self.query_one(JqlTab).run_search()
        elif active_tab == 'worklog-tab':
            self.query_one(WorklogTab).refresh_day()
        elif active_tab == 'epic-tab':
            self.query_one(EpicTab).run_search()

    def action_decrease_summary_width(self) -> None:
        """縮小 Summary 寬度"""
        if self.query_one(TabbedContent).active == 'my-issues-tab':
            self.query_one(MyIssuesTab).decrease_summary_width()

    def action_increase_summary_width(self) -> None:
        """放大 Summary 寬度"""
        if self.query_one(TabbedContent).active == 'my-issues-tab':
            self.query_one(MyIssuesTab).increase_summary_width()

    def action_toggle_siblings(self) -> None:
        """展開/收合目前同層的所有節點"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_toggle_siblings()

    def action_collapse_all(self) -> None:
        """收合/展開所有節點"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_collapse_all()

    def _toggle_issues_column(self, name: str) -> None:
        """切換 Issues 分頁某個欄位的顯示（name 為 TreeLayout 的 show_* 屬性）"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        my_issues_tab = self.query_one(MyIssuesTab)
        layout = my_issues_tab._layout
        setattr(layout, name, not getattr(layout, name))
        my_issues_tab.refresh_layout()

    def action_toggle_sp(self) -> None:
        """顯示/隱藏 Story Points 欄位"""
        self._toggle_issues_column('show_sp')

    def action_toggle_est(self) -> None:
        """顯示/隱藏 Original Estimate 欄位"""
        self._toggle_issues_column('show_est')

    def action_toggle_spent(self) -> None:
        """顯示/隱藏 Time Spent 欄位"""
        self._toggle_issues_column('show_spent')

    def action_toggle_status(self) -> None:
        """顯示/隱藏 Status 欄位"""
        self._toggle_issues_column('show_status')

    def action_toggle_dates(self) -> None:
        """顯示/隱藏 Dates 欄位"""
        self._toggle_issues_column('show_dates')

    def action_toggle_epic(self) -> None:
        """顯示/隱藏 Epic / Epic Due 欄位"""
        self._toggle_issues_column('show_epic')

    def action_edit_start_date(self) -> None:
        """編輯 Start Date"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_start_date()

    def action_edit_due_date(self) -> None:
        """編輯 Due Date"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_due_date()

    def action_edit_sp(self) -> None:
        """編輯 Story Points"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_sp()

    def action_edit_time_estimate(self) -> None:
        """編輯 Time Original Estimate"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_time_estimate()

    def action_move_mark(self) -> None:
        """標記 Issue 準備移動"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_move_mark()

    def action_edit_status(self) -> None:
        """編輯 Status"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_status()

    def action_edit_epic(self) -> None:
        """查看 / 設定 Epic"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_edit_epic()

    def action_log_spent_time(self) -> None:
        """填寫 Spent Time"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return

        for tree in self.query(JiraTree):
            tree.action_log_spent_time()

    def action_add_worklog(self) -> None:
        """在 Issues 樹上對目前選取的 subtask 新增 worklog。"""
        if self.query_one(TabbedContent).active != 'my-issues-tab':
            return
        for tree in self.query(JiraTree):
            tree.action_add_worklog()

    def action_worklog_prev_day(self) -> None:
        """前一天"""
        self.query_one(WorklogTab).go_to_previous_day()

    def action_worklog_next_day(self) -> None:
        """下一天"""
        self.query_one(WorklogTab).go_to_next_day()

    def action_worklog_today(self) -> None:
        """今天"""
        self.query_one(WorklogTab).go_to_today()
