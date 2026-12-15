"""Spent Time（worklog）填寫對話框"""

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button
from textual.widgets import Input
from textual.widgets import Label

from ..worklog import format_duration_label
from ..worklog import parse_duration
from ..worklog import spent_time_started


@dataclass(slots=True)
class SpentTimeResult:
    """Spent Time 填寫結果"""

    started: datetime
    time_spent_seconds: int
    comment_text: str


class SpentTimeModal(ModalScreen[SpentTimeResult | None]):
    """替 issue 填寫 Spent Time 的對話框（會新增一筆 worklog）"""

    DEFAULT_CSS = """
    SpentTimeModal {
        align: center middle;
    }

    #spent-time-dialog {
        width: 60;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
    }

    #spent-time-dialog Label {
        margin-bottom: 1;
    }

    #spent-time-dialog .field-label {
        margin-bottom: 0;
    }

    #spent-time-dialog .hint {
        color: $text-muted;
    }

    #spent-time-dialog Input {
        margin-bottom: 1;
    }

    #spent-time-buttons {
        width: 100%;
        height: auto;
        align: center middle;
    }

    #spent-time-buttons Button {
        margin: 0 1;
    }
    """

    BINDINGS = [
        ('escape', 'cancel', '取消'),
    ]

    def __init__(
        self,
        *,
        issue_key: str,
        issue_summary: str,
        current_seconds: int | None,
        timezone: ZoneInfo,
        now: datetime | None = None,
    ):
        """
        Args:
            issue_key: 要填寫的 issue key
            issue_summary: issue summary（顯示用）
            current_seconds: 這張卡目前已記錄的時間（不含子任務）
            timezone: 使用者的時區，用來決定「今天」與 worklog 的開始時間
            now: 目前時間（測試用）；未指定時取當下
        """
        super().__init__()
        self._issue_key = issue_key
        self._issue_summary = issue_summary
        self._current_seconds = current_seconds
        self._timezone = timezone
        self._now = now

    def _current_time(self) -> datetime:
        return self._now or datetime.now(self._timezone)

    def compose(self) -> ComposeResult:
        logged = format_duration_label(self._current_seconds) if self._current_seconds else '無'
        with Vertical(id='spent-time-dialog'):
            yield Label(f'填寫 {self._issue_key} 的 Spent Time\n{self._issue_summary}')
            yield Label(f'這張卡目前已記錄: {logged}', classes='hint')
            yield Label('花費時間', classes='field-label')
            yield Input(placeholder='例如: 30m, 2h, 1h30m, 1.5h, 1d', id='spent-time-input')
            yield Label('日期', classes='field-label')
            yield Input(
                value=self._current_time().strftime('%Y-%m-%d'),
                placeholder='YYYY-MM-DD',
                id='spent-date-input',
            )
            yield Label('說明（選填）', classes='field-label')
            yield Input(placeholder='做了什麼', id='spent-comment-input')
            yield Label('格式: Xd Xh Xm (1d=8h)，純數字視為小時；Enter 送出', classes='hint')
            with Horizontal(id='spent-time-buttons'):
                yield Button('確認', id='confirm-btn', variant='primary')
                yield Button('取消', id='cancel-btn', variant='default')

    def on_mount(self) -> None:
        self.query_one('#spent-time-input', Input).focus()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == 'confirm-btn':
            self._confirm()
        elif event.button.id == 'cancel-btn':
            self.dismiss(None)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._confirm()

    def _confirm(self) -> None:
        time_input = self.query_one('#spent-time-input', Input)
        date_input = self.query_one('#spent-date-input', Input)

        seconds = parse_duration(time_input.value)
        if seconds is None:
            self.app.notify('花費時間格式錯誤，請使用 Xd Xh Xm 格式', severity='error')
            time_input.focus()
            return

        now = self._current_time()
        try:
            day = datetime.strptime(date_input.value.strip(), '%Y-%m-%d').date()  # noqa: DTZ007
        except ValueError:
            self.app.notify('日期格式錯誤，請使用 YYYY-MM-DD', severity='error')
            date_input.focus()
            return
        if day > now.date():
            self.app.notify('不能填寫未來的日期', severity='error')
            date_input.focus()
            return

        self.dismiss(SpentTimeResult(
            started=spent_time_started(day, seconds, now),
            time_spent_seconds=seconds,
            comment_text=self.query_one('#spent-comment-input', Input).value.strip(),
        ))

    def action_cancel(self) -> None:
        self.dismiss(None)
