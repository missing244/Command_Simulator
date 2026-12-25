"""世界级纯数据对象：游戏规则、计分板、时间、常加载区、BiList / EntitySet。

这些类不依赖 tick 线程，直接构造即可测；把它们从世界对象里拆出来测，
可以在不启动模拟器的情况下覆盖序列化、边界值和“失效后不许读”的约定。
"""

import unittest

import support  # noqa: F401  触发原生扩展打桩
from main_source.bedrock_edition.GameClass.dimension import (
    BiList, EntitySet, TimeManager, TickingAreaManager,
)
from main_source.bedrock_edition.GameClass.world import (
    GameRuleManager, ScoreboardIdentity, ScoreboardManager, ScoreboardObjective, World,
)
from package import python_nbt as nbt


class GameRuleTest(unittest.TestCase):
    def test_defaults_are_loaded(self):
        rules = GameRuleManager()
        self.assertTrue(rules.commandblocksenabled)
        self.assertTrue(rules.doentitydrops)
        self.assertFalse(rules.doimmediaterespawn)
        self.assertEqual(rules.spawnradius, 5)

    def test_set_valid_boolean(self):
        rules = GameRuleManager()
        rules.commandblocksenabled = False
        self.assertFalse(rules.commandblocksenabled)

    def test_set_valid_int(self):
        rules = GameRuleManager()
        rules.spawnradius = 12
        self.assertEqual(rules.spawnradius, 12)

    def test_wrong_type_is_silently_ignored(self):
        rules = GameRuleManager()
        rules.commandblocksenabled = "false"
        self.assertTrue(rules.commandblocksenabled)

    def test_out_of_range_int_is_silently_ignored(self):
        rules = GameRuleManager()
        old = rules.spawnradius
        rules.spawnradius = -1
        self.assertEqual(rules.spawnradius, old)

    def test_unknown_rule_raises(self):
        rules = GameRuleManager()
        with self.assertRaises(KeyError):
            rules.not_a_rule = True

    def test_serialization_contains_every_known_rule(self):
        data = GameRuleManager().serialization()
        self.assertIn("commandblocksenabled", data)
        self.assertIn("keepinventory", data)
        self.assertIsInstance(data["spawnradius"], int)

    def test_deserialization_ignores_unknown_and_wrong_types(self):
        rules = GameRuleManager.deserialization({
            "commandblocksenabled": False,
            "spawnradius": "not int",
            "not_a_rule": 1,
        })
        self.assertFalse(rules.commandblocksenabled)
        self.assertEqual(rules.spawnradius, 5)


class ScoreboardIdentityTest(unittest.TestCase):
    def test_string_identity_is_hashed_to_stable_id(self):
        first = ScoreboardIdentity("Steve", ScoreboardIdentity.TypeFakePlayer)
        second = ScoreboardIdentity("Steve", ScoreboardIdentity.TypeFakePlayer)
        self.assertEqual(first, second)
        self.assertEqual(hash(first), hash(second))
        self.assertEqual(first.DisplayName, "Steve")

    def test_two_names_differ(self):
        self.assertNotEqual(ScoreboardIdentity("a", 3), ScoreboardIdentity("b", 3))

    def test_identity_fields_are_immutable_except_display_name(self):
        identity = ScoreboardIdentity("Steve", 3)
        identity.DisplayName = "Steve2"
        self.assertEqual(identity.DisplayName, "Steve2")
        with self.assertRaises(AttributeError):
            identity.Identifier = 1


class ScoreboardObjectiveTest(unittest.TestCase):
    def test_score_crud(self):
        objective = ScoreboardObjective("kills")
        participant = ScoreboardIdentity("Steve", 3)
        self.assertIsNone(objective.get_score(participant))
        objective.set_score(participant, 5)
        self.assertEqual(objective.get_score(participant), 5)
        self.assertIn(participant, objective)
        self.assertEqual(list(objective), [(participant, 5)])
        objective.set_score(participant, 9)
        self.assertEqual(objective.get_score(participant), 9)
        del objective[participant]
        self.assertNotIn(participant, objective)

    def test_clear_scores(self):
        objective = ScoreboardObjective("kills")
        a, b = ScoreboardIdentity("a", 3), ScoreboardIdentity("b", 3)
        objective.set_score(a, 1)
        objective.set_score(b, 2)
        objective.clear_score(a)
        self.assertNotIn(a, objective)
        objective.clear_score()
        self.assertEqual(list(objective), [])

    def test_score_requires_identity(self):
        objective = ScoreboardObjective("kills")
        with self.assertRaises(TypeError):
            objective.get_score("Steve")
        with self.assertRaises(TypeError):
            objective.set_score("Steve", 1)

    def test_removed_objective_cannot_be_read(self):
        objective = ScoreboardObjective("kills")
        objective.IsValid = False
        with self.assertRaises(AttributeError):
            objective.set_score(ScoreboardIdentity("a", 3), 1)

    def test_fields_are_immutable(self):
        objective = ScoreboardObjective("kills")
        with self.assertRaises(AttributeError):
            objective.Criteria = "other"


