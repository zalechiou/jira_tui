import os
import unittest
from datetime import date
from datetime import datetime
from zoneinfo import ZoneInfo

from rich.style import Style
from textual.widgets import TabbedContent

from jira_tui.app import JiraDashboard
from jira_tui.models import JiraIssue
from jira_tui.screens.date_picker import DatePickerModal
from jira_tui.screens.date_picker import shift_month
from jira_tui.screens.epic_select import EpicSelectScreen
from jira_tui.screens.help import HelpScreen
from jira_tui.screens.help import ordered_sections
from jira_tui.screens.spent_time import SpentTimeModal
from jira_tui.tabs.my_issues import MyIssuesTab
from jira_tui.widgets.tree import JiraTree
from jira_tui.worklog import parse_duration
from jira_tui.worklog import spent_time_started
from test_worklog_tab import FakeJiraClient
from test_worklog_tab import WorklogTestApp


class RecordingJiraClient(FakeJiraClient):
    def __init__(self) -> None:
        super().__init__()
        self.updated_issues: list[tuple[str, dict]] = []
        self.open_epics: list[JiraIssue] = []
        self.epic_project_queries: list[list[str]] = []

    def update_issue(self, issue_key: str, fields: dict) -> None:
        self.updated_issues.append((issue_key, fields))

    def search_open_epics(self, project_keys: list[str]) -> list[JiraIssue]:
        self.epic_project_queries.append(project_keys)
        return self.open_epics


def make_issue(
    key: str,
    summary: str,
    *,
    issue_type: str = 'Story',
    epic_key: str | None = None,
    epic_summary: str = '',
    start: str | None = None,
    due: str | None = None,
    rank: str = '',
    status_category: str = 'new',
) -> JiraIssue:
    fields: dict = {
        'summary': summary,
        'issuetype': {'name': issue_type, 'hierarchyLevel': 1 if issue_type == 'Epic' else 0},
        'project': {'key': 'PROJ', 'name': 'PROJ'},
        'status': {'name': 'To Do', 'statusCategory': {'key': status_category}},
        'customfield_10015': start,
        'duedate': due,
        'customfield_10019': rank or key,
    }
    if epic_key:
        fields['parent'] = {
            'key': epic_key,
            'fields': {
                'summary': epic_summary,
                'issuetype': {'name': 'Epic', 'hierarchyLevel': 1},
            },
        }
    return JiraIssue.model_validate({'key': key, 'fields': fields})


class ShiftMonthTests(unittest.TestCase):
    def test_clamps_to_last_day_of_shorter_month(self) -> None:
        self.assertEqual(date(2027, 2, 28), shift_month(date(2027, 1, 31), 1))

    def test_crosses_year_boundaries(self) -> None:
        self.assertEqual(date(2027, 1, 15), shift_month(date(2026, 12, 15), 1))
        self.assertEqual(date(2025, 12, 15), shift_month(date(2026, 12, 15), -12))


class ParseDurationTests(unittest.TestCase):
    def test_parses_units_with_eight_hour_days(self) -> None:
        self.assertEqual(30 * 60, parse_duration('30m'))
        self.assertEqual(2 * 3600, parse_duration('2h'))
        self.assertEqual(8 * 3600, parse_duration('1d'))
        self.assertEqual(8 * 3600 + 2 * 3600 + 30 * 60, parse_duration('1d 2h 30m'))
        self.assertEqual(90 * 60, parse_duration('1H30M'))

    def test_parses_decimals_and_bare_numbers_as_hours(self) -> None:
        self.assertEqual(90 * 60, parse_duration('1.5h'))
        self.assertEqual(2 * 3600, parse_duration('2'))
        self.assertEqual(15 * 60, parse_duration('0.25'))

    def test_rejects_invalid_or_non_positive_input(self) -> None:
        for value in ('', '  ', 'abc', '1x', '1h junk', 'h', '0', '0m', '-1h'):
            with self.subTest(value=value):
                self.assertIsNone(parse_duration(value))


