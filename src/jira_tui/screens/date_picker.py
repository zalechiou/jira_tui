# ruff: noqa: DTZ005
"""月曆日期選擇對話框"""

import calendar
from dataclasses import dataclass
from datetime import date
from datetime import datetime
from datetime import timedelta

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static


FIELD_LABELS: dict[str, str] = {
    'start': 'Start Date',
    'due': 'Due Date',
}


@dataclass
class DatePickerResult:
    """日期選擇結果"""

    value: date | None  # None 表示清除日期


def shift_month(day: date, months: int) -> date:
    """往前/往後移動指定月數，日期超過該月天數時停在月底"""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    if not (date.min.year <= year <= date.max.year):
        return day
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


class DatePickerModal(ModalScreen[DatePickerResult | None]):
    """以月曆呈現、用游標移動來選擇日期的對話框

    dismiss 結果：
        None                         取消
        DatePickerResult(None)       清除日期
        DatePickerResult(date)       選擇的日期
    """

    WEEKS = 6  # 固定畫 6 週，換月時高度不會跳動
    TODAY_BG = 'dodger_blue1'
    RANGE_STYLE = 'cyan'
    WEEKDAY_HEADER = ('Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su')

    DEFAULT_CSS = """
    DatePickerModal {
        align: center middle;
    }

    #date-picker-dialog {
        width: 46;
        height: auto;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
    }

    #date-picker-title {
        margin-bottom: 1;
    }

    #date-picker-calendar {
        width: 100%;
        content-align: center middle;
        margin-bottom: 1;
    }

    #date-picker-status {
        margin-bottom: 1;
    }

    #date-picker-hint {
        color: $text-muted;
    }
    """

    BINDINGS = [
        Binding('left,h', 'move_days(-1)', '前一天', show=False),
        Binding('right,l', 'move_days(1)', '後一天', show=False),
        Binding('up,k', 'move_days(-7)', '上一週', show=False),
        Binding('down,j', 'move_days(7)', '下一週', show=False),
        Binding('[,pageup', 'move_months(-1)', '上個月', show=False),
        Binding('],pagedown', 'move_months(1)', '下個月', show=False),
        Binding('{', 'move_months(-12)', '前一年', show=False),
        Binding('}', 'move_months(12)', '後一年', show=False),
        Binding('t', 'today', '今天', show=False),
        Binding('enter', 'confirm', '確認', show=False),
        Binding('x,delete,backspace', 'clear', '清除', show=False),
        Binding('escape', 'cancel', '取消', show=False),
    ]

    def __init__(
        self,
        *,
        issue_key: str,
        field: str,
        start: date | None,
        due: date | None,
        summary: str = '',
        initial: date | None = None,
    ):
        """
        Args:
            issue_key: 要編輯的 issue key（顯示用）
            field: 編輯的欄位 ('start' | 'due')
            start: 目前的 start date
            due: 目前的 due date
            summary: issue summary（顯示用）
            initial: 指定游標的初始位置；未指定時停在該欄位目前的日期，沒有則是今天
        """
        super().__init__()
        self._issue_key = issue_key
        self._field = field
        self._start = start
        self._due = due
        self._summary = summary
        current = start if field == 'start' else due
        self._cursor: date = initial or current or self._today()

    @property
    def cursor(self) -> date:
        """目前游標所在的日期"""
        return self._cursor

    def _today(self) -> date:
        return datetime.now().date()

    def compose(self) -> ComposeResult:
        with Vertical(id='date-picker-dialog'):
            yield Static(id='date-picker-title')
            yield Static(id='date-picker-calendar')
            yield Static(id='date-picker-status')
            yield Static(
                '←→ 日  ↑↓ 週  [ ] 月  { } 年  t 今天\nEnter 確認  x 清除  Esc 取消',
                id='date-picker-hint',
            )

    def on_mount(self) -> None:
        title = Text(f'編輯 {self._issue_key} 的 {FIELD_LABELS[self._field]}', style='bold')
        if self._summary:
            title.append(f'\n{self._summary}', style='not bold dim')
        self.query_one('#date-picker-title', Static).update(title)
        self._refresh()

    # === 顯示 ===

    def _preview_range(self) -> tuple[date | None, date | None]:
        """游標套用後的 (start, due)，用來預覽期間"""
        if self._field == 'start':
            return self._cursor, self._due
        return self._start, self._cursor

    def _render_calendar(self) -> Text:
        cursor = self._cursor
        today = self._today()
        start, due = self._preview_range()
        if start and due and start > due:
            start, due = due, start

        result = Text(justify='center')
        result.append(f'{cursor.year} 年 {cursor.month} 月\n', style='bold')
        result.append(' '.join(self.WEEKDAY_HEADER) + '\n', style='dim')

        first = cursor.replace(day=1)
        grid_start = first - timedelta(days=first.weekday())  # 週一開始
        for week in range(self.WEEKS):
            for weekday in range(7):
                day = grid_start + timedelta(days=week * 7 + weekday)
                result.append(f'{day.day:>2}', style=self._day_style(day, today, start, due))
                if weekday < 6:
                    # 期間內的間隔也上色，讓期間看起來是連續的一條
                    in_range = start and due and start <= day < due
                    result.append(' ', style=f'on {self.RANGE_STYLE}' if in_range else '')
            if week < self.WEEKS - 1:
                result.append('\n')
        return result

    def _day_style(self, day: date, today: date, start: date | None, due: date | None) -> str:
        if day == self._cursor:
            return 'bold reverse'
        in_range = (start and due and start <= day <= due) or day in (start, due)
        if in_range:
            return f'black on {self.RANGE_STYLE}'
        if day == today:
            return f'bold on {self.TODAY_BG}'
        if day.month != self._cursor.month:
            return 'dim'
        if day.weekday() >= 5:
            return 'dim italic'
        return ''

    def _render_status(self) -> Text:
        def fmt(value: date | None) -> str:
            return value.isoformat() if value else '未設定'

        result = Text()
        for field, current in (('start', self._start), ('due', self._due)):
            label = 'Start' if field == 'start' else 'Due'
            if field == self._field:
                result.append(f'{label}: ', style='bold')
                if current != self._cursor:
                    result.append(f'{fmt(current)} → ', style='dim')
                result.append(self._cursor.strftime('%Y-%m-%d (%a)'), style='bold')
            else:
                result.append(f'{label}: {fmt(current)}', style='dim')
            if field == 'start':
                result.append('\n')
        return result

    def _refresh(self) -> None:
        self.query_one('#date-picker-calendar', Static).update(self._render_calendar())
        self.query_one('#date-picker-status', Static).update(self._render_status())

    # === Actions ===

    def action_move_days(self, days: int) -> None:
        try:
            self._cursor += timedelta(days=days)
        except OverflowError:
            return
        self._refresh()

    def action_move_months(self, months: int) -> None:
        self._cursor = shift_month(self._cursor, months)
        self._refresh()

    def action_today(self) -> None:
        self._cursor = self._today()
        self._refresh()

    def action_confirm(self) -> None:
        self.dismiss(DatePickerResult(self._cursor))

    def action_clear(self) -> None:
        self.dismiss(DatePickerResult(None))

    def action_cancel(self) -> None:
        self.dismiss(None)
