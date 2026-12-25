"""测试用脚手架：无界面启动一个完整的模拟器实例。

用法::

    from support import Game, GameCase

    class MyTest(GameCase):
        def test_something(self):
            r = self.game.run("setblock 0 0 0 stone")
            self.assertTrue(r.success)

设计要点：
* 真正的 ``__start_up__`` 会 ``LoopThread.start()`` 起一个 tick 线程，测试里不启动它，
  只手工执行前四步反序列化（游戏源 / 世界 / 维度 / 玩家），启动耗时约 0.1 秒。
* 世界目录用临时目录，每个用例一份，互不影响。
* 原生扩展（brotli / leveldb）由 ``_bootstrap`` 打桩。
"""

from __future__ import annotations

import atexit
import os
import shutil
import uuid
import unittest
import warnings
from pathlib import Path

import _bootstrap  # 必须最先导入：注入 sys.path

_bootstrap.install_stubs()  # 原生扩展（brotli / leveldb）在本机不可用时打桩

# 项目里不少地方依赖 GC 关闭 sqlite / 文件句柄；测试输出会被几百条 ResourceWarning 淹没。
warnings.filterwarnings("ignore", category=ResourceWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=SyntaxWarning)

# 有些环境（例如沙箱 / 只读 TMPDIR）里系统临时目录不可写，而模拟器会在世界目录下
# 建 dimension/... 子目录。统一把测试工作目录放到工程内的 .test_tmp，跑完自动清理。
TMP_ROOT = Path(os.environ.get("MCSIM_TEST_TMP") or (Path(_bootstrap.ROOT) / ".test_tmp"))
_TMP_DIRS: list[Path] = []
_GAMES: list["Game"] = []


def temp_dir(prefix: str = "mcsim-test-") -> Path:
    """在工程内的 .test_tmp 下建一个临时目录（系统 TMPDIR 可能不可写）。

    刻意不用 ``tempfile.mkdtemp``：某些 Windows 沙箱会给它创建的目录加上
    拒绝访问的 ACL，导致后续 mkdir 失败；用普通 ``os.makedirs`` 则不触发。
    """
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    while True:
        path = TMP_ROOT / f"{prefix}{uuid.uuid4().hex[:8]}"
        try:
            os.makedirs(path)
        except FileExistsError:
            continue
        _TMP_DIRS.append(path)
        return path


def _cleanup_temp_dirs():
    # 先把所有 Game 的 sqlite 连接关掉，否则 Windows 上 chunks.db 仍被占用，
    # rmtree 会静默失败，.test_tmp 里就会越积越多。
    for game in _GAMES:
        try:
            game.close()
        except Exception:
            pass
    _GAMES.clear()
    import gc
    gc.collect()
    for path in _TMP_DIRS:
        shutil.rmtree(path, ignore_errors=True)
    _TMP_DIRS.clear()
    try:
        TMP_ROOT.rmdir()
    except OSError:
        pass


atexit.register(_cleanup_temp_dirs)

import contextlib
import io

# 项目的原生扩展加载器在识别不到平台时会自己 print 一段 traceback 再退回占位实现，
# 那是预期内的（我们用桩顶上），导入时把这次噪音吞掉，避免测试输出里出现假报错。
with contextlib.redirect_stderr(io.StringIO()):
    from main_source.bedrock_edition.CommandClass import CommandContext
    from main_source.bedrock_edition.GameClass.thread import MinecraftSimulator
    # 这两个 C_API 在导入时会尝试从 ABI_File 复制 .pyd 并在失败时 print traceback。
    # 测试用桩顶上，提前在重定向里导入，避免后续单个测试再触发一段假报错。
    import package.MCStructureManage.C_API  # noqa: F401
    import package.MCBEWorld.C_API  # noqa: F401

VERSION = (26, 50, 0)


class Outcome:
    """把三种返回值（CommandResult / ParserResult / CompileError）压成统一视图。"""

    def __init__(self, raw):
        self.raw = raw
        self.kind = type(raw).__name__
        if self.kind == "CommandResult":
            self.ok = bool(raw.success)
            self.output = raw.output
        elif self.kind == "ParserResult":
            self.ok = False
            self.output = str(raw.error)
        elif self.kind == "CompileError":
            self.ok = False
            self.output = raw.message
        else:  # 未知类型：明确报出来，别让测试悄悄通过
            raise TypeError(f"run_command 返回了预料之外的类型：{self.kind}")

    def __repr__(self):
        return f"Outcome({self.kind}, ok={self.ok}, output={self.output!r})"


