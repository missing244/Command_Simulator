# 世界存储与方块模型（Dimension / Block / 公共容器）

> 所属：`main_source/bedrock_edition/GameClass/`；文档范围：`dimension.py`（1253 行）、`block.py`（261 行）、`sundries_type.py`（141 行），并参考 `__init__.py`、`thread.py`、`constants.py` 及命令层调用点。
>
> 相关文档：[模拟器与线程](simulator.md)、[实体与物品](entity_item.md)、[命令核心](command_core.md)、[命令实现](commands.md)、[常量与数值](support.md)、[MCBELab](../package/MCBELab.md)、[python_nbt](../package/python_nbt.md)、[MCStructureManage](../package/MCStructureManage.md)。

## 1. 功能概述

这三个模块构成模拟器的“世界数据层”：`dimension.py` 管理每个维度的区块、调色板、时间、常加载区域与 SQLite 持久化；`block.py` 定义方块、方块置换（BlockPermutation）与方块实体组件；`sundries_type.py` 提供通用的容器、区块坐标迭代器和上下文绑定装饰器。命令层（`/setblock`、`/fill`、`/clone`、`/summon`、`/tp`、`/locate`、`/tickingarea`、`/time` 等）最终都落到这里的接口上。

### 1.1 主要职责

- **维度生命周期**：为 `overworld`、`nether`、`the_end` 各建一个 `Dimension`，保存/读取磁盘数据。
- **区块加载与卸载**：按玩家范围、常加载区域和命令方块常加载区块，决定每个 tick 哪些区块在内存中；不在内存中的实体暂存到延迟写入队列。
- **区块存储**：每个维度一个 `chunks.db`（SQLite），以 `(x, z)` 为键保存压缩后的方块下标数组、方块实体 NBT 流、实体 NBT 流。
- **调色板与方块置换**：`Dimension.Permutations`（`BiList`）维护“方块 + 状态”到 `array("H")` 下标的映射；区块只存下标。
- **方块与方块实体**：`Block` 通过 `BlockPermutation` 表示类型与状态，并可按方块 ID 自动挂载库存/命令方块组件。
- **实体登记**：维护 `EntityCache`（内存中区块内的实体）与 `UnloadChunkEntityCache`（目标区块未加载、待写盘的实体），提供生成与传送。
- **辅助能力**：`TimeManager`（仅主世界）、`TickingAreaManager`（每维度最多 10 个）、`Container`（槽位物品）、`iter_pos`（区块范围遍历）、`bind_context`（给类注入运行时上下文）。

### 1.2 依赖关系

- 依赖 `thread.py`：`MinecraftSimulator`（上下文入口）、`SimulatorModule`（绑定上下文的 `BlockPermutation`/`Entity`/`ItemStack`）、`DimensionManager`（保存所有维度）。详见 [simulator.md](simulator.md)。
- 依赖 `constants.py`：`DIMENSION_INFO`（高度、时间开关、坐标缩放）、`BIOME`、`STRUCTURE`、`COMMAND_BLOCK_LOAD_CHUNK`（`(100..105, 100..105)`，共 36 个区块）。详见 [support.md](support.md)。
- 依赖 `package.MCBELab`：`TransforBlock`、`UpgradeBlock`、`GenerateBlockEntityNBT` 等；依赖 `package.python_nbt` 读写 NBT。
- 与 `entity.py` 双向依赖：`Dimension.spawn_entity`/`teleport_entity` 在方法内延迟导入 `entity` 的组件类；`entity.py` 反过来通过 `Dimension.__get_chunk__`、`EntityCache`、`UnloadChunkEntityCache` 维护实体登记。实体物理与组件见 [entity_item.md](entity_item.md)。
- 被命令层调用：`CommandClass/sub_compiler_*.py`（方块读写、fill/clone、传送、tickingarea、time 等）；命令层见 [command_core.md](command_core.md) 与 [commands.md](commands.md)。
- 被 `thread.py` 的结构放置/读取逻辑直接访问 `Chunk` 与私有方法（`thread.py:776-814`）。结构格式见 [MCStructureManage](../package/MCStructureManage.md)。

`GameClass/__init__.py` 只导出 `nbt`、`MCBELab`、`jsonc`、`MinecraftSimulator`，**不导出** `Dimension`、`Block`、`Container` 等类，导入时需写子模块路径（见 §4.1）。

### 1.3 典型调用链

```
命令 /setblock
  → context.dimension.set_block_permutation(pos, BlockPermutation)
  → Chunk.BlockIndex[__get_index__(x, y, z)] = Permutations.append(permutation)
  → 下次区块卸载/tick 写盘时 Chunk.to_bytes() → chunks.db

命令 /fill、/clone
  → Dimension.fill_blocks(...) / clone_blocks(...)
  → BlockIndex 批量改下标 + 处理方块实体组件

tick（MinecraftSimulator.__game_looping__ → __tick__，thread.py:1317-1328 / 1400-1412）
  → DimensionManager.__tick__ → 每个 Dimension.__tick__
  → 加载新区块、tick 区块内实体、保存离开范围的区块、推进时间

退出（MinecraftSimulator.__ending__，thread.py:1383-1398）
  → DimensionManager.serialization → Dimension.serialization
  → 写 DataSave.nbt（调色板/时间/常加载区域）+ 保存全部已加载区块
```

## 2. 代码结构

### 2.1 文件与类目录

```
main_source/bedrock_edition/GameClass/
├── __init__.py                 仅导出 nbt、MCBELab、jsonc、MinecraftSimulator
├── dimension.py
│   ├── Chunk_DB_*、DefaultBlockPalette、世界地形模板数组（模块级常量）
│   ├── UnloadedChunksError / IllegalPositionError / RegionOverlapError / SummonFalidError
│   ├── Area                    常加载区域的 TypedDict 形状
│   ├── ChunkDataBase           单维度 chunks.db 访问层
│   ├── BiList                  保序 + 反查下标的双向列表（调色板）
│   ├── EntitySet               按哈希索引的实体集合
│   ├── TimeManager             游戏时间
│   ├── TickingAreaManager      常加载区域
│   ├── Chunk                   内存区块（方块下标 + 方块实体 + 实体）
│   └── Dimension               维度门面
├── block.py
│   ├── ContainerNBT_ID / CommandBlockID
│   ├── BlockComponent、BlockInventoryComponent、BlockCommandComponent
│   ├── Block
│   └── BlockPermutation
└── sundries_type.py
    ├── bind_context
    ├── iter_pos
    └── Container
```

### 2.2 分层与数据流

- **持久层**：`ChunkDataBase` 是唯一直接访问 SQLite 的类；`Dimension.serialization/deserialization` 额外读写 `DataSave.nbt`。
- **内存层**：`Dimension.__Chunks` 是 `dict[(chunk_x, chunk_z), Chunk]`；`Chunk.BlockIndex` 是 `array("H")` 调色板下标数组。
- **表示层**：命令层只拿 `Dimension` 的公开方法；`Block` 是“坐标 + 调色板项 + 组件”的视图，方块数据本体在 `Chunk.BlockIndex` 中。
- **实体层**：区块内的实体存于 `Chunk.Entities`（`EntitySet`）；`Dimension.EntityCache` 汇总全部已加载区块的实体；`Dimension.UnloadChunkEntityCache` 存放“目标区块不在内存中、等下一个 tick 写入数据库”的实体。
- **上下文层**：`SimulatorModule` 用 `bind_context` 生成绑定当前模拟器的 `BlockPermutation`/`Entity`/`Player`/`ItemStack` 子类；世界存储内部创建这些对象时必须使用绑定后的类。

