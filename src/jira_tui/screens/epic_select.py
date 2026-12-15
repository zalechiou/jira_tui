"""Epic 選擇對話框"""

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input
from textual.widgets import Label
from textual.widgets import OptionList
from textual.widgets.option_list import Option

from ..models import JiraIssue

def issue_key_sort_key(issue: JiraIssue) -> tuple[str, int]:
    """Issue key 的自然排序（先專案，再依編號數值），避免 DP-10 排在 DP-9 前面"""
    project, _, number = issue.key.rpartition('-')
    return (project, int(number)) if number.isdigit() else (issue.key, 0)


# 清除 Epic 的選項 id
NO_EPIC_OPTION_ID = '__no_epic__'


class EpicSelectScreen(ModalScreen[tuple[str | None, str] | None]):
    """Epic 選擇對話框

    dismiss 結果：
        None                   取消
        (None, '')             清除 Epic
        (epic_key, summary)    設定為指定 Epic
    """

    DEFAULT_CSS = """
    EpicSelectScreen {
        align: center middle;
    }

    #epic-select-dialog {
        width: 90;
        max-width: 90%;
        height: auto;
        max-height: 80%;
        background: $surface;
        border: thick $primary;
        padding: 1 2;
    }

    #epic-select-dialog Label {
        width: 100%;
        margin-bottom: 1;
    }

    #epic-select-filter {
        margin-bottom: 1;
    }

    #epic-select-list {
        height: 15;
    }

    #epic-select-hint {
        margin-top: 1;
        margin-bottom: 0;
        color: $text-muted;
    }
    """

    BINDINGS = [
        ('escape', 'cancel', '取消'),
        ('down', 'cursor_down', '下一個'),
        ('up', 'cursor_up', '上一個'),
    ]

    def __init__(
        self,
        *,
        title: str,
        epics: list[JiraIssue],
        current_epic_key: str | None = None,
    ):
        super().__init__()
        self._title = title
        self._epics = sorted(epics, key=issue_key_sort_key)
        self._current_epic_key = current_epic_key

    def compose(self) -> ComposeResult:
        with Vertical(id='epic-select-dialog'):
            yield Label(self._title)
            yield Input(placeholder='過濾 Epic (key 或 summary)...', id='epic-select-filter')
            yield OptionList(id='epic-select-list')
            yield Label('↑↓ 選擇  Enter 確認  Esc 取消', id='epic-select-hint')

    def on_mount(self) -> None:
        self._update_list('')

    def _update_list(self, filter_text: str) -> None:
        """更新 Epic 列表"""
        epic_list = self.query_one('#epic-select-list', OptionList)
        epic_list.clear_options()

        filter_lower = filter_text.strip().lower()
        filtered = [
            epic for epic in self._epics
            if not filter_lower
            or filter_lower in epic.key.lower()
            or filter_lower in epic.fields.summary.lower()
        ]

        # 沒有過濾條件時才提供「清除」選項，避免打字後誤選
        has_clear_option = not filter_lower
        if has_clear_option:
            epic_list.add_option(Option('(無 Epic / 清除)', id=NO_EPIC_OPTION_ID))

        highlighted: int | None = None
        for index, epic in enumerate(filtered):
            is_current = epic.key == self._current_epic_key
            marker = '✓' if is_current else ' '
            epic_list.add_option(Option(f'{marker} {epic.key}  {epic.fields.summary}', id=epic.key))
            if is_current:
                highlighted = index + (1 if has_clear_option else 0)

        # 預設停在目前的 Epic，否則停在第一個 Epic（而不是「清除」）
        if highlighted is None and filtered:
            highlighted = 1 if has_clear_option else 0
        if highlighted is None and epic_list.option_count:
            highlighted = 0
        epic_list.highlighted = highlighted

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == 'epic-select-filter':
            self._update_list(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        """在過濾框按 Enter 時選擇目前高亮的選項"""
        if event.input.id != 'epic-select-filter':
            return
        epic_list = self.query_one('#epic-select-list', OptionList)
        if epic_list.highlighted is None:
            return
        self._select(epic_list.get_option_at_index(epic_list.highlighted))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == 'epic-select-list':
            self._select(event.option)

    def _select(self, option: Option) -> None:
        if option.id == NO_EPIC_OPTION_ID:
            self.dismiss((None, ''))
            return
        for epic in self._epics:
            if epic.key == option.id:
                self.dismiss((epic.key, epic.fields.summary))
                return

    def action_cursor_down(self) -> None:
        self.query_one('#epic-select-list', OptionList).action_cursor_down()

    def action_cursor_up(self) -> None:
        self.query_one('#epic-select-list', OptionList).action_cursor_up()

    def action_cancel(self) -> None:
        self.dismiss(None)