class Game:
    """一层薄封装，把常用的读取操作做得像断言一样好写。"""

    def __init__(self, world_path: Path | None = None):
        self.world_path = Path(world_path or temp_dir())
        self.sim = MinecraftSimulator(self.world_path)
        self.sim.GameSource.deserialization()
        self.sim.MinecraftWorld.deserialization()
        self.sim.DimensionManager.deserialization()
        self.sim.player_deserialization()
        self._closed = False
        _GAMES.append(self)

    def close(self):
        """关闭维度 sqlite 连接；测试结束/进程退出时由 cleanup 调用。"""
        if self._closed:
            return
        self._closed = True
        for _, dimension in self.sim.DimensionManager:
            database = getattr(dimension, "_Dimension__DataBase", None)
            close = getattr(database, "close", None)
            if close is not None:
                close()

    # ---- 基础 ----
    @property
    def players(self):
        return self.sim.OnlinePlayer

    def player(self, index: int = 0):
        return self.sim.OnlinePlayer[index]

    def dimension(self, name: str = "overworld"):
        return self.sim.DimensionManager.get_dimension(name)

    def load_chunk(self, pos, name: str = "overworld"):
        """区块不会自动载入；测试里显式加载，否则 get_block/setblock 会抛 UnloadedChunksError。

        ``pos`` 可以传方块坐标 (x, y, z)，也可以直接传区块坐标 (cx, cz)。
        """
        dim = self.dimension(name)
        chunk_pos = (pos[0] // 16, pos[2] // 16) if len(pos) >= 3 else (pos[0], pos[1])
        dim.__load_chunk__(chunk_pos)
        return dim

    # ---- tick 驱动 ----
    def tick(self, times: int = 1):
        """手工推进世界一拍，复刻 __game_looping__ 里启动阶段的那几步。

        真正的循环还包含玩家、调度器、终端等步骤；命令方块相关的测试只需要
        世界 tick + 命令方块执行器，其余步骤省略可以保证结果确定。
        """
        for _ in range(times):
            self.sim.MinecraftWorld.__tick__()
            self.sim.CommandBlockRunner.__tick__()

    # ---- 命令方块 ----
    def place_command_block(self, pos, command: str, mode: str = "repeating", auto: bool = True,
                            delay: int = 0, facing: int = 1, conditional: bool = False):
        """在命令方块常加载区放置一个命令方块并写入命令。

        注意：执行器只扫描 Constants.COMMAND_BLOCK_LOAD_CHUNK（区块 100..105），
        也就是 x/z 在 1600~1695 之间的区域；放到别处的命令方块不会被执行。
        """
        from main_source.bedrock_edition.GameClass.block import BlockCommandComponent

        block_id = {
            "repeating": "minecraft:repeating_command_block",
            "impulse": "minecraft:command_block",
            "chain": "minecraft:chain_command_block",
        }[mode]
        dim = self.load_chunk(pos)
        permutation = self.sim.SimulatorModule.BlockPermutation(
            block_id, {"facing_direction": facing, "conditional_bit": conditional}
        )
        dim.set_block_permutation(list(pos), permutation)
        component = dim.get_block(list(pos)).get_component(BlockCommandComponent)
        component.Command = command
        component.Auto = auto
        component.TickDelay = delay
        return component

    def enable_command_blocks(self, pos=(1600, 100, 1600), radius: int = 2):
        """打开命令方块执行（否则 CommandBlockRunner 会因为 TestTime<=0 直接跳过）。"""
        dim = self.load_chunk(pos)
        manager = self.sim.DebugTerminal.DebugManager
        manager.set_testTime(1000)
        manager.set_testArea(dim, tuple(pos),
                             (pos[0] + radius, pos[1], pos[2] + radius))
        return manager

    def context(self, executor=None, pos=(0, 0, 0), rot=(0, 0), name="overworld"):
        return CommandContext(executor if executor is not None else "Server", self.dimension(name), list(pos), list(rot))

    # ---- 执行 ----
    def run(self, command: str, executor=None, pos=(0, 0, 0), rot=(0, 0), name="overworld"):
        """执行一条命令，返回原始返回值。

        注意：``CommandManager.run_command`` 的返回值可能是三种类型之一
        （``CommandResult`` / ``ParserResult`` / ``CompileError``），
        这是本项目的一个 API 不一致点，测试里用 :class:`Outcome` 统一看待。
        """
        return self.sim.CommandManager.run_command(self.context(executor, pos, rot, name), command, VERSION)

    def outcome(self, command: str, **kw) -> "Outcome":
        return Outcome(self.run(command, **kw))

    def run_ok(self, command: str, **kw):
        outcome = self.outcome(command, **kw)
        if not outcome.ok:
            raise AssertionError(f"命令本应成功：{command!r} -> [{outcome.kind}] {outcome.output!r}")
        return outcome.raw

    def run_fail(self, command: str, **kw):
        outcome = self.outcome(command, **kw)
        if outcome.ok:
            raise AssertionError(f"命令本应失败：{command!r} -> [{outcome.kind}] {outcome.output!r}")
        return outcome

    # ---- 读取世界 ----
    def block(self, pos, name="overworld"):
        return self.dimension(name).get_block(list(pos))

    def block_id(self, pos, name="overworld") -> str:
        return self.block(pos, name).Permutation.name

    def block_states(self, pos, name="overworld"):
        return self.block(pos, name).Permutation.states


class GameCase(unittest.TestCase):
    """每个用例一份干净的世界。"""

    def setUp(self):
        self.game = Game()

    # 常用缩写
    def run_ok(self, command, **kw):
        return self.game.run_ok(command, **kw)

    def run_fail(self, command, **kw):
        return self.game.run_fail(command, **kw)

    def block_id(self, pos, name="overworld"):
        return self.game.block_id(pos, name)