### 2.3 磁盘布局与存储格式

存档目录（非挑战模式）：

```
<WorldPath>/
├── dimension/
│   ├── overworld/
│   │   ├── chunks.db       区块数据库（首次访问时创建）
│   │   └── DataSave.nbt    调色板 / 时间 / 常加载区域（退出时写入）
│   ├── nether/…
│   └── the_end/…
├── world.json、scoreboard.nbt、playerdata.nbt 等（由 thread/world 模块管理）
```

挑战模式（`MinecraftSimulator(..., challenge=True)`）下 `Dimension.DB_Path` 为字符串 `":memory:"`，`ChunkDataBase` 使用内存数据库；`Dimension.serialization/deserialization` 直接返回，不读写磁盘（`dimension.py:615-616, 1215, 1232`）。

#### chunks.db 表结构

建表语句在 `dimension.py:10-20`；当前代码只使用语句常量 `Chunk_DB_*`（`dimension.py:21-25`），**没有任何语句读写 `version` 列**。

| 列 | 类型 | 写入内容 | 说明 |
| --- | --- | --- | --- |
| `x` | INT | 区块坐标 x | 与 z 组成主键 |
| `z` | INT | 区块坐标 z | — |
| `version` | TINYINT | 不写入 | `DEFAULT 1`；读取语句不选择该列，供未来迁移预留 |
| `block_index` | BLOB | `zlib.compress(BlockIndex.tobytes())` | `array("H")` 的原始字节（本机字节序，常见平台为小端），长度为 `16×16×Height` 个元素 |
| `block_entities` | BLOB | `zlib.compress(多个 Block.serialization() 的 NBT 顺序拼接)` | 只保存带组件/被登记过的方块实体 |
| `entities` | BLOB | `zlib.compress(多个 Entity.serialization() 的 NBT 顺序拼接)` | **不含玩家**；每条是完整实体 NBT |

说明：

- 源码注释写 `block_index` “固定 768 字节”（`dimension.py:15`），但实际是先序列化再 zlib 压缩，且原始长度取决于维度高度：主世界 `16×16×384` 个 `uint16` ≈ 196608 字节，下界 32768 字节，末地 65536 字节。存储 BLOB 长度因压缩率而变化。
- NBT 拼接流用 `nbt.write_to_nbt_file(io, tag)` 默认参数写入：`zip_mode='none'`、`byteorder='little'`、`root_name=''`；外层再整体 zlib 压缩。读取时循环 `nbt.read_from_nbt_file(io).get_tag()` 直到流结束（`dimension.py:570-592, 598-607`）。
- SQLite 写入使用 `REPLACE INTO`（`dimension.py:22`），`save_chunk` 会整行覆盖；`save_chunk_entity` 用 `UPDATE chunks SET entities=?` 只改实体列。

#### DataSave.nbt（gzip 压缩）

`Dimension.serialization` 写入（`dimension.py:1214-1229`）：

| 键 | NBT 类型 | 内容 |
| --- | --- | --- |
| `BlockPalette` | List[Compound] | 按 `Dimension.Permutations` 顺序保存每个 `BlockPermutation.serialization()` |
| `Clock` | Compound | 仅 `Timer` 非空的维度（主世界）写入；含 `CurrentTime`（Int） |
| `TickingArea` | String | `json.dumps(TickingArea.serialization())` 的 JSON 文本 |

`BlockPalette` 的顺序就是区块 `block_index` 的含义；读档时 `deserialization` 先 `Permutations.clear()` 再按列表顺序重建（`dimension.py:1239-1243`）。

### 2.4 维度生命周期

1. 创建：`DimensionManager.__init__` 遍历 `Constants.DIMENSION_INFO` 的三个键，逐个调用 `Dimension(main_thread, id)`（`thread.py:600-606`）。`Dimension.__init__` 设置 `DB_Path`、高度、空实体表、调色板（默认 44 项，下标 0 为空气）、`Timer`（仅主世界），并创建 `ChunkDataBase`；数据库文件在第一次区块读写时才懒加载（`dimension.py:184-196`）。
2. 启动读档：`MinecraftSimulator.__start_up__`（`thread.py:1370-1381`）依次调用 `GameSource.deserialization()`、`MinecraftWorld.deserialization()`、`DimensionManager.deserialization()`（`thread.py:1376`），读取每个维度的 `DataSave.nbt`；挑战模式跳过。可用 `__start_up__(load_player=..., loop_thread=False)` 只加载、不启动线程。
3. 运行：每个 tick 由 `MinecraftSimulator.__tick__()` 调用 `DimensionManager.__tick__`（`thread.py:1319`），再驱动 `Dimension.__tick__`（`thread.py:611-613`）；命令直接修改内存中的区块/实体/调色板；区块在离开加载范围或被显式卸载时写 SQLite。
4. 退出：`MinecraftSimulator.__ending__`（`thread.py:1383-1398`）在线程已启动且非挑战模式时直接写 `levelname.txt` 并调用 `MinecraftWorld.serialization()`、`DimensionManager.serialization()`（`thread.py:1391-1396`），由 `DimensionManager.serialization` 逐维度写 `DataSave.nbt`、保存所有在内存中的区块、`commit()` 并 `close()` 数据库（`dimension.py:1224-1229`）。若线程从未启动（`__start_up__(loop_thread=False)`）或处于 challenge 模式，`__ending__` 只置结束标志、不会触发这里。
5. 属性不可变：`Dimension.__setattr__` 在属性已存在时一律抛 `RuntimeError`（`dimension.py:634-636`），`Timer`、`Permutations`、`TickingArea` 等对象只能通过其自身方法修改，不能整体替换。

### 2.5 区块加载、卸载与 tick 机制

`Dimension.__tick__`（`dimension.py:716-749`）每个 tick 的顺序：

1. 把上一拍积压的 `UnloadChunkEntityCache` 通过 `ChunkDataBase.add_chunk_entity` 写入数据库并清空。
2. 计算本拍需要加载的区块集合 `compute_load_chunk`：
   - 对每个 `MainThread.OnlinePlayer` 中属于本维度的玩家：以玩家所在区块为中心，在 `SimulatorDistance` 半径内按曼哈顿距离筛选（`dimension.py:725-732`）。
   - 所有 `TickingArea` 矩形范围内的区块（`dimension.py:734-736`；不检查 `Preload`）。
   - 若为 `overworld`，加入 `Constants.COMMAND_BLOCK_LOAD_CHUNK` 的 36 个区块（`dimension.py:738`）。
3. 对集合内区块调用 `__load_chunk__`：先查内存；命令方块常加载区块直接构造**全空气**的 `Chunk(empty_chunk=True)`，不读数据库；普通区块从 `chunks.db` 读取，缺失则用默认地形 `Chunk(self)` 生成（`dimension.py:647-664`）。读出的实体按 `EntityCache` 去重后追加进 `EntityCache`。
4. 对集合内每个区块中的实体逐个 `__tick__()`（`dimension.py:741-743`）。
5. 把 `__Chunks` 中但不在本拍集合内的区块保存并移出内存（`__save_chunk__`，`dimension.py:666-676, 744-745`），最后 `commit()`。
6. 若 `GameRule.dodaylightcycle` 为真、`Timer` 存在且未暂停，则 `Timer.CurrentTime += 1`（`dimension.py:748-749`）。下界/末地 `Timer` 为 `None`。

