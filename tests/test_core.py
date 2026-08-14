from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
PACKAGE_NAME = "smart_qq_group_test_package"
spec = importlib.util.spec_from_file_location(
    PACKAGE_NAME,
    PROJECT_DIR / "__init__.py",
    submodule_search_locations=[str(PROJECT_DIR)],
)
assert spec and spec.loader
package = importlib.util.module_from_spec(spec)
sys.modules[PACKAGE_NAME] = package
spec.loader.exec_module(package)

moderation = __import__(f"{PACKAGE_NAME}.moderation", fromlist=["*"])
storage = __import__(f"{PACKAGE_NAME}.storage", fromlist=["*"])
onebot = __import__(f"{PACKAGE_NAME}.onebot", fromlist=["*"])
Rule = moderation.Rule
find_match = moderation.find_match
parse_semantic_result = moderation.parse_semantic_result
validate_rule = moderation.validate_rule
GroupStore = storage.GroupStore
OneBotActions = onebot.OneBotActions
raw_value = onebot.raw_value


class ModerationTests(unittest.TestCase):
    def test_keyword_is_case_insensitive(self) -> None:
        rule = Rule(1, "keyword", "Spam")
        self.assertEqual(find_match("this is SPAM", [rule]), rule)

    def test_regex_rule(self) -> None:
        rule = Rule(2, "regex", r"加群\s*\d+")
        self.assertEqual(find_match("请加群 123", [rule]), rule)

    def test_invalid_regex_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            validate_rule("regex", "(")

    def test_semantic_result_parser(self) -> None:
        result = parse_semantic_result(
            '```json\n{"violation": true, "reason": "广告", "confidence": 0.9}\n```'
        )
        self.assertEqual(result, (True, "广告", 0.9))

    def test_semantic_result_parser_rejects_non_json(self) -> None:
        with self.assertRaises(ValueError):
            parse_semantic_result("yes")


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.store = GroupStore(Path(self.temp.name) / "test.db")
        self.store.initialize()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_group_data_is_isolated(self) -> None:
        self.store.add_message("100", "1", "Alice", "hello", 50)
        self.store.add_message("200", "2", "Bob", "secret", 50)
        self.assertEqual(self.store.recent_messages("100", 10)[0]["content"], "hello")
        self.assertEqual(len(self.store.recent_messages("100", 10)), 1)

    def test_rules_and_memories_round_trip(self) -> None:
        rule_id = self.store.add_rule("100", "keyword", "spam")
        memory_id = self.store.add_memory("100", "群规是保持友善")
        self.assertEqual(self.store.list_rules("100")[0].id, rule_id)
        self.assertEqual(self.store.list_memories("100")[0][0], memory_id)
        self.assertTrue(self.store.delete_rule("100", rule_id))
        self.assertTrue(self.store.delete_memory("100", memory_id))

    def test_warnings_bans_and_joins(self) -> None:
        self.assertEqual(self.store.add_warning("100", "7", "spam"), 1)
        self.assertEqual(self.store.add_warning("100", "7", "spam"), 2)
        self.assertEqual(self.store.get_warning("100", "7"), 2)
        self.assertTrue(self.store.clear_warning("100", "7"))

        self.store.ban_user("7", "abuse")
        self.assertEqual(self.store.get_ban_reason("7"), "abuse")
        self.assertTrue(self.store.unban_user("7"))

        self.assertEqual(self.store.record_join("100", "7", 60), 1)
        self.assertEqual(self.store.record_join("100", "8", 60), 2)

    def test_keyword_schedule_and_vote_workflows(self) -> None:
        item_id = self.store.add_keyword_reply("100", "contains", "hello", "world")
        self.assertEqual(self.store.list_keyword_replies("100")[0]["id"], item_id)
        self.assertTrue(self.store.delete_keyword_reply("100", item_id))

        schedule_id = self.store.add_schedule("100", "umo", "ping", 60)
        self.assertEqual(self.store.list_schedules("100")[0]["id"], schedule_id)
        due = self.store.claim_due_schedules(now=2**31)
        self.assertEqual(due[0]["content"], "ping")
        self.assertTrue(self.store.delete_schedule("100", schedule_id))

        vote_id = self.store.start_vote("100", "9", "spam", 2, 600)
        first = self.store.cast_vote("100", vote_id, "1")
        self.assertFalse(first["passed"])
        second = self.store.cast_vote("100", vote_id, "2")
        self.assertTrue(second["passed"])

    def test_vote_rejects_duplicate_and_target(self) -> None:
        vote_id = self.store.start_vote("100", "9", "spam", 3, 600)
        self.store.cast_vote("100", vote_id, "1")
        with self.assertRaisesRegex(ValueError, "已经投过票"):
            self.store.cast_vote("100", vote_id, "1")
        with self.assertRaisesRegex(ValueError, "不能给自己投票"):
            self.store.cast_vote("100", vote_id, "9")


class _FakeBot:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def call_action(self, action: str, **params: object) -> None:
        self.calls.append((action, params))


class _FakeMessage:
    message_id = "42"


class _FakeEvent:
    def __init__(self, platform: str = "aiocqhttp") -> None:
        self.platform = platform
        self.bot = _FakeBot()
        self.message_obj = _FakeMessage()

    def get_platform_name(self) -> str:
        return self.platform

    def get_group_id(self) -> str:
        return "100"


class OneBotTests(unittest.IsolatedAsyncioTestCase):
    async def test_management_actions_map_to_onebot(self) -> None:
        event = _FakeEvent()
        self.assertTrue(await OneBotActions.delete_message(event))
        self.assertTrue(await OneBotActions.mute_member(event, "7", 90))
        self.assertTrue(await OneBotActions.kick_member(event, "7", True))
        self.assertEqual(event.bot.calls[0][0], "delete_msg")
        self.assertEqual(event.bot.calls[1][1]["duration"], 90)
        self.assertTrue(event.bot.calls[2][1]["reject_add_request"])

    async def test_official_qq_degrades_without_actions(self) -> None:
        event = _FakeEvent("qq_official")
        self.assertFalse(await OneBotActions.delete_message(event))
        self.assertEqual(event.bot.calls, [])

    def test_raw_value_accepts_dict_or_object(self) -> None:
        self.assertEqual(raw_value({"post_type": "notice"}, "post_type"), "notice")


if __name__ == "__main__":
    unittest.main()
