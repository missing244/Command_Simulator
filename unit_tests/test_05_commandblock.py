"""命令方块与调度器（CommandBlockRunner）。

要点：命令方块执行器只扫描 Constants.COMMAND_BLOCK_LOAD_CHUNK
（区块 100..105，即 x/z 在 1600~1695），所以所有用例都放在这一区域。
"""

import unittest
from pathlib import Path
from unittest.mock import patch

from support import GameCase
from main_source.bedrock_edition.DebugUtility.cb_depoly import CBDeployCompiler
from main_source.bedrock_edition.DebugUtility.feedback import TestDataSave

BASE = (1600, 100, 1600)
OBJ = "ticks"


class CommandBlockCase(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk(BASE)
        self.game.enable_command_blocks(BASE, radius=4)
        self.run_ok(f"scoreboard objectives add {OBJ} dummy")
        self.player = self.game.player(0)

    def score(self):
        return self.game.sim.MinecraftWorld.Scoreboard.get_objective(OBJ).get_score(
            self.player.ScoreboardIdentity
        ) or 0

    def tick_command(self, command=f"scoreboard players add Player0 {OBJ} 1"):
        return f"{command}"


class RepeatingBlockTest(CommandBlockCase):
    def test_runs_every_tick(self):
        self.game.place_command_block(BASE, self.tick_command(), "repeating", auto=True)
        self.game.tick(3)
        self.assertEqual(self.score(), 3)

    def test_delay_is_respected(self):
        self.game.place_command_block(BASE, self.tick_command(), "repeating", auto=True, delay=2)
        self.game.tick(4)
        # 每 3 拍执行一次（delay=2 表示等待 2 拍后再跑）
        self.assertIn(self.score(), (1, 2))

    def test_not_executed_when_game_rule_disabled(self):
        self.run_ok("gamerule commandblocksenabled false")
        self.game.place_command_block(BASE, self.tick_command(), "repeating", auto=True)
        self.game.tick(3)
        self.assertEqual(self.score(), 0)

    def test_needs_redstone_when_not_auto(self):
        self.game.place_command_block(BASE, self.tick_command(), "repeating", auto=False)
        self.game.tick(3)
        self.assertEqual(self.score(), 0)

    def test_broken_command_is_recorded(self):
        """失败的 CommandResult 应进入当前刻的调试反馈记录，而不是被静默吞掉。"""
        manager = self.game.sim.DebugTerminal.DebugManager
        current_tick = int(self.game.sim.MinecraftWorld.CurrentTick)
        record = TestDataSave(manager)
        manager.DebugRecords[current_tick + 1] = record

        self.game.place_command_block(BASE, "this_is_not_a_command", "repeating", auto=True)
        self.game.tick(1)

        self.assertTrue(record.Results)
        result = record.Results[-1]
        self.assertFalse(result.success)
        self.assertIn("命令编译失败", result.output)

    def test_broken_command_does_not_raise(self):
        """退一步：至少不能把异常抛到 tick 循环外面，否则整个模拟会停摆。"""
        self.game.place_command_block(BASE, "this_is_not_a_command", "repeating", auto=True)
        self.game.tick(1)  # 不抛异常即通过


class PulseBlockTest(CommandBlockCase):
    def test_pulse_runs_only_once(self):
        self.game.place_command_block(BASE, self.tick_command(), "impulse", auto=True)
        self.game.tick(4)
        self.assertEqual(self.score(), 1)


class ChainBlockTest(CommandBlockCase):
    """链式方块由前一个方块触发：脉冲 -> 链 -> 链。"""

    def build_chain(self, commands):
        # facing_direction=5 才是 +x（0..5 依次是 下/上/北/南/西/东），链沿着 +x 排列
        for index, command in enumerate(commands):
            pos = (BASE[0] + index, BASE[1], BASE[2])
            mode = "impulse" if index == 0 else "chain"
            self.game.place_command_block(pos, command, mode, auto=True, facing=5)

    def test_chain_runs_after_the_pulse_block(self):
        self.build_chain([
            self.tick_command(),
            self.tick_command(),
        ])
        self.game.tick(1)
        self.assertEqual(self.score(), 2)

    def test_chain_stops_at_a_failing_conditional_block(self):
        # 第一条失败（未知命令），后面的条件链式方块不应该执行
        self.build_chain([
            "not_a_command",
            self.tick_command(),
        ])
        # 把第二条改成条件方块
        self.game.place_command_block(
            (BASE[0] + 1, BASE[1], BASE[2]), self.tick_command(), "chain", auto=True,
            conditional=True, facing=5,
        )
        self.game.tick(1)
        self.assertEqual(self.score(), 0)


class CBDeployCompilerTest(GameCase):
    """#reload 使用的命令方块部署脚本编译器。"""

    def setUp(self):
        super().setUp()
        self.folder = self.game.world_path / "command_blocks"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.compiler = CBDeployCompiler(self.game.sim)

    def compile_files(self, paths):
        original_glob = Path.glob

        def fake_glob(folder, pattern):
            if folder == self.folder and pattern == "*.txt":
                return iter(paths)
            return original_glob(folder, pattern)

        with patch.object(Path, "glob", fake_glob):
            self.compiler.compile()

    def test_each_file_requires_its_own_start(self):
        first = self.folder / "a.txt"
        second = self.folder / "b.txt"
        first.write_text("start 0 0 0\nempty\n", encoding="utf-8")
        second.write_text("empty\n", encoding="utf-8")

        self.compile_files([first, second])

        self.assertEqual(len(self.compiler.commands), 1)
        self.assertIn(str(second), self.compiler.errors)
        self.assertIn("命令写入前需定义 start 命令", self.compiler.errors[str(second)][0][3])

    def test_non_utf8_file_is_reported_without_aborting_compile(self):
        bad = self.folder / "bad.txt"
        good = self.folder / "good.txt"
        bad.write_bytes(b"\xff\xfe")
        good.write_text("start 0 0 0\nempty\n", encoding="utf-8")

        self.compile_files([bad, good])

        self.assertEqual(len(self.compiler.open_errors), 1)
        self.assertIn("编码错误", self.compiler.open_errors[0])
        self.assertIn(str(bad), self.compiler.open_errors[0])
        self.assertEqual(len(self.compiler.commands), 1)

    def test_open_errors_are_cleared_between_compiles(self):
        path = self.folder / "script.txt"
        path.write_bytes(b"\xff\xfe")
        self.compile_files([path])
        self.assertTrue(self.compiler.open_errors)

        path.write_text("start 0 0 0\nempty\n", encoding="utf-8")
        self.compile_files([path])

        self.assertEqual(self.compiler.open_errors, [])
        self.assertEqual(len(self.compiler.commands), 1)


if __name__ == "__main__":
    unittest.main()