保存/卸载时：`Chunk.to_bytes()` 把区块实体一并写进 `entities` 列；随后遍历区块实体，从 `EntityCache` 移除并置 `IsValid = False`，再从 `__Chunks` 删除（`dimension.py:672-676`）。`__unload_all_chunk__`（`dimension.py:684-714`）是批量版本：先冲刷未加载实体队列，普通区块保存、命令方块区块直接丢弃，清空所有区块与实体引用，最后清空 `EntityCache` 并返回卸载区块数。

实体登记不变量（`entity.py:80-98` 与 `dimension.py:1096-1102, 1201-1207`）：

- `EntityCache` 与 `UnloadChunkEntityCache` 互斥；实体要么在某个已加载区块的 `Entities` 且在 `EntityCache`，要么只在 `UnloadChunkEntityCache`。
- 玩家不通过这些容器登记：`teleport_entity` 遇到 `Player` 时只设置 `Dimension` 并返回（`dimension.py:1197-1199`），`ChunkDataBase.add_chunk_entity` 也明确拒绝 `Player`（`dimension.py:245`）。
- `is_chunk_active(pos)` 的实际语义是“区块是否在内存里”：内部只调用 `__get_chunk__`，异常则返回 `False`（`dimension.py:752-755`），不检查区块是否在本拍加载集合中，也不检查 y。

## 3. 核心对象与属性

### 3.1 异常与 Area 形状

| 名称 | 类型 | 触发场景（代码位置） |
| --- | --- | --- |
| `UnloadedChunksError` | Exception | `get_block`/`get_block_permutation`/`set_block_permutation`/`fill_blocks`/`clone_blocks`/`get_surface_block` 访问未在内存的区块（`dimension.py:644, 824, 830, 853, 967, 1015, 1018`） |
| `IllegalPositionError` | Exception | y 不在 `[HeightMin, HeightMax)`（`dimension.py:825, 831, 854, 962-963, 1005-1008`） |
| `RegionOverlapError` | Exception | `clone_blocks` 源区域与目标区域重叠且 `clone_mode != "force"`（`dimension.py:1010-1012`） |
| `SummonFalidError` | Exception | `spawn_entity` 在和平模式（`Difficulty == 0`）召唤带 `monster` 类型家族的实体（`dimension.py:1092-1094`） |

`Area` 是 `TypedDict`，字段为 `AreaType: Literal["square", "circle"]`、`StartPos: List[int]`、`EndPos: List[int]`（`dimension.py:169-172`）。运行时字典实际还包含 `Preload: bool`（见 `TickingAreaManager`）。

### 3.2 ChunkDataBase

构造：`ChunkDataBase(main_thread: MinecraftSimulator, dimension: Dimension, path: str)`（`dimension.py:177`），由 `Dimension.__init__` 创建，一般不直接使用。

| 私有属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `__loaded` | bool | `False` | 数据库是否已打开并建表 |
| `__path` | str 或 Path | 构造参数 | `":memory:"` 或维度目录 |
| `__dimension` | Dimension | 构造参数 | 读取区块时用于构造 `Chunk` |
| `__chunkDB` | sqlite3.Connection 或 None | `None` | 延迟创建的连接 |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `lazy_load` | `lazy_load()` | None | 首次调用时打开 `path / "chunks.db"` 或内存库并执行建表语句（`dimension.py:184-196`） |
| `close` | `close()` | None | 关闭连接；不会把 `__loaded` 改回 `False`（`dimension.py:198-199`） |
| `commit` | `commit()` | None | 提交当前事务；未打开连接时静默返回（`dimension.py:201-202`） |
| `get_chunk` | `get_chunk(pos: Tuple[int, int])` | Optional[`Chunk`] | 按区块坐标读一行，转换成 `Chunk`；无行返回 `None`（`dimension.py:205-209`） |
| `get_chunk_entity` | `get_chunk_entity(pos: Tuple[int, int])` | bytes | 只读实体列并 zlib 解压；无行时**实际返回 `b""`**（与 docstring 的 `None` 不一致，见 §5）（`dimension.py:211-220`） |
| `save_chunk` | `save_chunk(pos, chunk, auto_save=True)` | None | 整行 `REPLACE`；`auto_save` 决定是否立即 commit（`dimension.py:223-227`） |
| `save_chunk_entity` | `save_chunk_entity(pos, data: bytes, auto_save=True)` | None | 压缩 `data` 后 `UPDATE entities`；若该区块还没有行，先用默认地形 `Chunk(self.__dimension)` 建行（`dimension.py:229-237`） |
| `add_chunk_entity` | `add_chunk_entity(*entities)` | None | 校验每个对象是 `Entity` 且不是 `Player`；按 `floor(Pos/16)` 定位区块，把实体 NBT 追加到该区块已有的实体流末尾，最后统一 commit（`dimension.py:240-254`） |

### 3.3 BiList

`BiList(Generic[T])` 同时维护顺序列表和“对象 → 下标”字典，所有插入/删除会重排后续下标。主要用作 `Dimension.Permutations` 与命令层的调色板下标映射。