class SpentTimeStartedTests(unittest.TestCase):
    TZ = ZoneInfo('Asia/Taipei')

    def test_today_starts_duration_before_now(self) -> None:
        now = datetime(2026, 12, 15, 14, 30, 45, tzinfo=self.TZ)
        self.assertEqual(
            datetime(2026, 12, 15, 13, 0, tzinfo=self.TZ),
            spent_time_started(date(2026, 12, 15), 90 * 60, now),
        )

    def test_today_never_starts_before_midnight(self) -> None:
        now = datetime(2026, 12, 15, 1, 0, tzinfo=self.TZ)
        self.assertEqual(
            datetime(2026, 12, 15, 0, 0, tzinfo=self.TZ),
            spent_time_started(date(2026, 12, 15), 3 * 3600, now),
        )

    def test_earlier_day_starts_at_nine(self) -> None:
        now = datetime(2026, 12, 15, 14, 30, tzinfo=self.TZ)
        self.assertEqual(
            datetime(2026, 12, 12, 9, 0, tzinfo=self.TZ),
            spent_time_started(date(2026, 12, 12), 3600, now),
        )


class HelpSectionTests(unittest.TestCase):
    def test_active_tab_sections_come_first(self) -> None:
        sections = ordered_sections('epic-tab')
        self.assertEqual('epic-tab', sections[0].tab_id)
        self.assertIsNone(sections[1].tab_id)

    def test_unknown_tab_starts_with_general_section(self) -> None:
        self.assertIsNone(ordered_sections('home-tab')[0].tab_id)


class IssuesTabTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        os.environ['JIRA_HOST'] = 'https://example.atlassian.net'
        os.environ['JIRA_USER'] = 'user@example.com'
        os.environ['JIRA_TOKEN'] = 'token'
        self.client = RecordingJiraClient()
        self.app = WorklogTestApp(self.client)

    async def _load(self, pilot, issues: list[JiraIssue], external: list[JiraIssue] | None = None) -> JiraTree:
        self.app.query_one(TabbedContent).active = 'my-issues-tab'
        await pilot.pause()
        tab = self.app.query_one(MyIssuesTab)
        tab._on_search_complete(issues, external or [])
        # 載入後分頁會延遲 0.1 秒把游標移到第一個節點，等它跑完再操作
        await pilot.pause(0.2)
        tree = tab.query_one(JiraTree)
        tree.root.expand_all()
        tree.focus()
        await pilot.pause()
        return tree

    def _node(self, tree: JiraTree, key: str):
        return next(
            node for node in tree._tree_nodes.values()
            if node.data and node.data.issue and node.data.issue.key == key
        )

    def _row(self, tree: JiraTree, key: str) -> str:
        return tree.render_label(self._node(tree, key), Style(), Style()).plain

    async def _settle(self, pilot) -> None:
        await pilot.pause()
        await self.app.workers.wait_for_complete()
        await pilot.pause()

    def test_footer_only_shows_a_few_common_keys(self) -> None:
        shown = [b.key for b in JiraDashboard.BINDINGS if b.show]
        self.assertEqual(['S', 'D', 'T', 'W', 'r', 'question_mark', 'q'], shown)

    async def test_due_date_is_edited_through_calendar_dialog(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha', start='2026-12-01', due='2026-12-10'),
            ])
            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()

            await pilot.press('D')
            await pilot.pause()
            self.assertIsInstance(self.app.screen, DatePickerModal)
            self.assertEqual(date(2026, 12, 10), self.app.screen.cursor)

            # 右移一天、下移一週、下個月、後一年
            await pilot.press('right', 'down', ']', '}')
            self.assertEqual(date(2028, 1, 18), self.app.screen.cursor)
            await pilot.press('{', '[', 'up', 'left', 'right')
            self.assertEqual(date(2026, 12, 11), self.app.screen.cursor)

            await pilot.press('enter')
            await self._settle(pilot)

            self.assertNotIsInstance(self.app.screen, DatePickerModal)
            issue = self._node(tree, 'PROJ-1').data.issue
            self.assertEqual(date(2026, 12, 11), issue.fields.duedate.date())
            self.assertEqual([('PROJ-1', {'duedate': '2026-12-11'})], self.client.updated_issues)

    async def test_calendar_dialog_can_clear_and_cancel(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha', start='2026-12-01', due='2026-12-10'),
            ])
            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()

            await pilot.press('S')
            await pilot.pause()
            await pilot.press('right', 'escape')
            await self._settle(pilot)
            self.assertEqual([], self.client.updated_issues)

            await pilot.press('S')
            await pilot.pause()
            await pilot.press('x')
            await self._settle(pilot)
            issue = self._node(tree, 'PROJ-1').data.issue
            self.assertIsNone(issue.fields.start_date)
            self.assertEqual([('PROJ-1', {'customfield_10015': None})], self.client.updated_issues)

    async def test_unchanged_date_does_not_call_api(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [make_issue('PROJ-1', 'Alpha', due='2026-12-10')])
            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()
            await pilot.press('D')
            await pilot.pause()
            await pilot.press('enter')
            await self._settle(pilot)
            self.assertEqual([], self.client.updated_issues)

    async def test_continuous_mode_walks_start_due_then_next_sibling(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha', start='2026-12-01', due='2026-12-10', rank='a'),
                make_issue('PROJ-2', 'Beta', rank='b'),
            ])
            node = next(
                n for n in tree._tree_nodes.values()
                if n.data and n.data.issue and n.data.issue.key == 'PROJ-1'
                and n.parent is not None and n.parent.data.title == 'No Sprint'
            )
            tree.move_cursor(node)
            await pilot.pause()

            await pilot.press('ctrl+s')
            await pilot.pause()
            self.assertEqual('start', self.app.screen._field)
            await pilot.press('right', 'enter')  # start -> 12/02
            await pilot.pause()
            self.assertEqual('due', self.app.screen._field)
            self.assertEqual('PROJ-1', self.app.screen._issue_key)
            self.assertEqual(date(2026, 12, 2), self.app.screen.cursor)  # 延續上一步的日期
            await pilot.press('down', 'enter')  # due -> 12/09
            await pilot.pause()
            self.assertEqual('PROJ-2', self.app.screen._issue_key)
            self.assertEqual('start', self.app.screen._field)
            self.assertEqual(date(2026, 12, 9), self.app.screen.cursor)
            await pilot.press('escape')
            await self._settle(pilot)

            self.assertEqual(
                [
                    ('PROJ-1', {'customfield_10015': '2026-12-02'}),
                    ('PROJ-1', {'duedate': '2026-12-09'}),
                ],
                self.client.updated_issues,
            )

    async def test_rows_show_epic_and_epic_due(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(
                pilot,
                [
                    make_issue('PROJ-1', 'Alpha', epic_key='PROJ-90', epic_summary='Platform'),
                    make_issue('PROJ-2', 'Beta', epic_key='PROJ-91', epic_summary='Overdue epic'),
                    make_issue('PROJ-3', 'Gamma', epic_key='PROJ-92', epic_summary='Undated epic'),
                    make_issue('PROJ-4', 'No epic'),
                    make_issue('PROJ-92', 'Undated epic', issue_type='Epic'),
                ],
                [
                    make_issue('PROJ-90', 'Platform', issue_type='Epic', due='2099-12-31'),
                    make_issue('PROJ-91', 'Overdue epic', issue_type='Epic', due='2000-01-01'),
                ],
            )

            row = self._row(tree, 'PROJ-1')
            self.assertIn('PROJ-90', row)
            self.assertNotIn('Platform', row)  # Epic 欄只顯示 key
            self.assertIn('2099-12-31', row)
            self.assertIn('2000-01-01', self._row(tree, 'PROJ-2'))
            self.assertIn('未設定', self._row(tree, 'PROJ-3'))
            self.assertNotIn('未設定', self._row(tree, 'PROJ-4'))
            # Epic 自己那一列不重複顯示 Epic 欄
            self.assertNotIn('未設定', self._row(tree, 'PROJ-92'))

            header = str(self.app.query_one('#columns-header').render())
            self.assertIn('Epic Due', header)

            await pilot.press('g')
            await pilot.pause()
            self.assertNotIn('PROJ-90', self._row(tree, 'PROJ-1'))
            self.assertNotIn('Epic', str(self.app.query_one('#columns-header').render()))

    async def test_editing_epic_due_updates_child_rows(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha', epic_key='PROJ-92', epic_summary='Undated epic'),
                make_issue('PROJ-92', 'Undated epic', issue_type='Epic', start='2027-12-01'),
            ])
            self.assertIn('未設定', self._row(tree, 'PROJ-1'))

            tree.move_cursor(self._node(tree, 'PROJ-92'))
            await pilot.pause()
            await pilot.press('D')
            await pilot.pause()
            self.assertIsInstance(self.app.screen, DatePickerModal)
            self.app.screen._cursor = date(2027, 12, 30)
            await pilot.press('right', 'enter')
            await self._settle(pilot)

            self.assertEqual([('PROJ-92', {'duedate': '2027-12-31'})], self.client.updated_issues)
            self.assertIn('2027-12-31', self._row(tree, 'PROJ-1'))

    async def test_rows_fit_the_tree_width(self) -> None:
        async with self.app.run_test(size=(150, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha ' * 30, epic_key='PROJ-90', epic_summary='Platform'),
            ])
            self.assertLessEqual(tree.virtual_size.width, tree.size.width)

    async def test_epic_dialog_shows_titles_and_sets_epic(self) -> None:
        self.client.open_epics = [
            make_issue('PROJ-91', 'Billing revamp', issue_type='Epic', due='2099-06-30'),
            make_issue('PROJ-90', 'Platform', issue_type='Epic', due='2099-12-31'),
        ]
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(
                pilot,
                [make_issue('PROJ-1', 'Alpha', epic_key='PROJ-90', epic_summary='Platform')],
                [make_issue('PROJ-90', 'Platform', issue_type='Epic', due='2099-12-31')],
            )
            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()

            await pilot.press('G')
            await self._settle(pilot)
            self.assertIsInstance(self.app.screen, EpicSelectScreen)
            self.assertEqual([['PROJ']], self.client.epic_project_queries)
            from textual.widgets import OptionList
            options = self.app.screen.query_one(OptionList)
            prompts = [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]
            self.assertIn('✓ PROJ-90  Platform', prompts)
            self.assertIn('  PROJ-91  Billing revamp', prompts)
            self.assertEqual(prompts.index('✓ PROJ-90  Platform'), options.highlighted)

            await pilot.press('down', 'enter')
            await self._settle(pilot)

            self.assertNotIsInstance(self.app.screen, EpicSelectScreen)
            self.assertEqual([('PROJ-1', {'parent': {'key': 'PROJ-91'}})], self.client.updated_issues)
            row = self._row(tree, 'PROJ-1')
            self.assertIn('PROJ-91', row)
            self.assertIn('2099-06-30', row)

    async def test_epic_dialog_can_clear_epic_and_rejects_epic_rows(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [
                make_issue('PROJ-1', 'Alpha', epic_key='PROJ-92', epic_summary='Done epic'),
                make_issue('PROJ-92', 'Done epic', issue_type='Epic'),
            ])
            tree.move_cursor(self._node(tree, 'PROJ-92'))
            await pilot.pause()
            await pilot.press('G')
            await self._settle(pilot)
            self.assertNotIsInstance(self.app.screen, EpicSelectScreen)

            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()
            await pilot.press('G')
            await self._settle(pilot)
            self.assertIsInstance(self.app.screen, EpicSelectScreen)
            await pilot.press('up', 'enter')  # 目前的 Epic 上一個就是「清除」
            await self._settle(pilot)

            self.assertEqual([('PROJ-1', {'parent': None})], self.client.updated_issues)
            self.assertNotIn('PROJ-92', self._row(tree, 'PROJ-1'))

    async def test_spent_time_dialog_logs_work_and_updates_parents_in_place(self) -> None:
        story = make_issue('PROJ-1', 'Alpha', epic_key='PROJ-90', epic_summary='Platform')
        story.fields.time_spent = 1800
        story.fields.aggregate_time_spent = 1800
        epic = make_issue('PROJ-90', 'Platform', issue_type='Epic')
        epic.fields.aggregate_time_spent = 3600
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [story, epic])
            node = self._node(tree, 'PROJ-1')
            tree.move_cursor(node)
            await pilot.pause()

            await pilot.press('W')
            await pilot.pause()
            self.assertIsInstance(self.app.screen, SpentTimeModal)
            await pilot.press(*'1h30m', 'tab', 'tab')
            await pilot.press(*'review', 'enter')
            await self._settle(pilot)

            self.assertNotIsInstance(self.app.screen, SpentTimeModal)
            self.assertEqual(1, len(self.client.added_worklogs))
            added = self.client.added_worklogs[0]
            self.assertEqual('PROJ-1', added['issue_key'])
            self.assertEqual(5400, added['time_spent_seconds'])
            self.assertEqual('review', added['comment_text'])
            self.assertIsNotNone(added['started'].tzinfo)

            self.assertEqual(1800 + 5400, story.fields.time_spent)
            self.assertEqual(1800 + 5400, story.fields.aggregate_time_spent)
            self.assertEqual(3600 + 5400, epic.fields.aggregate_time_spent)
            # 沒有重新載入：游標還在原本的節點上
            self.assertIs(node, tree.cursor_node)

    async def test_spent_time_dialog_rejects_bad_input_and_failure_keeps_numbers(self) -> None:
        story = make_issue('PROJ-1', 'Alpha')
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [story])
            tree.move_cursor(self._node(tree, 'PROJ-1'))
            await pilot.pause()

            await pilot.press('W')
            await pilot.pause()
            await pilot.press(*'abc', 'enter')
            await self._settle(pilot)
            self.assertIsInstance(self.app.screen, SpentTimeModal)  # 格式錯誤，對話框還在
            self.assertEqual([], self.client.added_worklogs)

            # 未來的日期不能填
            from textual.widgets import Input
            self.app.screen.query_one('#spent-time-input', Input).value = '1h'
            self.app.screen.query_one('#spent-date-input', Input).value = '2999-01-01'
            await pilot.press('enter')
            await self._settle(pilot)
            self.assertIsInstance(self.app.screen, SpentTimeModal)

            # API 失敗時本地數字不變
            self.client.fail_add_worklog = True
            self.app.screen.query_one('#spent-date-input', Input).value = '2020-01-02'
            await pilot.press('enter')
            await self._settle(pilot)
            self.assertNotIsInstance(self.app.screen, SpentTimeModal)
            self.assertIsNone(story.fields.time_spent)
            self.assertIsNone(story.fields.aggregate_time_spent)

    async def test_question_mark_opens_help_for_active_tab(self) -> None:
        async with self.app.run_test(size=(160, 40)) as pilot:
            tree = await self._load(pilot, [make_issue('PROJ-1', 'Alpha')])
            await pilot.press('question_mark')
            await pilot.pause()
            self.assertIsInstance(self.app.screen, HelpScreen)
            self.assertEqual('my-issues-tab', self.app.screen._active_tab)

            await pilot.press('escape')
            await pilot.pause()
            self.assertNotIsInstance(self.app.screen, HelpScreen)
            self.assertIs(tree, self.app.focused)


if __name__ == '__main__':
    unittest.main()
