"""快捷鍵說明對話框"""

from dataclasses import dataclass

from rich.console import Group
from rich.console import RenderableType
from rich.table import Table
from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.containers import VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static


@dataclass(frozen=True)
class HelpSection:
    """一組快捷鍵說明"""

    title: str
    entries: tuple[tuple[str, str], ...]  # (按鍵, 說明)
    tab_id: str | None = None  # 所屬分頁；None 表示不屬於特定分頁
    note: str = ''


# Footer 只放最常用的幾個鍵，完整的說明集中在這裡。
# 新增或調整快捷鍵時請一併更新。
HELP_SECTIONS: tuple[HelpSection, ...] = (
    HelpSection(
        title='全域',
        entries=(
            ('?', '開啟這個說明視窗'),
            ('r', '重新載入目前分頁的資料'),
            ('q', '離開程式'),
            ('Tab / Shift+Tab', '在分頁列、輸入框、列表之間切換焦點'),
            ('Esc', '離開輸入框，或關閉目前的對話框'),
        ),
    ),
    HelpSection(
        title='Issues 分頁 — 瀏覽',
        tab_id='my-issues-tab',
        entries=(
            ('↑ ↓', '移動游標'),
            ('Space', '展開或收合游標所在的節點'),
            ('c', '展開或收合與游標同一層的所有節點'),
            ('C', '展開或收合整棵樹的所有節點'),
            ('- / =', '縮小 / 放大 Summary 欄寬'),
        ),
    ),
    HelpSection(
        title='Issues 分頁 — 欄位顯示切換',
        tab_id='my-issues-tab',
        entries=(
            ('s', '顯示 / 隱藏 Status 欄'),
            ('p', '顯示 / 隱藏 SP（Story Points）欄'),
            ('e', '顯示 / 隱藏 A/TOEst 欄（含子任務加總的原始預估工時）'),
            ('w', '顯示 / 隱藏 A/Spent 欄（含子任務加總的已花費工時）'),
            ('d', '顯示 / 隱藏 Start、Due 日期欄'),
            ('g', '顯示 / 隱藏 Epic、Epic Due 欄'),
        ),
        note='Epic 欄只顯示 Epic 的 key，按 G 可在選單中看到標題。Epic Due 以紅色標示代表該 Epic 沒有設定 due date，或 due date 已過而 Epic 尚未完成。',
    ),
    HelpSection(
        title='Issues 分頁 — 編輯游標所在的 Issue',
        tab_id='my-issues-tab',
        entries=(
            ('S', '用月曆對話框設定 Start Date'),
            ('D', '用月曆對話框設定 Due Date'),
            ('Ctrl+S', '連續設定日期：Start → Due → 同層下一張卡，Esc 中斷'),
            ('P', '編輯 Story Points'),
            ('E', '編輯原始預估工時（Time Original Estimate）'),
            ('T', '變更狀態（從可用的 transition 中選擇）'),
            ('W', '填寫 Spent Time：輸入花費時間（如 1h30m）、日期與說明，新增一筆 worklog'),
            ('G', '開啟 Epic 選單：列出專案中未完成 Epic 的 key 與標題，可改掛到別的 Epic 或清除'),
            ('m', '標記要移動的 Issue，游標移到同層的目標位置後按 Enter 重新排序；Esc 取消'),
            ('l', '替游標所在的 Sub-task 新增 worklog（在當天的時間格上選時段）'),
        ),
        note='對 Epic 那一列按 S / D，編輯的就是 Epic 自己的日期，底下各卡的 Epic Due 會跟著更新。',
    ),
    HelpSection(
        title='月曆對話框（設定 Start / Due Date）',
        tab_id='my-issues-tab',
        entries=(
            ('← →', '游標往前 / 往後一天'),
            ('↑ ↓', '游標往前 / 往後一週'),
            ('[ ]', '上個月 / 下個月（PageUp / PageDown 亦可）'),
            ('{ }', '前一年 / 後一年'),
            ('t', '游標跳回今天'),
            ('Enter', '確認，將日期設為游標所在的那一天'),
            ('x', '清除這個日期（Delete / Backspace 亦可）'),
            ('Esc', '取消，不做任何變更'),
        ),
        note='青色區段是套用游標後的 Start–Due 期間，藍底是今天。',
    ),
    HelpSection(
        title='Epic 分頁',
        tab_id='epic-tab',
        entries=(
            ('e / Enter', '設定卡片的 Epic；有標記時套用到所有已標記的卡'),
            ('S / D', '編輯游標所在卡片所屬 Epic 的 Start / Due Date（YYYY-MM-DD，留空清除）'),
            ('Space', '標記 / 取消標記游標所在的卡，並移到下一列'),
            ('a', '全選目前顯示的卡；已全選時則全部取消'),
            ('n', '只顯示還沒有 Epic 的卡（再按一次恢復）'),
            ('/', '跳到 JQL 輸入框；Enter 搜尋，Esc 離開輸入框'),
        ),
        note='Epic 選單可輸入 key 或 summary 過濾，↑ ↓ 選擇，Enter 確認。',
    ),
)


def ordered_sections(active_tab: str | None) -> list[HelpSection]:
    """把目前分頁的說明排到最前面，其次是全域，最後是其他分頁"""
    current = [s for s in HELP_SECTIONS if s.tab_id is not None and s.tab_id == active_tab]
    general = [s for s in HELP_SECTIONS if s.tab_id is None]
    others = [s for s in HELP_SECTIONS if s.tab_id is not None and s.tab_id != active_tab]
    return current + general + others


class HelpScreen(ModalScreen[None]):
    """快捷鍵說明對話框"""

    DEFAULT_CSS = """
    HelpScreen {
        align: center middle;
    }

    #help-dialog {
        width: 96;
        max-width: 95%;
        height: auto;
        max-height: 90%;
        padding: 1 2;
        background: $surface;
        border: thick $primary;
    }

    #help-scroll {
        height: auto;
        max-height: 100%;
    }

    #help-hint {
        margin-top: 1;
        color: $text-muted;
    }
    """

    BINDINGS = [
        Binding('escape,q,question_mark', 'close', '關閉', show=False),
    ]

    def __init__(self, *, active_tab: str | None = None):
        super().__init__()
        self._active_tab = active_tab

    def compose(self) -> ComposeResult:
        with Vertical(id='help-dialog'):
            with VerticalScroll(id='help-scroll'):
                yield Static(self._render_help(), id='help-content')
            yield Static('↑ ↓ 捲動  Esc / q / ? 關閉', id='help-hint')

    def on_mount(self) -> None:
        self.query_one('#help-scroll', VerticalScroll).focus()

    def _render_help(self) -> RenderableType:
        renderables: list[RenderableType] = []
        for index, section in enumerate(ordered_sections(self._active_tab)):
            if index:
                renderables.append(Text(''))
            renderables.append(Text(section.title, style='bold underline'))
            table = Table.grid(padding=(0, 2))
            table.add_column(style='bold cyan', no_wrap=True, min_width=16)
            table.add_column()
            for keys, description in section.entries:
                table.add_row(keys, description)
            renderables.append(table)
            if section.note:
                renderables.append(Text(section.note, style='dim italic'))
        return Group(*renderables)

    def action_close(self) -> None:
        self.dismiss(None)