| 内部属性 | 含义 |
| --- | --- |
| `__forward: List[T]` | 顺序存储 |
| `__backward: Dict[T, int]` | 对象到首个下标的反查 |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__init__` | `__init__(iterable=())` | BiList | 以 `extend` 方式初始化，重复对象只保留一个 |
| `append` | `append(value: T)` | int | 已存在则返回原下标；否则追加并返回新下标（`dimension.py:318-323`） |
| `extend` / `insert` | `extend(iterable)` / `insert(index, value)` | None | 重复值：`extend` 跳过，`insert` 抛 `ValueError` |
| `pop` / `remove` | `pop(index)` / `remove(value)` | T / None | 删除后重排 `__backward` 下标 |
| `__getitem__` / `__setitem__` / `__delitem__` | — | 视操作 | 读支持“整数下标或对象值”；写只接受整数下标且不允许重复对象；删除支持下标或值 |
| `__contains__` | — | bool | 基于 `__backward` 判断对象是否在表中 |
| `copy` / `clear` / `__len__` / `__iter__` / `__reversed__` | — | — | 列表式操作；`copy` 返回新建 `BiList` |

注意：不支持切片（`__getitem__` 只认 `int` 或按值查表），`__setitem__` 不检查负下标（`key >= len` 判断对负数无效）；调色板下标来自 `array("H")`，应始终用非负整数访问。

### 3.4 EntitySet

基于 `dict[Entity, None]` 的保序集合，用于 `Chunk.Entities`、`Dimension.EntityCache`、`Dimension.UnloadChunkEntityCache`。与列表相比，`in`、`discard`、`remove` 为 O(1)（`dimension.py:355-404`）。

| 属性/方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| 内部 `__data` | `Dict[Entity, None]` | — | 插入顺序即迭代顺序 |
| `append` / `extend` | `append(entity)` / `extend(iterable)` | None | 重复对象忽略 |
| `discard` / `remove` | `discard(entity)` / `remove(entity)` | None / None | `remove` 对不存在对象抛 `ValueError` |
| `copy` | `copy()` | **List** | 返回 `list(self.__data)`，不是 `EntitySet`；用于遍历前快照（`dimension.py:390-391`） |
| `__contains__` / `__len__` / `__iter__` / `__reversed__` / `clear` | — | — | 集合/列表式接口；没有 `pop`、`__getitem__` |

### 3.5 TimeManager

仅主世界的 `Dimension.Timer` 非空（`Constants.DIMENSION_INFO["overworld"]["Time"] is True`）。负责 `/time` 的“世界总刻数 / 当天时刻”。

| 属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `CurrentTime` | `np.int32` | `0` | 总刻数；`serialization` 只保存该值 |
| `Paused` | bool | `False` | 暂停后 `__tick__` 不再自增；**不持久化** |
| `__TimeOfDay`（私有） | dict | `{"day":1000, "noon":6000, "sunset":12000, "night":13000, "midnight":18000, "sunrise":23000}` | 时间标记表（`dimension.py:410`） |

| 方法/属性 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `TicksPerDay` / `TicksPerSecond` | property | `np.int32`（24000 / 20） | 常量属性 |
| `get_day` | `get_day()` | `np.int32`（可用 `int()` 转） | `CurrentTime // 24000` |
| `get_time_of_day` | `get_time_of_day()` | `np.int32`（可用 `int()` 转） | `CurrentTime % 24000` |
| `set_time` | `set_time(v: int)` | None | 直接设为总刻数，内部转 `np.int32` |
| `set_time_of_day` | `set_time_of_day(v: str)` | None | `v` 必须直接是上表标记名；若差值 ≤ 0 会再加一整天（即跳到下一次该时刻），`v` 不存在抛 `KeyError`（`dimension.py:430-436`） |
| `resolve_time_marker` | `resolve_time_marker(marker: str)` | Optional[int] | 允许带 `minecraft:` 前缀，取最后一个冒号后的名字查表；不认识返回 `None`（`dimension.py:438-443`） |
| `serialization` | `serialization()` | `TAG_Compound` | 仅包含 `CurrentTime`（Int） |
| `deserialization` | `deserialization(data: TAG_Compound)` | `TimeManager` | 读取 `CurrentTime`，缺失按 0 处理 |

### 3.6 TickingAreaManager

每个 `Dimension` 一个（`Dimension.TickingArea`）；下标存储的是**区块坐标**（对世界坐标整除 16），y 分量在创建时被忽略。

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `__area` | `Dict[str, Area]` | 标识符到区域字典；区域字典包含 `AreaType`、`StartPos`、`EndPos`、`Preload` |
| `AreaCount` | property(int) | 当前区域数 |
| `MaxAreaCount` | property(int) | 固定 10 |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `create_square` | `create_square(identifier, start_pos, end_pos, preload=False)` | bool | 满 10 个返回 `False`；坐标列表长度 < 3 抛 `ValueError`；只取 `[0], [2]` 整除 16 存为区块坐标；同名标识符会覆盖旧值（`dimension.py:473-481`） |
| `create_circle` | `create_circle(identifier, start_pos, radius, preload=False)` | bool | 半径须在 1~4，否则 `ValueError`；**实际存的是矩形**：x 方向 `[cx-r, cx+1+r]`、z 方向同理（`dimension.py:483-490`） |
| `has_tickingarea` / `has_capacity` | `has_tickingarea(identifier)` / `has_capacity()` | bool | 数量判断为 `AreaCount < 10` |
| `remove_tickingarea` / `remove_all` | — | bool / None | 删除指定项或全部清空 |
| `__iter__` | — | 迭代器 | 产出 `(identifier, area_dict)`，供命令层与 tick 遍历（`dimension.py:461-462`） |
| `serialization` | `serialization()` | `Dict[str, Area]` | 深拷贝内部字典 |
| `deserialization` | `@classmethod deserialization(cls, data)` | 新 `TickingAreaManager` | 校验 `AreaType`、`StartPos`/`EndPos` 长度与整型、`Preload` 为布尔后重建；返回的是**新对象**（`dimension.py:510-529`） |

### 3.7 Chunk

| 属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `__dimension`（私有） | Dimension | 构造参数 | 提供高度和调色板 |
| `BlockIndex` | `array("H")` | 见下 | 每个方块位置一个调色板下标 |
| `Entities` | EntitySet | 空 | 区块内实体 |
| `BlockEntities` | `Dict[int, Block]` | `{}` | 以“方块位置下标”为键的方块实体视图 |

构造：`Chunk(dimension: Dimension, empty_chunk: bool=False)`（`dimension.py:540`）。

- `empty_chunk=True`：先构造只含一个 0 的数组，再整体乘以 `16×16×Height`，得到全 0 数组（全空气）；用于命令方块常加载区块。
- `empty_chunk=False`：按维度和世界类型加载预置地形模板：主世界由 `MinecraftWorld.WorldType` 选 `InfinityWorldArray` 或 `FlatWorldArray`，下界用 `NetherArray`，末地用 `TheEndArray`（`dimension.py:547-559`，模板数组见 `dimension.py:72-75`）。

坐标与下标（`dimension.py:561-563`）：

```
chunk_pos = (floor(world_x / 16), floor(world_z / 16))      # 调用方负责
local_x = int(x) % 16
local_y = int(y) - HeightMin
local_z = int(z) % 16
index = (local_x * Height + local_y) * 16 + local_z
```