class ScoreboardManagerTest(unittest.TestCase):
    def setUp(self):
        self.manager = ScoreboardManager()

    def test_add_get_remove(self):
        objective = self.manager.add_objective("kills", "dummy")
        self.assertIsNotNone(objective)
        self.assertIs(self.manager.get_objective("kills"), objective)
        self.assertTrue(self.manager.remove_objective("kills"))
        self.assertIsNone(self.manager.get_objective("kills"))
        self.assertFalse(self.manager.remove_objective("kills"))

    def test_duplicate_objective_is_rejected(self):
        self.assertIsNotNone(self.manager.add_objective("kills"))
        self.assertIsNone(self.manager.add_objective("kills"))

    def test_display_slots(self):
        self.manager.add_objective("kills")
        self.assertTrue(self.manager.modify_display_slot("sidebar", "kills"))
        self.assertEqual(self.manager._ScoreboardManager__DisplaySidebar, "kills")
        self.assertFalse(self.manager.modify_display_slot("not_a_slot", "kills"))
        self.assertFalse(self.manager.modify_display_slot("sidebar", "missing"))

    def test_removing_displayed_objective_clears_slot(self):
        self.manager.add_objective("kills")
        self.manager.modify_display_slot("sidebar", "kills")
        self.manager.remove_objective("kills")
        self.assertIsNone(self.manager._ScoreboardManager__DisplaySidebar)

    def test_register_identity_for_fake_player(self):
        identity = self.manager.register_identity("Steve")
        self.assertEqual(identity.IdentityType, ScoreboardIdentity.TypeFakePlayer)
        self.assertEqual(identity.DisplayName, "Steve")

    def test_clear_participant(self):
        self.manager.add_objective("kills")
        identity = self.manager.register_identity("Steve")
        self.manager.get_objective("kills").set_score(identity, 3)
        self.manager.clear_participant(identity)
        self.assertNotIn(identity, self.manager.get_objective("kills"))

    def test_serialization_roundtrip(self):
        self.manager.add_objective("kills", "dummy", "击杀数")
        self.manager.modify_display_slot("sidebar", "kills")
        identity = self.manager.register_identity("Steve")
        self.manager.get_objective("kills").set_score(identity, 7)

        data = self.manager.serialization()
        loaded = ScoreboardManager.deserialization(data)
        objective = loaded.get_objective("kills")
        self.assertIsNotNone(objective)
        self.assertEqual(objective.DisplayName, "击杀数")
        self.assertEqual(loaded._ScoreboardManager__DisplaySidebar, "kills")

    def test_deserialization_rejects_unsupported_version(self):
        with self.assertRaises(ValueError):
            ScoreboardManager.deserialization(nbt.TAG_Compound({"FormatVersion": nbt.TAG_Byte(2)}))

    def test_iteration_and_contains(self):
        self.manager.add_objective("kills")
        self.manager.add_objective("deaths")
        self.assertIn("kills", self.manager)
        self.assertEqual({objective.Identifier for objective in self.manager}, {"kills", "deaths"})


