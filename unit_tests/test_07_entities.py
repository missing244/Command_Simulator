"""实体：summon / kill / damage / testfor / testforblock。"""

import unittest

from support import GameCase

Y = 100


class EntityCase(GameCase):
    def setUp(self):
        super().setUp()
        self.game.load_chunk((0, 0))
        self.dim = self.game.dimension()

    def entities(self, identifier=None):
        found = list(self.dim.EntityCache)
        if identifier:
            found = [e for e in found if getattr(e, "Identifier", "") == identifier]
        return found

    def health(self, entity):
        component = entity.get_component("minecraft:health")
        return None if component is None else float(component.CurrentValue)


class SummonTest(EntityCase):
    def test_summon_adds_entity(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.assertEqual(len(self.entities("minecraft:zombie")), 1)

    def test_absolute_xz_is_block_centre(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        zombie = self.entities("minecraft:zombie")[0]
        self.assertEqual(list(zombie.Pos)[0], 5.5)
        self.assertEqual(list(zombie.Pos)[2], 5.5)

    def test_summon_many(self):
        for x in range(3):
            self.run_ok(f"summon cow {x} {Y} 0")
        self.assertEqual(len(self.entities("minecraft:cow")), 3)

    def test_unknown_entity_fails(self):
        self.assertFalse(self.game.outcome(f"summon not_an_entity 0 {Y} 0").ok)

    def test_summoned_entity_is_visible_to_selectors(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.assertTrue(self.game.outcome("testfor @e[type=zombie]").ok)


class KillTest(EntityCase):
    def test_kill_removes_the_entity(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.run_ok("kill @e[type=zombie]")
        # 逻辑上已经不存在：选择器不再匹配（EntityCache 要到下一拍才清理）
        self.assertFalse(self.game.outcome("testfor @e[type=zombie]").ok)

    def test_kill_without_targets_fails(self):
        self.assertFalse(self.game.outcome("kill @e[type=zombie]").ok)


class DamageTest(EntityCase):
    def test_damage_lowers_health(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        zombie = self.entities("minecraft:zombie")[0]
        before = self.health(zombie)
        self.assertIsNotNone(before)
        self.run_ok("damage @e[type=zombie] 5")
        self.assertLess(self.health(zombie), before)

    def test_lethal_damage_removes_the_entity(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        zombie = self.entities("minecraft:zombie")[0]
        self.run_ok("damage @e[type=zombie] 1000")
        self.assertFalse(self.game.outcome("testfor @e[type=zombie]").ok)

    def test_damage_without_targets_fails(self):
        self.assertFalse(self.game.outcome("damage @e[type=zombie] 1").ok)


class TestForTest(EntityCase):
    def test_testfor_succeeds_for_existing_entity(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.run_ok("testfor @e[type=zombie]")

    def test_testfor_fails_for_missing_entity(self):
        self.run_fail("testfor @e[type=cow]")

    def test_testforblock_checks_block_type(self):
        self.run_ok(f"setblock 5 {Y} 5 stone")
        self.run_ok(f"testforblock 5 {Y} 5 stone")
        self.run_fail(f"testforblock 5 {Y} 5 dirt")

    def test_testforblock_accepts_states(self):
        self.run_ok(f'setblock 6 {Y} 6 stone_button["facing_direction"=1]')
        self.run_ok(f'testforblock 6 {Y} 6 stone_button["facing_direction"=1]')
        self.run_fail(f'testforblock 6 {Y} 6 stone_button["facing_direction"=2]')


class EffectOnEntityTest(EntityCase):
    def test_effect_applies_and_clears(self):
        self.run_ok(f"summon zombie 5 {Y} 5")
        self.run_ok("effect @e[type=zombie] speed 10 1")
        self.run_ok("effect @e[type=zombie] clear")


if __name__ == "__main__":
    unittest.main()