| 维度 | HeightMin | HeightMax | Height | BlockIndex 元素数（16×16×Height） |
| --- | --- | --- | --- | --- |
| `overworld` | -64 | 320 | 384 | 98304 |
| `nether` | 0 | 128 | 128 | 32768 |
| `the_end` | 0 | 256 | 256 | 65536 |

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__get_index__` | `__get_index__(x, y, z)` | int | 按上式算下标；`int()` 截断而不是 `floor`，外部应传整数坐标（`dimension.py:561-563`） |
| `from_bytes` | `from_bytes(data: Tuple[bytes, bytes, bytes])` | `Chunk` | 解压 `block_index` 填 `BlockIndex`；顺序读取方块实体 NBT 流并用坐标反推下标（同时用当前调色板解析 `Permutation`）；再反序列化实体加入 `Entities`。NBT 解析异常会被 `except: break` 静默中止（见 §5） |
| `to_bytes` | `to_bytes()` | `Tuple[bytes, bytes, bytes]` | 分别压缩 `BlockIndex.tobytes()`、所有 `BlockEntities` 的 NBT 拼接、所有 `Entities` 的 NBT 拼接 |

### 3.8 Dimension

构造：`Dimension(main_thread: MinecraftSimulator, id: Constants.DimensionID)`；`id` 必须存在于 `Constants.DIMENSION_INFO`，否则抛 `ValueError`。通常通过 `game.DimensionManager.get_dimension("overworld")` 获取。

#### 属性

| 属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `DB_Path` | Path 或 `":memory:"` | 挑战模式为 `":memory:"` | 非挑战模式为 `WorldPath / "dimension" / id` |
| `Identifier` | str | `id` | `"overworld"` / `"nether"` / `"the_end"` |
| `MainThread` | MinecraftSimulator | 构造参数 | 访问玩家、世界规则、游戏资源 |
| `HeightMin` / `HeightMax` / `Height` | int | 来自 `DIMENSION_INFO` | 见 §3.7 高度表 |
| `EntityCache` | EntitySet | 空 | 所有已加载区块中的实体 |
| `UnloadChunkEntityCache` | EntitySet | 空 | 目标区块未加载、待写入数据库的实体 |
| `TickingArea` | TickingAreaManager | 新建 | 常加载区域 |
| `Permutations` | `BiList[BlockPermutation]` | 默认 44 项 | 调色板；下标 0 为空气 |
| `Timer` | Optional[TimeManager] | 主世界为实例，其余为 `None` | 时间管理 |
| `__Chunks`（私有） | `Dict[Tuple[int,int], Chunk]` | `{}` | 内存区块表 |
| `__DataBase`（私有） | ChunkDataBase | 新建 | 数据库访问 |

#### 公开方法

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `get_block` | `get_block(pos: Sequence[int])` | Block | 先取区块（未加载抛 `UnloadedChunksError`），再检查 y 范围（越界抛 `IllegalPositionError`）；命中 `BlockEntities` 直接返回缓存对象，否则新建 `Block` 并设置坐标/维度/调色板项；带组件的方块会登记进 `BlockEntities`（`dimension.py:829-841`） |
| `get_block_permutation` | `get_block_permutation(pos)` | BlockPermutation | 同上校验，返回 `Permutations[BlockIndex[index]]`；返回的是共享的不可变置换对象（`dimension.py:823-827`） |
| `set_block_permutation` | `set_block_permutation(pos, block: BlockPermutation)` | 无（注解为 BlockPermutation，实际没有 return） | 把 `Permutations.append(block)` 的下标写入 `BlockIndex`；同步/重建命中的方块实体缓存；命令方块若还没有方块实体会立即补建（`dimension.py:852-870`，见 §5） |
| `fill_blocks` | `fill_blocks(start_pos, end_pos, block, fill_options="replace", replace_condition=None)` | `(int, List[Entity])` | 见下；返回改变计数和 `destroy` 模式生成的掉落物实体列表 |
| `clone_blocks` | `clone_blocks(start_pos, end_pos, clone_pos, mask_mode="replace", clone_mode="normal", block_test=None)` | int | 见下；返回复制的方块数 |
| `spawn_entity` | `spawn_entity(id, pos, rotation, spawn_event=None, register_in_world=True, register_in_unload_chunk=False)` | Entity | 构造实体并写入坐标/朝向/维度；按 `register_in_world`/`register_in_unload_chunk` 登记；和平模式召唤怪物抛 `SummonFalidError`（`dimension.py:1079-1104`） |
| `teleport_entity` | `teleport_entity(entity, pos, dimension=None, rotation=None, check_blocks=False, keep_velocity=False)` | bool | 跨维度/同维度传送，维护实体登记；`entity.IsValid` 为 `False` 时返回 `False`，成功返回 `True`（`dimension.py:1106-1211`）；类型/长度错误抛 `TypeError`/`ValueError` |
| `get_surface_block` | `get_surface_block(pos: Tuple[int, int], max_y=100000)` | Optional[Block] | 参数是 `(x, z)`；先把 `max_y` 夹在 `[HeightMin, HeightMax-1]`，再向下逐格找第一个非空气方块（含 `HeightMin` 那一格），找不到返回 `None`；区块未加载抛 `UnloadedChunksError`（`dimension.py:843-850`） |
| `get_closest_biome` | `get_closest_biome(pos, biome)` | Optional[Tuple[int,int]] | 伪随机搜索，返回命中的区块中心 `(cx*16+8, cz*16+8)`，最多搜索 256 个区块切比雪夫半径（`dimension.py:757-788`）；`biome` 不存在或不属于该维度返回 `None` |
| `get_closest_structure` | `get_closest_structure(pos, structure)` | Optional[Tuple[int,int]] | 同上，使用 `Constants.STRUCTURE`；不受世界种子影响（`dimension.py:790-821`） |
| `is_chunk_active` | `is_chunk_active(pos)` | bool | 区块是否在内存；捕获所有异常返回 `False`（`dimension.py:752-755`） |
| `serialization` | `serialization()` | None | 挑战模式直接返回；否则写 `DataSave.nbt`、保存全部在内存区块、`commit()` 并 `close()` 数据库（`dimension.py:1214-1229`） |
| `deserialization` | `deserialization()` | Dimension | 挑战模式或无文件时返回 `self`；读取调色板、时间（读取 `TickingArea` 的结果被丢弃，见 §5），失败打印异常并保留默认数据（`dimension.py:1231-1247`） |

#### 内部/半公开方法

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__get_chunk__` | `__get_chunk__(pos, vector3=True)` | `vector3=True` 时把世界坐标转区块坐标；只查内存，未加载抛 `UnloadedChunksError`（`dimension.py:641-645`）；命令方块扫描、结构读写等内部代码直接调用 |
| `__load_chunk__` | `__load_chunk__(chunk_pos: Tuple[int, int])` | **参数是区块坐标**；由 `__tick__` 调用，测试/调试代码也可调用（`dimension.py:647-664`） |
| `__save_chunk__` | `__save_chunk__(pos, auto_save=True)` | 保存并卸载单个内存区块；命令方块常加载区块不保存（`dimension.py:666-676`） |
| `__unload_all_chunk__` | `__unload_all_chunk__()` | 卸载全部区块并释放实体引用，返回卸载数量（`dimension.py:684-714`） |
| `__reload_CB_chunk__` | `__reload_CB_chunk__()` | 仅主世界：把命令方块常加载区块重建为全空气区块（`dimension.py:679-682`） |
| `__tick__` | `__tick__()` | 单维度 tick，见 §2.5（`dimension.py:716-749`） |

#### 调色板（`Dimension.Permutations`）

- 初始内容：`DefaultBlockPalette`（`dimension.py:27-71`）转换而来的 44 个 `BlockPermutation`，顺序固定，下标 0 是空气。
- 追加去重：`BiList.append` 对相等置换返回已有下标；`set_block_permutation`、`fill_blocks`、`clone_blocks` 及命令层都会调用它。
- 序列化：`Dimension.serialization` 按当前顺序写 `BlockPalette`；`Dimension.deserialization` 清空后按文件顺序重建。
- 下标是 `array("H")`（无符号短整型），所以理论容量 65536 个不同置换；超过后写入会抛 `OverflowError`。
- `fill_blocks` 的 `keep`/`hollow` 模式依赖“调色板下标 0 是空气”这一约定（`dimension.py:891-896, 917-918`），不要手工破坏调色板顺序。

#### `fill_blocks` 模式

坐标先取 `floor`，各轴 `start > end` 时交换；起始/结束 y 必须合法，否则 `IllegalPositionError`；用 `iter_pos` 预检涉及的每个区块都在内存中，否则 `UnloadedChunksError`（`dimension.py:955-967`）。

| `fill_options` | 行为 |
| --- | --- |
| `"replace"`（默认） | 范围内所有方块替换为目标方块；已是目标置换的不计数 |
| `"keep"` | 仅当下标为 0（空气）时写入（`dimension.py:891-896`） |
| `"outline"` | 只替换边界（严格在 start/end 内部的位置不动） |
| `"hollow"` | 边界替换为目标方块，内部清为下标 0（`dimension.py:908-920`） |
| `"destroy"` | 替换前按 `GameRule.dotiledrops` 生成掉落物：先尝试 `loot_from_block(..., pickaxe_tool)`，失败再试 `slove_tool`，同时倒出库存方块（潜影盒除外）中的物品（`dimension.py:931-953`）；每条路径计数恒为 1（不判断是否原本已是目标方块） |