class TimeManagerTest(unittest.TestCase):
    def test_initial_time(self):
        time = TimeManager()
        self.assertEqual(time.CurrentTime, 0)
        self.assertEqual(time.get_day(), 0)
        self.assertEqual(time.get_time_of_day(), 0)
        self.assertEqual(time.TicksPerDay, 24000)
        self.assertEqual(time.TicksPerSecond, 20)

    def test_set_time(self):
        time = TimeManager()
        time.set_time(25000)
        self.assertEqual(time.get_day(), 1)
        self.assertEqual(time.get_time_of_day(), 1000)

    def test_set_time_of_day_advances_to_next_occurrence(self):
        time = TimeManager()
        time.set_time_of_day("day")
        self.assertEqual(time.get_time_of_day(), 1000)
        time.set_time_of_day("night")
        self.assertEqual(time.get_time_of_day(), 13000)

    def test_set_time_of_day_wraps_forward(self):
        time = TimeManager()
        time.set_time(20000)
        time.set_time_of_day("day")
        self.assertEqual(time.get_day(), 1)
        self.assertEqual(time.get_time_of_day(), 1000)

    def test_invalid_marker(self):
        with self.assertRaises(KeyError):
            TimeManager().set_time_of_day("not_a_time")

    def test_resolve_marker(self):
        time = TimeManager()
        self.assertEqual(time.resolve_time_marker("day"), 1000)
        self.assertEqual(time.resolve_time_marker("minecraft:noon"), 6000)
        self.assertIsNone(time.resolve_time_marker("nope"))

    def test_serialization_roundtrip(self):
        time = TimeManager()
        time.set_time(12345)
        loaded = TimeManager().deserialization(time.serialization())
        self.assertEqual(loaded.CurrentTime, 12345)

    def test_deserialization_ignores_non_compound(self):
        time = TimeManager()
        self.assertIs(time.deserialization(None), time)


class TickingAreaTest(unittest.TestCase):
    def test_create_square_converts_to_chunk_coordinates(self):
        manager = TickingAreaManager()
        self.assertTrue(manager.create_square("area", [0, 0, 0], [31, 10, 31]))
        self.assertTrue(manager.has_tickingarea("area"))
        data = manager.serialization()
        self.assertEqual(data["area"]["StartPos"], [0, 0])
        self.assertEqual(data["area"]["EndPos"], [1, 1])

    def test_create_circle(self):
        manager = TickingAreaManager()
        self.assertTrue(manager.create_circle("circle", [0, 0, 0], 2))
        data = manager.serialization()
        self.assertEqual(data["circle"]["AreaType"], "circle")
        self.assertEqual(data["circle"]["StartPos"], [-2, -2])

    def test_invalid_radius(self):
        manager = TickingAreaManager()
        with self.assertRaises(ValueError):
            manager.create_circle("bad", [0, 0, 0], 0)
        with self.assertRaises(ValueError):
            manager.create_circle("bad", [0, 0, 0], 5)

    def test_missing_coordinates(self):
        manager = TickingAreaManager()
        with self.assertRaises(ValueError):
            manager.create_square("bad", [0, 0], [1, 1, 1])

    def test_capacity_is_ten(self):
        manager = TickingAreaManager()
        for index in range(10):
            self.assertTrue(manager.create_square(f"area{index}", [0, 0, 0], [0, 0, 0]))
        self.assertEqual(manager.AreaCount, 10)
        self.assertFalse(manager.has_capacity())
        self.assertFalse(manager.create_square("overflow", [0, 0, 0], [0, 0, 0]))

    def test_remove(self):
        manager = TickingAreaManager()
        manager.create_square("area", [0, 0, 0], [0, 0, 0])
        self.assertTrue(manager.remove_tickingarea("area"))
        self.assertFalse(manager.remove_tickingarea("area"))
        manager.create_square("area", [0, 0, 0], [0, 0, 0])
        manager.remove_all()
        self.assertEqual(manager.AreaCount, 0)

    def test_serialization_is_deep_copy(self):
        manager = TickingAreaManager()
        manager.create_square("area", [0, 0, 0], [0, 0, 0])
        data = manager.serialization()
        data["area"]["StartPos"][0] = 99
        self.assertEqual(manager.serialization()["area"]["StartPos"][0], 0)

    def test_deserialization_filters_invalid_entries(self):
        manager = TickingAreaManager.deserialization({
            "good": {"AreaType": "square", "StartPos": [0, 0], "EndPos": [1, 1], "Preload": True},
            "bad_type": {"AreaType": "circle", "StartPos": "x", "EndPos": [1, 1]},
            "bad_kind": {"AreaType": "nope", "StartPos": [0, 0], "EndPos": [1, 1]},
        })
        self.assertTrue(manager.has_tickingarea("good"))
        self.assertFalse(manager.has_tickingarea("bad_type"))
        self.assertFalse(manager.has_tickingarea("bad_kind"))


