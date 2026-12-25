# 测试套件

给 `Command_Simulator` 的回归测试。**只用标准库 `unittest`**，不需要 pip 装任何东西。

## 怎么跑

```bash
python unit_tests/run_tests.py                  # 全部（约 30 秒）
python unit_tests/run_tests.py -v               # 显示每个用例
python unit_tests/run_tests.py test_02_blocks   # 只跑一个/多个模块
python unit_tests/run_tests.py -k fill          # 只跑 id 含 "fill" 的用例
python unit_tests/run_tests.py -f               # 首个失败后停止
```

也可以先 `cd unit_tests`，再运行 `python run_tests.py`。
Windows 上如果 `python` 不在 PATH，用 `py unit_tests/run_tests.py`；Pydroid 里直接运行
`unit_tests/run_tests.py` 即可。
启动器会自动把工作目录切到工程根目录——`expand_pack/ExecuteChange/transform_core`
在导入时按相对路径读取 `package/MCBELab/res/blockstate.json`。

## 目录

| 文件 | 内容 |
|---|---|
| `_bootstrap.py` | 把工程根目录加入 `sys.path`，给原生扩展（brotli / leveldb / C_API）打桩 |
| `run_tests.py` | 测试启动器；会自动把工作目录切到工程根目录 |
| `support.py` | `Game`（无界面启动整个模拟器）与 `GameCase` 基类、临时目录、常用断言辅助 |
| `test_00_bootstrap.py` | 自检：能构造、玩家已生成、世界可读写、两个实例互不干扰 |
| `test_01_parser.py` | 解析器：token 类型、坐标三分、选择器拆分、错误与补全候选 |
| `test_02_blocks.py` | setblock / fill / clone 的语义（replace / keep / destroy、状态、越界） |
| `test_03_players.py` | tp / gamemode / give / clear / tag / effect |
| `test_04_scoreboard.py` | 记分板与选择器 |
| `test_05_commandblock.py` | 命令方块：重复 / 脉冲 / 链式 / 延时 / 游戏规则开关 |
| `test_06_nbt.py` | NBT 读写往返（小端/大端、gzip、SNBT） |
| `test_07_entities.py` | summon / kill / damage / testfor / testforblock |
| `test_08_structure.py` | mcstructure 编解码往返、状态保真、坏数据报错、BDX（brotli 可用时） |
| `test_09_compile.py` | 编译层三种返回类型、CompileError 的错误定位 |
| `test_10_math_vector.py` | `python_numpy` 定宽数值、`Vector3` / `Matrix4x4` / 旋转角 |
| `test_11_parser_core.py` | `Match_Base` 家族、`TokenCursor`、`ParserResult`、JSON 分词器 |
| `test_12_nbt_tags.py` | 每种 NBT 标签、SNBT、Builder、RootNBT 的二进制/文本/压缩入口 |
| `test_13_mcbelab.py` | 方块/物品 ID 归一、状态解析、方块实体 NBT、颜色、实体模板 |
| `test_14_world_types.py` | GameRule、Scoreboard、TimeManager、TickingArea、BiList、EntitySet |
| `test_15_containers_items.py` | Container、ItemStack、BlockPermutation、方块组件与 NBT |
| `test_16_loot.py` | 方块掉落（工具/附魔条件）、实体掉落表、表名归一 |
| `test_17_structures.py` | CommonStructure 容器语义，以及 18 种可往返结构编码器 |
| `test_18_utilities.py` | JSONC、Msgpack、SimplePNG |
| `test_19_command_qb.py` | 命令题库：拆行、判题上下文、默认题库每题标准答案 |
| `test_20_commands_extra.py` | execute / fill 模式 / clone 模式 / 天气 / 规则 / 附魔 / 经验 / rawtext / 常加载区 |
| `test_21_file_operations.py` | 文件读写、递归复制/移动、遍历、PathSandBox |
| `test_22_connections.py` | AES-128 FIPS-197 向量、JS challenge、QQ 分享页、在线 API 配置 |
| `test_23_mcbeworld_types.py` | 基岩存档基类型：物品/方块/方块实体 NBT、区块 LevelDB 键 |
| `test_24_extensions.py` | ExecuteChange 命令升级、Mccmdhl Reader/Translator/解析入口 |
| `test_25_debug_feedback.py` | 命令结果展平、TDS 二进制记录、测试区域、终端 `#testing` |
| `test_26_nbtedit.py` | NBTedit 的稀疏三维数组、方块状态解析、BDX 命令方块 NBT |
| `test_27_entity_dimension.py` | 实体生命/伤害/组件、玩家等级、方块读写、区块落盘 |

## 环境事实（写新测试时会用到）

1. **无界面启动**：不要调用 `__start_up__()`，它会 `LoopThread.start()` 起 tick 线程。
   测试里手工执行四步反序列化即可，见 `support.Game.__init__`。
2. **区块不会自动载入**：读/写方块前要 `game.load_chunk(pos)`，否则抛 `UnloadedChunksError`。
3. **命令方块只在区块 100~105**：执行器只扫描 `Constants.COMMAND_BLOCK_LOAD_CHUNK`，
   也就是 x/z 在 1600~1695 的区域；`support.place_command_block` 会顺手载入区块。
4. **y=100 附近默认是空气**，方块类测试统一在这一层做，避免被地形生成干扰。
5. **`/give` 先放快捷栏**（`player.HotBar`），放满才进 `player.Inventory`。
6. **临时目录不能用系统 TMPDIR**：本项目的维度会在世界目录下建 `dimension/...`，
   而沙箱/只读 TMPDIR 下会 `PermissionError`。`support.temp_dir()` 统一在工程的
   `.test_tmp/` 下建目录，跑完自动清理。

## 覆盖边界

已覆盖：命令解析/编译/执行、世界与方块、实体、记分板、命令方块、NBT、结构编解码、
数据表（MCBELab）、存档基类型、扩展包的纯逻辑、文件/编码/加密工具。

未覆盖（需要真实 GUI、原生 leveldb 或外部网络）：

* `main_source/main_window/` 的 Tk 界面（`commandQB` 的纯逻辑已单独测）；
* `package/tk_tool.py`；
* `package/MCBEWorld/world.py`（需要 leveldb 原生扩展）；
* `structure_file/MCStructureManageCache/`（是待复制进 `package/` 的缓存副本，当前导入路径不可用）；
* `C_extension/`（vendored 第三方 C 扩展）与 `expand_pack/*/main.py` 的 Tk 入口。

## 已标记的缺陷（`@unittest.expectedFailure`）

修好后这些用例会变成 **unexpected success**：测试仍然是绿的，但会提示去掉装饰器。
当前没有 expected failure。

## 写新测试的套路

```python
from support import GameCase

class MyTest(GameCase):
    def test_something(self):
        self.game.load_chunk((0, 0))
        self.run_ok("setblock 2 100 2 stone")
        self.assertEqual(self.block_id((2, 100, 2)), "minecraft:stone")
```

* `self.run_ok(cmd)` / `self.run_fail(cmd)`：断言命令成功/失败（自动兼容
  `CommandResult` / `ParserResult` / `CompileError` 三种返回类型）。
* `self.game.outcome(cmd)`：想自己看是哪种失败时用。
* 断言尽量落在**世界状态**（方块、背包、分数、实体位置）上，而不是回复文本，
  这样以后做 i18n 时测试不会大面积变红。
* 纯数据层测试可以直接构造对象，不必启动 `Game`；需要 `ItemStack` /
  `BlockPermutation` 时记得用 `game.sim.SimulatorModule.ItemStack`（它们是
  `bind_context` 生成的类）。