若 `replace_condition` 可调用，它**覆盖** `fill_options` 所选模式，改为逐格调用 `replace_condition(当前置换)` 判断是否替换（`dimension.py:884-889, 975`）。命令方块类型的目标会确保对应方块实体被创建（`dimension.py:984-989`）。返回 `(count, entity_list)`。

#### `clone_blocks` 模式

- 同样对坐标取 `floor`、规范化起止点并做高度检查；预检源区域和目标区域每个区块都在内存（`dimension.py:998-1018`）。
- 非 `"force"` 模式下，源与目标包围盒有交集就抛 `RegionOverlapError`（`dimension.py:1010-1012`）。
- `mask_mode`：`"replace"` 全量复制；`"masked"` 跳过源区域的空气；`"filtered"` 只复制 `block_test(permutation)` 为真的方块（`block_test` 未提供则一个也不复制）。
- `clone_mode`：`"normal"`（默认）、`"move"`（复制后把源区域被复制的格子清成下标 0）、`"force"`（允许重叠）。先对源区域整体快照（下标 + 方块实体引用）再写入，因此重叠/移动复制不会读到已被覆盖的数据；目标位置原有的方块实体会被丢弃，源方块实体的组件 NBT 通过“按目标新方块重建组件再 `from_nbt`”复制（`dimension.py:1032-1075`）。
- 不处理销毁掉落。

#### `spawn_entity` / `teleport_entity` 要点

- `spawn_entity` 会把 `pos` 各分量转 `np.float32` 写入 `entity.Pos`，`rotation` 只取前两个分量；`spawn_event` 会先触发实体事件。`register_in_unload_chunk=True` 且目标区块不在内存时进入 `UnloadChunkEntityCache`，否则进入 `chunk.Entities` 与 `EntityCache`。
- `teleport_entity` 的 `check_blocks` 只检查碰撞箱 8 个顶点所在格：读取置换失败（`UnloadedChunksError`）返回 `False`，方块名不在 `NO_COLLISION_BLOCKS`（`dimension.py:77-163`）返回 `False`；检查用 `target.get_block_permutation(cell)`，参数为整数格坐标。会强制骑乘者下车；默认把 `Motion` 清零（`keep_velocity=False`）；目标区块不在内存时进入 `UnloadChunkEntityCache`。玩家只改 `Dimension` 后返回 `True`。

### 3.9 Block 与方块实体组件

`Block` 是单个位置的视图，不持有 `BlockIndex`。

| 属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `x`, `y`, `z` | int | 0 | 赋值时经 `Block.__setattr__` 取 `floor`（`block.py:138`） |
| `Dimension` | Dimension | `None` | 所属维度 |
| `Permutation` | BlockPermutation | `None` | 赋值时清空并按方块名重建组件（`block.py:127-139`） |
| `__Component`（私有） | `Dict[str, BlockComponent]` | `{}` | 组件按 `Identifier` 索引 |

| 属性/方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `is_air` | property | bool | `Permutation.name == "minecraft:air"` |
| `is_liquid` | property | bool | 仅 `minecraft:water`、`minecraft:lava`（不含 `flowing_*`） |
| `has_component` / `get_component` | `(component_id: str 或带 Identifier 的对象)` | bool / Optional[BlockComponent] | 传类或实例时用其 `Identifier` 查找（`block.py:150-158`） |
| `get_components` | `get_components()` | List[BlockComponent] | 返回组件列表的副本 |
| `serialization` | `serialization()` | `TAG_Compound` | 以 `MCBELab.GenerateBlockEntityNBT(Permutation.name)` 为模板（无模板则空复合标签），写入 `x/y/z`，再依次调用各组件 `to_nbt`（`block.py:164-172`） |
| `deserialization` | `deserialization(nbt_data)` | Optional[Block] | 非复合标签或缺少 `x/y/z` 时返回 `None`；否则恢复坐标并让各组件 `from_nbt`（`block.py:174-182`） |

组件在 `Block.Permutation` 被赋值时自动挂载，只有两类：

| 触发方块名 | 组件类 | Identifier | 组件数据 |
| --- | --- | --- | --- |
| `block.py` 的 `ContainerNBT_ID` 中的 ID | `BlockInventoryComponent` | `"minecraft:inventory"` | `Container`（槽位数由方块 ID 决定） |
| `CommandBlockID` 中的三种命令方块 | `BlockCommandComponent` | `"minecraft:command"` | `Command`、`SuccessCount`、`CustomName`、`LastExecution`、`TickDelay`、`Auto` |

`ContainerNBT_ID`（`block.py:6-14`）按槽位数分组：27 格（箱子、陷阱箱、潜影盒、木桶、各种铜箱等）、9 格（发射器、投掷器、合成器 crafter）、4 格（熔炉系列、烟熏炉、高炉）、5 格（漏斗）、6 格（`chiseled_bookshelf`）、1 格（`decorated_pot`）。注意 `minecraft:ender_chest` 不在该表中（虽然 `MCBELab` 的 NBT 映射有它），因此末影箱不会挂载库存组件。