class BiListTest(unittest.TestCase):
    def test_append_is_unique_and_returns_index(self):
        values = BiList()
        self.assertEqual(values.append("a"), 0)
        self.assertEqual(values.append("a"), 0)
        self.assertEqual(len(values), 1)
        self.assertEqual(values.append("b"), 1)

    def test_lookup_by_index_and_value(self):
        values = BiList(["a", "b", "c"])
        self.assertEqual(values[0], "a")
        self.assertEqual(values["b"], 1)
        self.assertIn("c", values)
        self.assertEqual(values.index("b"), 1)

    def test_setitem_updates_backward_index(self):
        values = BiList(["a", "b"])
        values[0] = "c"
        self.assertEqual(values["c"], 0)
        self.assertNotIn("a", values)
        with self.assertRaises(ValueError):
            values[1] = "c"

    def test_delete_by_index_and_value(self):
        values = BiList(["a", "b", "c"])
        del values[0]
        self.assertEqual(list(values), ["b", "c"])
        self.assertEqual(values["c"], 1)
        del values["b"]
        self.assertEqual(list(values), ["c"])

    def test_pop_insert_extend(self):
        values = BiList(["a", "b"])
        values.insert(1, "x")
        self.assertEqual(list(values), ["a", "x", "b"])
        self.assertEqual(values["b"], 2)
        values.extend(["c", "a"])
        self.assertEqual(list(values), ["a", "x", "b", "c"])
        self.assertEqual(values.pop(1), "x")
        self.assertEqual(list(values), ["a", "b", "c"])

    def test_remove_and_clear(self):
        values = BiList(["a", "b"])
        values.remove("a")
        self.assertEqual(list(values), ["b"])
        with self.assertRaises(ValueError):
            values.remove("missing")
        values.clear()
        self.assertEqual(len(values), 0)

    def test_copy_and_reversed(self):
        values = BiList(["a", "b"])
        copied = values.copy()
        copied.append("c")
        self.assertEqual(list(values), ["a", "b"])
        self.assertEqual(list(reversed(values)), ["b", "a"])

    def test_out_of_range(self):
        with self.assertRaises(IndexError):
            BiList(["a"])[5]
        with self.assertRaises(IndexError):
            BiList(["a"]).__setitem__(5, "b")
        with self.assertRaises(IndexError):
            BiList(["a"]).__delitem__(5)


class EntitySetTest(unittest.TestCase):
    class Entity:
        def __init__(self, name):
            self.name = name

        def __hash__(self):
            return hash(self.name)

        def __eq__(self, other):
            return isinstance(other, EntitySetTest.Entity) and other.name == self.name

        def __repr__(self):
            return f"<{self.name}>"

    def test_dedupes_and_preserves_insertion_order(self):
        a, b = self.Entity("a"), self.Entity("b")
        entities = EntitySet([a, b, a])
        self.assertEqual(list(entities), [a, b])
        self.assertEqual(len(entities), 2)
        self.assertIn(a, entities)

    def test_append_extend_discard_remove(self):
        a, b = self.Entity("a"), self.Entity("b")
        entities = EntitySet()
        entities.append(a)
        entities.append(a)
        entities.extend([b, a])
        self.assertEqual(len(entities), 2)
        entities.discard(self.Entity("missing"))
        entities.remove(b)
        self.assertEqual(list(entities), [a])
        with self.assertRaises(ValueError):
            entities.remove(b)

    def test_clear_and_copy(self):
        a = self.Entity("a")
        entities = EntitySet([a])
        copied = entities.copy()
        self.assertEqual(copied, [a])
        entities.clear()
        self.assertEqual(len(entities), 0)
        self.assertEqual(copied, [a])


class WorldTest(unittest.TestCase):
    def test_tick_and_music_queue(self):
        class FakeThread:
            IsChallenge = True
            WorldPath = None

        world = World(FakeThread())
        self.assertEqual(world.CurrentTick, 0)
        world.__tick__()
        self.assertEqual(world.CurrentTick, 1)
        world.play_music("a")
        world.queue_music("b")
        self.assertEqual(world.Music[0]["track"], "a")
        self.assertEqual(world.Music[-1]["track"], "b")
        world.stop_music()
        self.assertEqual(world.Music[0]["track"], "b")

    def test_invalid_music_mode(self):
        class FakeThread:
            IsChallenge = True
            WorldPath = None

        world = World(FakeThread())
        with self.assertRaises(ValueError):
            world.play_music("a", "bad")
        with self.assertRaises(ValueError):
            world.queue_music("a", "bad")


if __name__ == "__main__":
    unittest.main()
