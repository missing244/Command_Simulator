"""引导层自检：能无界面构造、世界可读写、玩家已生成。

这组测试的意义在于：如果它挂了，其它所有测试都没有参考价值。
"""

import unittest

from support import Game, GameCase


class BootstrapTest(GameCase):
    def test_simulator_boots_without_ui(self):
        self.assertEqual(self.game.sim.GameVersion, (26, 50, 0))
        # __start_up__ 会起 tick 线程；测试里不应该有额外线程
        self.assertFalse(self.game.sim.IsGameRunning)

    def test_five_players_are_created(self):
        names = [p.CustomName for p in self.game.players]
        self.assertEqual(names, ["Player0", "Player1", "Player2", "Player3", "Player4"])
        self.assertEqual(len({p.UniqueID for p in self.game.players}), 5)

    def test_three_dimensions_exist(self):
        for name in ("overworld", "nether", "the_end"):
            self.assertIsNotNone(self.game.dimension(name))

    def test_chunk_loads_and_block_reads(self):
        dim = self.game.load_chunk((0, 0))
        block = self.game.block((5, -60, 5))
        self.assertEqual((block.x, block.y, block.z), (5, -60, 5))
        self.assertTrue(block.Permutation.name.startswith("minecraft:"))
        self.assertIs(dim, self.game.dimension())

    def test_world_directory_is_writable(self):
        self.assertTrue(self.game.world_path.is_dir())
        # 构造时应该已经建立了 dimension/overworld 目录
        self.assertTrue((self.game.world_path / "dimension" / "overworld").is_dir())


class IndependentGameTest(unittest.TestCase):
    """两个实例必须互不干扰（世界是临时目录，不是全局单例）。"""

    def test_two_games_do_not_share_state(self):
        a, b = Game(), Game()
        a.load_chunk((0, 0))
        b.load_chunk((0, 0))
        a.run_ok("setblock 1 -55 1 gold_block")
        self.assertEqual(a.block_id((1, -55, 1)), "minecraft:gold_block")
        self.assertNotEqual(b.block_id((1, -55, 1)), "minecraft:gold_block")


if __name__ == "__main__":
    unittest.main()