`BlockComponent` 基类（`block.py:21-33`）：

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__init__` | `__init__(block: Block)` | 保存 `self.Block` |
| `copy` | `copy()` | 直接返回 `self`（共享实例，不是深拷贝） |
| `from_nbt` / `to_nbt` | `(nbt_obj: TAG_Compound)` | 基类空实现；子类覆盖 |

`BlockInventoryComponent`（`block.py:35-70`）：

- 构造时把 `Container.Size` 设为 `ContainerNBT_ID.get(block.Permutation.name, 0)`。
- `to_nbt` 在方块实体模板的 `Items` 列表中，为每个非空槽写入一个复合标签：`Slot`（Byte）+ `ItemStack.serialization()` 的字段。
- `from_nbt` 读取 `Items`（必须是 TAG_List），先 `clear_all()`，逐项读取 `Slot`；槽位 `< 0` 或 `>= Size` 跳过，`ItemStack.deserialization` 返回 `None` 的项跳过。

`BlockCommandComponent`（`block.py:72-110`）：

| 属性 | 类型 | 初值 | NBT 键与类型 | 备注 |
| --- | --- | --- | --- | --- |
| `Command` | str | `""` | `Command`（String） | 可读写 |
| `SuccessCount` | int | 0 | `SuccessCount`（Int） | 可读写 |
| `CustomName` | str | `""` | `CustomName`（String） | — |
| `LastExecution` | int | 0 | `LastExecution`（Long） | — |
| `TickDelay` | int | 0 | `TickDelay`（Int） | — |
| `Auto` | bool | `False` | `auto`（Byte） | 从 Byte 转 bool |

`to_nbt` 还会把 `Permutation.states.get("conditional_bit", False)` 写入 `conditionalMode`（Byte）（`block.py:92`）；`from_nbt` **不读取** `conditionalMode`。模板中由 `GenerateBlockEntityNBT` 生成的 `id`、`ExecuteOnFirstTick`、`TrackOutput`、`Version` 等字段，组件既不读取也不写入，每次序列化都会重新由模板生成；如需修改这些值必须改模板生成逻辑。除此之外，`block.py` 没有为告示牌、床、旗帜、头颅等 NBT 模板实现组件，所以这些方块实体没有可变数据模型。

### 3.10 BlockPermutation

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `context` | MinecraftSimulator（类属性） | 基类默认 `None`；`SimulatorModule` 用 `bind_context` 生成带 `context` 的子类 |
| `name` | str | 规范化后的方块 ID（带 `minecraft:` 命名空间） |
| `states` | `MappingProxyType` | 只读状态字典 |
| `__hash`（私有） | int | 构造时基于 `(name, *states.items())` 计算 |

构造：`BlockPermutation(name: str, states: Union[int, str, Dict[str, ...]] = {})`（`block.py:222-239`）。

1. 调用 `MCBELab.TransforBlock(name, states)`：补全命名空间、旧 ID 映射、整型数据值或状态字符串解析、`minecraft:cardinal_direction` → `facing_direction/direction` 等兼容转换。
2. 用 `context.GameSource.BLOCK` 中的定义过滤状态：先按 `TransforBlock` 得到默认/传入状态；若 `states` 是整型则对定义中的每个状态取首值；若状态值不合法会被重置为允许值列表的第一个（不是“删掉该键”）（`block.py:224-234`）。
3. 调用 `MCBELab.UpgradeBlock` 做进一步旧方块升级。

能力：

- `__setattr__` 禁止修改已有属性，`__delattr__` 禁止删除，对象不可变。
- `__hash__`/`__eq__` 基于预先计算的哈希；哈希相同的不同置换理论上会被判等。
- `serialization()`：生成 `{"name": String, "states": Compound}`，状态类型映射为 bool→Byte、int→Int、str→String，其它类型被跳过（`block.py:242-249`）。
- `deserialization(nbt_obj)`：类方法；`name` 不是 TAG_String 返回 `None`；状态按 TAG_String→str、TAG_Int→int、TAG_Byte→bool 还原后重新走构造函数（`block.py:251-259`）。注意 Byte 状态总会还原成 bool。

### 3.11 Container

| 属性 | 类型 | 初始值 | 说明 |
| --- | --- | --- | --- |
| `Size` | int | `0` | 槽位数，0~100；修改时同步增删 `Items`（`sundries_type.py:49-58`） |
| `Items` | `List[Optional[ItemStack]]` | `[]` | 槽位内容，长度与 `Size` 一致 |

| 成员 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `EmptySlotsCount` | property | int | 前 `Size` 个槽位中 `None` 的数量 |
| `add_item` | `add_item(item_stack: ItemStack)` | Optional[ItemStack] | 先与已有兼容物品堆叠、再放入第一个空槽；放不完返回传入对象，全部放入返回 `None`；若同一对象已在容器内（按 `is`）则直接返回 `None` 不处理；非 `ItemStack` 或 `Count <= 0` 抛 `TypeError`（`sundries_type.py:65-89`） |
| `clear_all` | `clear_all()` | None | 前 `Size` 个槽位置 `None` |
| `contains` / `find` / `find_last` | `contains(item)` / `find(item, index=0)` / `find_last(item)` | bool / Optional[int] / Optional[int] | 按 `ItemStack.compatible_with` 查找，不比较数量 |
| `first_empty_slot` / `first_item` | `(index=0)` | Optional[int] | 从 `index` 起找第一个空/非空槽 |
| `get_item` | `get_item(slot, deepcopy=True)` | Optional[ItemStack] | 越界抛 `IndexError`；默认调用 `.copy()`，`deepcopy=False` 返回内部引用（`sundries_type.py:130-134`） |
| `set_item` | `set_item(slot, item_stack)` | None | 接受 `ItemStack` 或 `None`，否则 `TypeError`；越界 `IndexError`（`sundries_type.py:136-140`） |

### 3.12 iter_pos 与 bind_context

**`iter_pos(startX, startZ, endX, endZ)`**（`sundries_type.py:26-41`）是生成器：把包含给定矩形（闭区间）的区块按 16 的步长切开，逐个产出与矩形相交的半开矩形 `(x1, z1, x2, z2)`。对负数坐标同样使用 `//`（向下取整）对齐。示例：

```python
list(iter_pos(0, 0, 17, 3))
# [(0, 0, 16, 4), (16, 0, 18, 4)]
```

**`bind_context(_context: MinecraftSimulator)`**（`sundries_type.py:5-24`）返回类装饰器：生成的子类带有类属性 `context = _context` 和 `create_count = 1`（后者当前代码未使用），`__init__` 在 `self.context is None` 时抛 `RuntimeError`，然后调用原类构造。`SimulatorModule` 用它绑定 `Entity`、`Player`、`ItemStack`、`BlockPermutation`（`thread.py:1071-1074`）。基类自身 `context` 为 `None`，直接实例化会失败，通常应通过 `SimulatorModule` 使用绑定后的类。

## 4. API 调用方法

### 4.1 导入路径

```python
# 推荐：先取得模拟器实例，再通过其模块取绑定后的类
from main_source.bedrock_edition import GameClass

overworld = game.DimensionManager.get_dimension("overworld")
BlockPermutation = game.SimulatorModule.BlockPermutation

# 异常与工具类可从子模块导入
from main_source.bedrock_edition.GameClass.dimension import (
    UnloadedChunksError, IllegalPositionError, RegionOverlapError, SummonFalidError,
    BiList, EntitySet, TimeManager, TickingAreaManager, Chunk, ChunkDataBase,
)
from main_source.bedrock_edition.GameClass.block import (
    Block, BlockComponent, BlockInventoryComponent, BlockCommandComponent,
)
from main_source.bedrock_edition.GameClass.sundries_type import Container, iter_pos, bind_context
```

`block.py` 中的 `BlockPermutation` 基类没有绑定上下文，不能直接实例化，因此示例不导入它；请始终使用 `game.SimulatorModule.BlockPermutation`。`DimensionManager` 在 `main_source.bedrock_edition.GameClass.thread` 中，通常只通过 `game.DimensionManager` 使用（`get_dimension` 会去掉前缀 `minecraft:`，对无效维度名抛 `ValueError`；详见 [simulator.md](simulator.md)）。`GameClass.__init__` 不带这些类。

以下示例假设 `game` 是已经启动的 `MinecraftSimulator`（或 `main_window.commandQB.SimulatorSession` 之类的测试会话）。运行中的区块通常由 tick 自动加载；为让示例自包含，下文用内部方法 `overworld.__load_chunk__((0, 0))` 显式加载 `(0,0)` 区块。在真实存档上运行前请确认目标坐标与区块加载状态。

### 4.2 取得维度并读写方块

```python
overworld = game.DimensionManager.get_dimension("overworld")
BlockPermutation = game.SimulatorModule.BlockPermutation

# 区块坐标 (0, 0)；真实运行中通常由玩家范围/tick 自动加载
overworld.__load_chunk__((0, 0))

block = overworld.get_block((0, -60, 0))
print(block.Permutation.name)                 # 例如 minecraft:stone
print(dict(block.Permutation.states))
print(overworld.get_block_permutation((0, -60, 0)))

# 放置方块；旧方块实体缓存会同步更新
overworld.set_block_permutation((0, -60, 0), BlockPermutation("stone"))
```

