"""实体与维度的运行时对象：生命/伤害、组件、玩家等级、区块落盘与方块读写。

命令层已经覆盖了大部分行为；这里直接调 `Dimension` / `Entity` 的 API，
把命令背后的对象契约固定下来。
"""

import unittest

import support  # noqa: F401
from support import GameCase

from main_source.bedrock_edition.GameClass.dimension import IllegalPositionError
from main_source.bedrock_edition.GameClass.entity import (
    EntityHealthComponent, EntityItemComponent, LevelManager,
)
from main_source.bedrock_edition.GameClass.item import ItemStack


class EntityRuntimeTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 100, 0))
        self.sim = self.game.sim
        self.zombie = self.dim.spawn_entity("minecraft:zombie", (0, 100, 0), (0, 0))

    def health(self, entity=None):
        component = (entity or self.zombie).get_component(EntityHealthComponent)
        return float(component.CurrentValue)

    def test_spawn_registers_entity(self):
        self.assertIn(self.zombie, self.dim.EntityCache)
        self.assertTrue(self.zombie.IsValid)
        self.assertEqual(self.health(), 20.0)

    def test_damage_reduces_health(self):
        self.assertTrue(self.zombie.apply_damage(5))
        self.assertEqual(self.health(), 15.0)

    def test_hurt_immunity_blocks_second_hit(self):
        self.assertTrue(self.zombie.apply_damage(5))
        self.assertTrue(self.zombie.apply_damage(5))
        self.assertEqual(self.health(), 15.0)

    def test_lethal_damage_kills(self):
        self.zombie.apply_damage(1000)
        self.assertEqual(self.health(), 0.0)

    def test_invulnerable_entity_ignores_damage(self):
        self.zombie.Invulnerable = True
        self.assertFalse(self.zombie.apply_damage(5))
        self.assertEqual(self.health(), 20.0)

    def test_tags_and_custom_name(self):
        self.zombie.Tags.add("marked")
        self.zombie.CustomName = "Bob"
        self.assertIn("marked", self.zombie.Tags)
        self.assertEqual(self.zombie.CustomName, "Bob")
        self.assertEqual(self.zombie.ScoreboardIdentity.DisplayName, "Bob")

    def test_identifier_is_immutable(self):
        with self.assertRaises(AttributeError):
            self.zombie.Identifier = "minecraft:cow"

    def test_serialization_dict(self):
        self.zombie.Tags.add("a")
        data = self.zombie.serialization_dict()
        self.assertEqual(data["type"], "minecraft:zombie")
        self.assertEqual(data["tags"], ["a"])
        self.assertTrue(data["valid"])
        self.assertEqual(data["passengers"], [])

    def test_entity_serialization_contains_core_fields(self):
        tag = self.zombie.serialization()
        self.assertEqual(tag["Identifier"].value, "minecraft:zombie")
        self.assertEqual(int(tag["UniqueID"].value), self.zombie.UniqueID)
        self.assertIn("EntityGroupData", tag)

    def test_dead_entity_nbt_roundtrip(self):
        self.zombie.CustomName = "Dead"
        self.zombie.Tags.add("dead")
        self.zombie.kill()
        tag = self.zombie.serialization()
        loaded = self.sim.SimulatorModule.Entity.deserialization(tag, self.dim)
        self.assertEqual(loaded.Identifier, "minecraft:zombie")
        self.assertEqual(loaded.CustomName, "Dead")
        self.assertIn("dead", loaded.Tags)
        self.assertIsNotNone(loaded.get_component(EntityHealthComponent))

    def test_chunk_with_dead_entity_can_reload(self):
        self.zombie.CustomName = "Dead"
        self.zombie.kill()
        self.dim.__save_chunk__((0, 0))
        self.dim.__load_chunk__((0, 0))
        loaded = [entity for entity in self.dim.EntityCache
                  if getattr(entity, "Identifier", "") == "minecraft:zombie"]
        self.assertTrue(loaded)
        self.assertEqual(loaded[0].CustomName, "Dead")


class PlayerRuntimeTest(GameCase):
    def setUp(self):
        super().setUp()
        self.player = self.game.player(0)

    def test_gamemode_manager(self):
        self.player.GameMode.set_mode("creative")
        self.assertEqual(self.player.GameMode.Mode, self.player.GameMode.CREATIVE)
        self.assertTrue(self.player.GameMode.query_mode("creative"))
        self.player.GameMode.set_mode("survival")
        self.assertEqual(self.player.GameMode.Mode, self.player.GameMode.SURVIVAL)

    def test_level_manager(self):
        level = self.player.LevelInfo
        self.assertIsInstance(level, LevelManager)
        level.set_level(5)
        self.assertEqual(int(level.Level), 5)
        level.add_experience(10)
        self.assertGreaterEqual(float(level.Progress), 0.0)

    def test_level_serialization_roundtrip(self):
        self.player.LevelInfo.set_level(3)
        tag = self.player.LevelInfo.serialization()
        loaded = LevelManager().deserialization(tag)
        self.assertEqual(int(loaded.Level), 3)

    def test_input_permissions(self):
        manager = self.player.InputPermission
        manager.set_permission("movement", True)
        self.assertTrue(manager.get_permission("movement"))
        manager.set_permission("movement", False)
        self.assertFalse(manager.get_permission("movement"))


class ItemEntityTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 100, 0))
        self.sim = self.game.sim
        self.item_entity = self.dim.spawn_entity("minecraft:item", (0, 100, 0), (0, 0))

    def test_item_component(self):
        component = self.item_entity.get_component(EntityItemComponent)
        self.assertIsNotNone(component)
        component.ItemStack = self.sim.SimulatorModule.ItemStack("diamond", 2)
        self.assertEqual(component.ItemStack.Identifier, "minecraft:diamond")
        self.assertEqual(int(component.ItemStack.Count), 2)

    def test_item_entity_tick(self):
        self.item_entity.__tick__()  # 不抛异常即通过


class DimensionRuntimeTest(GameCase):
    def setUp(self):
        super().setUp()
        self.dim = self.game.load_chunk((0, 100, 0))
        self.sim = self.game.sim

    def test_loaded_chunk_is_active(self):
        self.assertTrue(self.dim.is_chunk_active((0, 100, 0)))

    def test_set_and_get_block_permutation(self):
        permutation = self.sim.SimulatorModule.BlockPermutation("minecraft:stone", {})
        self.dim.set_block_permutation([1, 100, 1], permutation)
        self.assertEqual(self.dim.get_block_permutation([1, 100, 1]), permutation)
        self.assertEqual(self.dim.get_block([1, 100, 1]).Permutation, permutation)

    def test_out_of_bounds_height_is_rejected(self):
        permutation = self.sim.SimulatorModule.BlockPermutation("minecraft:stone", {})
        with self.assertRaises(IllegalPositionError):
            self.dim.set_block_permutation([1, -999, 1], permutation)
        with self.assertRaises(IllegalPositionError):
            self.dim.set_block_permutation([1, 999, 1], permutation)

    def test_fill_blocks_direct(self):
        permutation = self.sim.SimulatorModule.BlockPermutation("minecraft:glass", {})
        count, items = self.dim.fill_blocks((10, 100, 10), (11, 100, 11), permutation, "replace")
        self.assertEqual(count, 4)
        self.assertEqual(self.dim.get_block([10, 100, 10]).Permutation.name, "minecraft:glass")
        self.assertEqual(self.dim.get_block([11, 100, 11]).Permutation.name, "minecraft:glass")

    def test_fill_blocks_sorts_reversed_coordinates(self):
        """命令层会先排序；直接调用 fill_blocks 时它自己也必须正确处理反向 z。"""
        permutation = self.sim.SimulatorModule.BlockPermutation("minecraft:sand", {})
        count, _ = self.dim.fill_blocks((10, 100, 10), (11, 100, 9), permutation, "replace")
        self.assertEqual(count, 4)
        self.assertEqual(self.dim.get_block([10, 100, 9]).Permutation.name, "minecraft:sand")
        self.assertEqual(self.dim.get_block([11, 100, 10]).Permutation.name, "minecraft:sand")

    def test_clone_blocks_direct(self):
        self.game.load_chunk((20, 100, 20))
        self.game.load_chunk((30, 100, 30))
        self.run_ok("setblock 20 100 20 diamond_block")
        self.run_ok("setblock 21 100 20 emerald_block")
        count = self.dim.clone_blocks((20, 100, 20), (21, 100, 20), (30, 100, 30), "replace", "normal", None)
        self.assertEqual(count, 2)
        self.assertEqual(self.dim.get_block([30, 100, 30]).Permutation.name, "minecraft:diamond_block")
        self.assertEqual(self.dim.get_block([31, 100, 30]).Permutation.name, "minecraft:emerald_block")

    def test_chunk_survives_save_and_reload(self):
        """在实体为空的区块里验证 chunks.db 落盘；带生物的区块受实体反序列化缺陷影响。"""
        self.game.load_chunk((160, 0, 160))
        permutation = self.sim.SimulatorModule.BlockPermutation("minecraft:stone", {})
        self.dim.set_block_permutation([160, 100, 160], permutation)
        self.dim.__save_chunk__((10, 10))
        self.dim.__load_chunk__((10, 10))
        self.assertEqual(self.dim.get_block([160, 100, 160]).Permutation.name, "minecraft:stone")


if __name__ == "__main__":
    unittest.main()
