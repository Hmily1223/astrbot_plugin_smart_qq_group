from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

try:
    from astrbot.core.star.star import star_map
    from astrbot.core.star.star_handler import star_handlers_registry
except ImportError:  # Core-only test environments intentionally omit AstrBot.
    star_map = None
    star_handlers_registry = None


PROJECT_DIR = Path(__file__).resolve().parents[1]
PACKAGE_NAME = "smart_qq_group_astrbot_test"


@unittest.skipIf(star_map is None, "AstrBot is not installed")
class AstrBotIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        spec = importlib.util.spec_from_file_location(
            PACKAGE_NAME,
            PROJECT_DIR / "__init__.py",
            submodule_search_locations=[str(PROJECT_DIR)],
        )
        assert spec and spec.loader
        package = importlib.util.module_from_spec(spec)
        sys.modules[PACKAGE_NAME] = package
        spec.loader.exec_module(package)
        cls.plugin_module = __import__(f"{PACKAGE_NAME}.main", fromlist=["*"])

    def test_schema_and_handler_registration(self) -> None:
        schema = json.loads((PROJECT_DIR / "_conf_schema.json").read_text("utf-8"))
        self.assertGreaterEqual(len(schema), 20)
        metadata = star_map[f"{PACKAGE_NAME}.main"]
        self.assertIs(metadata.star_cls_type, self.plugin_module.SmartQQGroup)
        handlers = star_handlers_registry.get_handlers_by_module_name(
            f"{PACKAGE_NAME}.main"
        )
        names = {handler.handler_name for handler in handlers}
        self.assertGreaterEqual(len(handlers), 30)
        self.assertTrue(
            {"observe_group_message", "enrich_group_request", "vote_cast"} <= names
        )

    async def test_plugin_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                self.plugin_module.StarTools,
                "get_data_dir",
                return_value=Path(temp_dir),
            ):
                plugin = self.plugin_module.SmartQQGroup(MagicMock(), {})
                await plugin.initialize()
                self.assertTrue((Path(temp_dir) / "smart_qq.db").exists())
                self.assertIsNotNone(plugin._background_task)
                await plugin.terminate()
                self.assertTrue(plugin._background_task.done())

    async def test_onebot_moderation_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(
                self.plugin_module.StarTools,
                "get_data_dir",
                return_value=Path(temp_dir),
            ):
                plugin = self.plugin_module.SmartQQGroup(
                    MagicMock(),
                    {
                        "moderation_enabled": True,
                        "moderation_action": "delete",
                        "warning_limit": 3,
                    },
                )
                await plugin.initialize()
            plugin.store.add_rule("100", "keyword", "spam")

            event = MagicMock()
            event.get_platform_name.return_value = "aiocqhttp"
            event.get_group_id.return_value = "100"
            event.get_sender_id.return_value = "7"
            event.get_sender_name.return_value = "Alice"
            event.get_self_id.return_value = "99"
            event.message_str = "SPAM link"
            event.unified_msg_origin = "adapter:GroupMessage:100"
            event.message_obj.message_id = "42"
            event.message_obj.raw_message = {"post_type": "message"}
            event.bot.call_action = AsyncMock()
            event.plain_result.side_effect = lambda value: value

            results = [item async for item in plugin.observe_group_message(event)]

            event.bot.call_action.assert_awaited_once_with(
                "delete_msg", message_id="42"
            )
            event.should_call_llm.assert_called_once_with(False)
            event.stop_event.assert_called_once()
            self.assertEqual(plugin.store.get_warning("100", "7"), 1)
            self.assertIn("累计 1 次", results[0])
            await plugin.terminate()


if __name__ == "__main__":
    unittest.main()