`set_block_permutation` 当前没有返回值（见 §5），不要把它当 `BlockPermutation` 使用。

### 4.3 方块实体：命令方块与箱子

```python
# 命令方块：放下去后即可 get_block 拿到方块实体组件
overworld.set_block_permutation((1, -60, 1), BlockPermutation(
    "command_block", {"facing_direction": 1, "conditional_bit": False}))
cmd_block = overworld.get_block((1, -60, 1))
cmd = cmd_block.get_component("minecraft:command")   # BlockCommandComponent
cmd.Command = "say hello"
cmd.TickDelay = 0
cmd.Auto = False

# 箱子：Container 槽位数为 27
overworld.set_block_permutation((2, -60, 2), BlockPermutation("chest"))
chest = overworld.get_block((2, -60, 2))
inv = chest.get_component("minecraft:inventory")     # BlockInventoryComponent
print(inv.Container.Size)                            # 27

ItemStack = game.SimulatorModule.ItemStack
inv.Container.add_item(ItemStack("diamond", 10))
print(inv.Container.get_item(0))                     # 默认返回副本
```

### 4.4 fill 与 clone

```python
from main_source.bedrock_edition.GameClass.dimension import (
    RegionOverlapError, UnloadedChunksError, IllegalPositionError)

stone = BlockPermutation("stone")
# 返回 (改变的方块数, destroy 模式生成的掉落物实体列表)
count, items = overworld.fill_blocks((0, -60, 0), (3, -60, 3), stone, "replace")
print(count)

# 所有涉及区块都必须已在内存；目标区域不能与源区域重叠（除非 clone_mode="force"）
try:
    overworld.clone_blocks((0, -60, 0), (1, -60, 1), (4, -60, 4), "masked")
except (RegionOverlapError, UnloadedChunksError, IllegalPositionError) as exc:
    print(type(exc).__name__, exc)

# filtered 模式需要谓词：只复制石头
copied = overworld.clone_blocks(
    (0, -60, 0), (1, -60, 1), (4, -60, 4), "filtered",
    block_test=lambda perm: perm.name == "minecraft:stone")
```

注意 `fill_blocks` 的坐标会被 `floor` 并规范化 `start/end`，不要求调用方预先排序。

### 4.5 生成与传送实体

```python
# 目标区块在内存中；和平模式下 monster 家族会抛 SummonFalidError
pig = overworld.spawn_entity("minecraft:pig", (0.5, -59, 0.5), (0, 0))
ok = overworld.teleport_entity(pig, (8.5, -59, 8.5), rotation=(90, 0))
print(ok)

# 跨维度传送：目标区块如果未加载，实体会挂在 UnloadChunkEntityCache，下一 tick 写盘
nether = game.DimensionManager.get_dimension("nether")
# overworld.teleport_entity(pig, (0.5, 70, 0.5), dimension=nether)
```

### 4.6 地表与定位

```python
# 参数是 (x, z)，不是 (x, y, z)；区块需已在内存
surface = overworld.get_surface_block((0, 0), 200)
if surface is not None:
    print(surface.y, surface.Permutation.name)

# biome_id/structure_id 必须是 Constants.BIOME / Constants.STRUCTURE 中且属于该维度的键
# 返回区块中心坐标 (x, z)；最多在 256 个区块的切比雪夫半径内搜索
result = overworld.get_closest_biome((0, 0), biome_id)
result2 = overworld.get_closest_structure((0, 0), structure_id)
```

### 4.7 常加载区域与时间

```python
manager = overworld.TickingArea
created = manager.create_square("base", (0, -60, 0), (31, -60, 31), preload=True)
print(created, manager.AreaCount, manager.has_tickingarea("base"))
for name, area in manager:
    print(name, area["AreaType"], area["StartPos"], area["EndPos"], area["Preload"])

# 只有主世界有 Timer；下界/末地为 None
timer = overworld.Timer
if timer is not None:
    timer.set_time(13000)
    print(timer.get_day(), timer.get_time_of_day())   # 当天时刻
    timer.Paused = True                              # 暂停时间推进
```

### 4.8 工具类示例

```python
from main_source.bedrock_edition.GameClass.dimension import BiList
from main_source.bedrock_edition.GameClass.sundries_type import iter_pos

palette = BiList(["air", "stone"])
print(palette.append("stone"))   # 已存在 → 1
print(palette[1], palette["air"])  # "stone" 0（按值即对象反查）

for x1, z1, x2, z2 in iter_pos(0, 0, 17, 3):
    print((x1, z1, x2, z2))       # (0,0,16,4)  (16,0,18,4)
```

### 4.9 参数、异常与常见坑

| 异常/现象 | 说明 |
| --- | --- |
| `UnloadedChunksError` | 读取/写入方块、fill、clone、get_surface_block 时目标区块不在内存。写代码时可先 `overworld.is_chunk_active((x, 0, z))` 或控制测试区域已加载 |
| `IllegalPositionError` | y 不在 `[HeightMin, HeightMax)`（主世界 -64~319，下界 0~127，末地 0~255） |
| `RegionOverlapError` | `clone_blocks` 重叠且未用 `force` |
| `SummonFalidError` | 和平模式召唤带 `monster` 家族实体 |
| `TypeError` / `ValueError` | `teleport_entity` 的实体、坐标、旋转校验，`Container` 类型/槽位限制，`spawn_entity` 注册参数等 |
| 区块坐标 vs 世界坐标 | `__load_chunk__`/`__get_chunk__(pos, vector3=False)`/`__save_chunk__` 等接收**区块坐标**；`get_block`/`is_chunk_active` 等接收世界坐标 |
| `is_chunk_active` 语义 | 只代表区块在内存中，不代表本拍被 tick；每拍结束未在加载集合中的区块会被卸载 |
| `get_block` 返回对象 | 普通方块每次可能返回新 `Block`；改 `block.Permutation` 只改对象不写回区块，必须调用 `set_block_permutation`。带组件的方块对象会在 `Chunk.BlockEntities` 缓存，改组件字段即改内存数据 |
| 坐标取整 | `get_block` 直接使用 `pos`，`Chunk.__get_index__` 用 `int()`；`setattr` 的 x/y/z 才用 `floor`。请传整数坐标；命令层会先 `floor` |
| 调色板不可变项 | `BlockPermutation` 不可修改，`states` 只读；需要用新状态时新建置换。不要手工改 `Permutations` 顺序 |
| 调色板映射 | `Block` 与 `BlockPermutation` 的绑定类来自 `game.SimulatorModule`；`from ...block import BlockPermutation` 的基类无法实例化 |
| `Timer` 可能为 `None` | 只有 `overworld` 有时间；访问前判空 |
| 设置时间 | `TimeManager.set_time_of_day` 只接受不带命名空间的标记名；`resolve_time_marker` 才接受 `minecraft:` 前缀 |
| `Container.get_item` | 默认返回副本；需要修改槽内原物品时用 `deepcopy=False` 或直接操作 `Items`/`set_item` |
| `Container.add_item` | 传入对象已在容器内（按对象身份）时直接返回 `None`，不会重复添加 |
| 持久化时机 | 区块每个 tick 都会自动写盘；调色板等只在正常退出 `serialization` 时写 `DataSave.nbt`。不要中途调用 `Dimension.serialization`（它关闭数据库） |

