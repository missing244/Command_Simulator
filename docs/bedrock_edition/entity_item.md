# 实体与物品（Entity / Player / ItemStack）

> 所属：`main_source/bedrock_edition/GameClass/`；文档范围：`entity.py`（1638 行）、`item.py`（283 行，均按 `read` 工具行号）。
> 本文只做静态阅读整理，示例均为“用法示例”，未经运行验证。

## 1. 功能概述

本模块是模拟世界的对象层：`Entity` 表示世界中的实体，`Player` 表示玩家，`ItemStack` 表示一份物品堆叠。实体和物品的行为大部分不写死在 Python 里，而是由行为包 JSON（`GameSource.ENTITY` / `GameSource.ITEM`）驱动，本模块负责把这些定义实例化成可读写、可 tick、可序列化的 Python 对象。

- **Entity**：承载实体标识、唯一 ID、所在维度、位置/旋转/运动、标签、乘客与载具关系、组件组，以及存档 NBT 读写。实体行为组件由 `EntityComponentManager` 按实体定义动态装配。
- **Player**：继承 `Entity`，额外提供快捷栏/背包/末影箱三个容器、主手同步、经验（`LevelManager`）、游戏模式（`GameModeManager`）、能力（`AbilityManager`）、输入权限（`InputPermissionManager`）和玩家存档。
- **ItemStack**：物品实例，完成物品 ID/数据值归一化、物品组件发现（耐久、附魔）、最大堆叠数、堆叠兼容性判断、复制、以及 NBT 序列化/反序列化。容器槽位、玩家背包、物品实体（`EntityItemComponent`）都直接存放 `ItemStack`。
- **上下文注入**：`Entity`、`Player`、`ItemStack` 都定义了类属性 `context`，但代码里实际构造的是 `MinecraftSimulator.SimulatorModule` 通过 `bind_context()` 生成的、绑定了具体模拟器上下文的子类。

依赖关系：

- `entity.py` 依赖 `nbt`、`Constants`、`python_numpy`、`sundries_type.Container`（延迟导入）、`dimension`（延迟导入）、`item.ItemStack`（延迟导入）以及 `SimulatorModule`；`EntityComponentManager` 会读取 `context.GameSource.ENTITY`。
- `item.py` 依赖 `MCBELab`（`TransforBlock` / `UpgradeBlock` / `UpgradeItem`、`EnchantID`）、`Constants`（`ENCHANT`）、`nbt`、`sundries_type` 和延迟导入的 `block.BlockPermutation`。
- 反向依赖：`Dimension.spawn_entity()`、`Dimension` 的存档/读档、`LootTableManager`、命令编译器（`CommandClass`）、主窗口答题校验都会使用本模块。

典型调用链：

1. **召唤实体**：命令 `summon` → `Dimension.spawn_entity()`（`dimension.py:1079`）→ `SimulatorModule.Entity(id)` → `Entity.__init__` → `EntityComponentManager.trigger_spawn()` 装配组件 → 写入区块/`EntityCache` → 之后由 tick 驱动。
2. **造成伤害**：命令 `/damage` → `Entity.apply_damage()`（`CommandClass/sub_compiler_1.py:590` 的调用点）。
3. **发物品**：命令 `/give` 等 → `game.SimulatorModule.ItemStack(...)` → `Container.add_item()` → 物品进入玩家 `HotBar`/`Inventory`，或落入物品实体。
4. **存档**：世界保存时调用 `Entity.serialization()` / `Player.serialization()`；物品以 `ItemStack.serialization()` 存入 NBT；读取时走对应的 `deserialization()`。

同目录相关文档：

- [世界、方块与存储](world_storage.md)（`BlockPermutation`、`Dimension.spawn_entity`、`EntityCache`、`GameRule`、战利品表等）
- [模拟器与线程](simulator.md)（`MinecraftSimulator`、`SimulatorModule`、存档与玩家读取）
- [支撑模块与通用类型](support.md)（`Container`、`bind_context` 等）

## 2. 代码结构

### 2.1 `entity.py`

```text
entity.py
├── 模块级数据
│   ├── FireDamageType（火灾类伤害集合）
│   ├── DEFENCE（伤害类型 → 各防御层是否生效的表格，目前仅登记未使用）
│   ├── EntityValidAttr（实体失效后仍允许读取的属性白名单）
│   ├── __detach_from_world__ / __attach_to_world__（与世界登记表同步的内部函数）
│   ├── EntityComponent 及其子类（见下）
│   └── ComponentMapping（组件 Identifier → 组件类的注册表）
├── InputPermissionManager（输入权限开关）
├── LevelManager（经验等级与进度）
├── GameModeManager（单个玩家的游戏模式）
├── AbilityManager（能力开关）
├── EntityComponentManager（组件组/事件/生成的装配管理器）
├── Entity（实体基类）
└── Player（玩家，继承 Entity）
```

`entity.py` 内定义的实体组件（`EntityComponent` 子类）：

| 组件类 | Identifier | 一句话职责 |
| --- | --- | --- |
| `EntityPropertyComponent` | `minecraft:property` | 实体属性（bool/int/float/enum）的配置、读写与 NBT |
| `EntityEffectComponent` | `minecraft:effect` | 药水效果管理 |
| `EntityAABBComponent` | `minecraft:collision_box` | 碰撞箱宽高 |
| `EntityRideableComponent` | `minecraft:rideable` | 座位、乘客、骑乘 |
| `EntityAttackComponent` | `minecraft:attack` | 攻击伤害与附加效果 |
| `EntityHealthComponent` | `minecraft:health` | 生命值与上下限 |
| `EntityWearArmorComponent` | `minecraft:wear_armor` | 主副手与盔甲容器 |
| `EntityEquippableComponent` | `minecraft:equippable` | 可装备槽位与物品列表 |
| `EntityFireImmuneComponent` | `minecraft:fire_immune` | 火焰免疫标记 |
| `EntityInventoryComponent` | `minecraft:inventory` | 普通容器实体背包 |
| `EntityItemComponent` | `minecraft:item` | 物品实体持有的 `ItemStack` |
| `EntityLootComponent` | `minecraft:loot` | 战利品表名 |
| `EntityMarkVariantComponent` | `minecraft:mark_variant` | 标记变种整数值 |
| `EntityVariantComponent` | `minecraft:variant` | 变种整数值 |
| `EntityScaleComponent` | `minecraft:scale` | 缩放值 |
| `EntityTypeFamilyComponent` | `minecraft:type_family` | 类型家族集合 |
| `EntityDamageSensorComponent` | `minecraft:damage_sensor` | 伤害触发规则列表 |

> 源文件中还保留了一段被注释掉的 `EntityBreathableComponent`（`entity.py:102-129`），当前不会注册，也不参与运行。

### 2.2 `item.py`

```text
item.py
├── ItemComponent（物品组件基类，Identifier/Item）
├── ItemDurabilityComponent（minecraft:durability）
├── ItemEnchantableComponent（minecraft:enchantable）
└── ItemStack（物品堆叠）
```

注意：**物品侧只有耐久和附魔两种组件类**。`KeepOnDeath` / `Unbreakable` / `LockMode` / `CanDestroy` / `CanPlaceOn` 都是 `ItemStack` 的普通属性，`LockMode` 只是在序列化时按 `lock_mode` 列表转成索引写入 `tag["minecraft:item_lock"]`；本文件没有“冷却（cooldown）”组件实现。

### 2.3 关键实现机制

**（1）实体组件的发现与注册**

`entity.py:755-761` 在模块导入时遍历自身 `globals()`，凡是 `EntityComponent` 的子类就以其 `Identifier` 登记进 `ComponentMapping`。因此：

- 组件类的 `Identifier` 不能为 `None`，否则会以 `None` 为键。
- 只有 `entity.py` 模块命名空间中的 `EntityComponent` 子类会被自动发现；在别处定义的组件即使继承 `EntityComponent` 也不会自动加入注册表。
- 生成/重建时通过 `EntityComponentManager._create_component()`（`entity.py:1048-1051`）查表实例化，查不到（未知组件 ID）就直接忽略。

**（2）实体组件组（component groups）与查找顺序**

每个实体实例有 `EntityComponentGroups: Dict[str, Dict[str, EntityComponent]]` 和 `EntityGroupStack: List[str]`：

- `EntityGroupStack` 的首项是实体标识本身（基础定义），后续是由事件 add 的组件组名。
- 基础定义中的组件在 `trigger_spawn()` 时从 `GameSource.ENTITY[Identifier]["components"]` 装配，存入以实体 ID 为键的字典。
- 事件 add 的组件组按需从 `component_groups` 定义实例化，存入以组名为键的字典并压栈；remove 时从栈里移除组名。
- `get_component()` 默认**逆序遍历** `EntityGroupStack`（后加入的组覆盖基础定义），`bottom=True` 时正序遍历（优先基础定义）；`get_components()` 按栈顺序合并字典，同 ID 后者覆盖前者；`has_component()` 遍历栈查找。
- `EntityGroupStack` 与各组件组的 NBT 数据会随实体存档，读档时 `trigger_rebuild()` 重建组件组，再回填各组件 NBT。

**（3）事件的解释执行**

`Entity.trigger_event()` 委托 `EntityComponentManager.trigger_event()`，从 `GameSource.ENTITY[Identifier]["events"]` 取出事件定义后由 `_process_event_object()` 解释（`entity.py:982-1022`），支持：

- `add` / `remove` → `_apply_add_remove()` 修改组件组栈（`entity.py:1025-1046`）。
- `trigger`：触发另一个事件。
- `sequence`：顺序执行子动作。
- `randomize`：按 `weight`（缺省 1）加权随机选一个子动作。
- `first_valid`：执行第一个通过 `_check_filters()` 的子动作（过滤器目前是占位实现，见“已知问题”）。
- `set_property`：写入实体的 `EntityPropertyComponent`。

**（4）实体 tick 与生命周期**

`Entity.__tick__()`（`entity.py:1124-1155`）：

- 读取 `minecraft:health`，若生命值 ≤ 0 则累加 `DeathTime`；`DeathTime > 10` 时调用 `remove()`；若是 `Player` 则重置死亡计时、回满血并随机刷新到 `SpawnPoint` 附近（半径取 `GameRule.spawnradius`）。
- 若实体仍有效，逐个 tick `EntityEffectComponent`（`bottom=True`）和 `EntityRideableComponent`。
- 递减受击后免疫 `Damage["Time"]`，归零时把 `Damage["Value"]` 归零。
- 若自身不是 `Player`，对每个乘客调用 `__tick__`。
- 若 `minecraft:type_family` 含 `"monster"` 且 `Difficulty == 0`（和平），直接 `remove()`。

需要注意：**并非所有组件都会被通用 tick**。基类组件虽有 `__tick__`，但 `Entity` 只显式驱动效果组件和骑乘组件。

**（5）玩家死亡与掉落**

`Player.__loot__()`（`entity.py:1509-1533`）在 `keepinventory` 关闭时掉落：副手（`Hand` 槽位 1，避开槽位 0 与快捷栏的共享引用）、四件盔甲、快捷栏、主背包，末影箱不掉。每件物品都会在玩家位置“上方 1 格、水平 ±1 随机偏移”处生成一个 `minecraft:item` 实体并挂上该物品的深拷贝。

## 3. 核心对象与属性

### 3.1 `Entity`

构造：`Entity(id: str, new: bool = True)`（`entity.py:1058-1098`），其中 `id` 若不含 `:` 会自动补 `minecraft:`，`villager` 会被重定向为 `villager_v2`。其中 `new=True` 时构造函数末尾会触发 `minecraft:entity_spawned` 事件。

类属性：

| 属性 | 值 | 说明 |
| --- | --- | --- |
| `context` | `None`（由绑定子类注入） | `MinecraftSimulator` 实例；直接构造原始类会因取不到上下文而报错 |
| `HURT_IMMUNITY_TICKS` | `10` | 受击后伤害免疫时长（刻） |

实例属性：

| 属性 | 类型 | 初值/说明 |
| --- | --- | --- |
| `IsValid` | `bool` | 构造时为 `True`；非玩家 `remove()` 后变 `False` |
| `UniqueID` | `int` | `(MinecraftWorld.OpenCount << 32) + MinecraftWorld.EntityCreateCount` |
| `Dimension` | `Dimension` | 所在维度，默认 `None` |
| `Identifier` | `str` | 归一化后的实体 ID，**构造后禁止修改** |
| `Pos` | `list[np.float32]` | 长度 3 |
| `Rotation` | `list[np.float32]` | `[yaw, pitch]`，长度 2 |
| `Motion` | `list[np.float32]` | 长度 3（速度） |
| `OnGround` / `Sleeping` / `LootDropped` / `Invulnerable` / `CustomNameVisible` | `bool` | 默认分别为 `False`/`False`/`True`/`False`/`False` |
| `Fire` | `np.int16` | 着火剩余刻数，注意不是 `Fire` 属性组件 |
| `DeathTime` | `np.int32` | 死亡计时（不随实体 NBT 保存） |
| `FallDistance` | `np.float32` | 下落距离 |
| `PortalCooldown` | `np.int32` | 传送门冷却 |
| `CustomName` | `str` | 自定义名称；赋值时同步写入 `ScoreboardIdentity.DisplayName` |
| `Tags` | `Set[str]` | 标签集合 |
| `Passengers` | `List[Entity]` | 乘客 |
| `VehicleEntity` | `Optional[Entity]` | 当前骑乘的载具 |
| `EntityGroupStack` | `List[str]` | 组件组栈 |
| `EntityComponentGroups` | `Dict[str, Dict[str, EntityComponent]]` | 组件组实例表 |
| `ScoreboardIdentity` | 计分板身份对象 | 构造时向 `Scoreboard.register_identity()` 注册 |
| `Damage` | `{"Time": int, "Value": float}` | 受击后伤害免疫状态 |

方法：

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `serialization` | `-> nbt.TAG_Compound` | NBT | 写入 Identifier、UniqueID（Long）、Pos/Rotation/Motion、布尔状态、Fire/FallDistance/PortalCooldown、CustomName、Tags、Passengers（递归）、EntityGroupStack、EntityGroupData（各组件 `to_nbt`）。不写入 DeathTime、Damage、VehicleEntity |
| `deserialization` | `(tag, dimension, enable_old_uniqueID=True)`，classmethod | `Entity \| None` | 要求 `Identifier` 存在于 `GameSource.ENTITY`；以 `new=False` 构造，恢复 UniqueID（受 `enable_old_uniqueID` 控制）、位置/旋转/运动、布尔与数值属性、名称/标签、乘客，随后 `trigger_rebuild()` 重建组件组并回填 `EntityGroupData`；最后注册计分板身份 |
| `serialization_dict` | `-> dict` | 仅用于渲染的 JSON 友好字典 | 字段：`uid`、`type`、`pos`、`rotation`、`tags`、`valid`、`passengers`（递归）；通过 `object.__getattribute__` 读取，可在实体失效后调用 |
| `apply_damage` | `(amount: float, cause: str = "none", source: Entity \| None = None) -> bool` | 是否“通过免疫检查并完成结算” | 详见下文 |
| `has_component` | `(component_id: str \| EntityComponent) -> bool` | 是否存在 | 组件类或字符串均可；沿组件组栈查找 |
| `get_component` | `(component_id: str \| EntityComponent, bottom: bool = False) -> Optional[EntityComponent]` | 组件或 `None` | 默认逆序取顶层组，`bottom=True` 正序取底层组 |
| `get_components` | `-> List[EntityComponent]` | 组件列表 | 按栈顺序合并，同 ID 以后者为准 |
| `trigger_event` | `(event_name: str)` | `None` | 事件不存在时静默忽略 |
| `kill` | `()` | `True`/`False` | 有生命组件时：若生命值 > 0，用 `TickScheduler.register_delay(1, self.__loot__)` 延迟 1 刻掉落，再把生命置 0；无生命组件时立即掉落并 `remove()`。**不会立即移除实体** |
| `remove` | `()` | `True`/`False` | 解除乘骑关系、放回乘客；非玩家再从区块/缓存/计分板摘除并令 `IsValid=False`。`Player` 只执行前两步，不会失效或摘除（见“已知问题”） |
| `__eq__` / `__hash__` | 按 `UniqueID` 判定 | - | 跨维度/重新读档后的同一 UUID 视为相等 |
| `__str__` | `()` | 显示名 | 玩家用 `CustomName`；物品实体查 `Constants.TRANSLATE_ID["[物品]"]`，回退 `item.<id>.name`；其他实体用名称翻译或 `entity.<id>.name` |
| `__repr__` | `()` | `类名{id:UniqueID}`（玩家为 `类名{id:CustomName}`） | - |
| `__setattr__` | `(name, value)` | - | 禁止修改 `Identifier`；对已存在且非 `Dimension`/`VehicleEntity` 的属性，若新旧值类型不一致会抛 `AttributeError`；给 `CustomName` 赋值会同步计分板显示名 |
| `__getattribute__` | `(name)` | - | 当 `IsValid` 为 `False` 时，只有 `EntityValidAttr` 白名单内的属性可读，其余抛 `AttributeError("can not read LifeEnd object")` |

**`apply_damage` 的结算流程**（`entity.py:1319-1403`）：

1. 实体无效，或没有 `minecraft:health` 组件、生命值 ≤ 0 → 直接返回 `False`。
2. 免疫判定 `__can_be_damaged__()`：
   - **仅当目标是 `Player` 时**：创造模式免疫；`firedamage` 对 `FireDamageType`、`freezedamage` 对 `freezing`、`falldamage` 对 `fall`、`drowningdamage` 对 `drowning` 生效时免疫。非玩家实体不受这些游戏规则保护。
   - `Invulnerable` 为真时免疫，但 `self_destruct`、`override` 例外。
   - 有 `minecraft:fire_immune` 或 `fire_resistance` 效果时，火焰类伤害免疫。
   - 遍历 `minecraft:damage_sensor` 的 `Sensors`：条目需同时含 `cause` 与 `deals_damage`；`cause` 为 `"all"` 或与本次 `cause` 相同才匹配；`deals_damage` 为 `"no"`/`"no_but_side_effects_apply"`/`False` 时免疫，否则取 `damage_multiplier`（默认 1）并返回。只采用**第一条**匹配规则。
3. 防御减免 `__damage_reduce__()`：按 `DEFENCE` 表取出各层开关，但当前实现只执行 `amount * multiplier`，护甲/保护/抗性等未实现。
4. 受击后伤害免疫（PHDI）：
   - `Damage["Time"] <= 0`：刷新为 `HURT_IMMUNITY_TICKS`，记录 `Damage["Value"] = amount`，本次伤害为 `amount`。
   - 否则若 `Constants.DAMAGE_CAUSE.get(cause, False)` 为真（源码注释的意图是 `override`/`self_destruct`）：不比较差值，直接按 `amount` 结算，同时刷新免疫时间并把 `Value` 更新为二者较大值。
   - 其余情况：`applied = max(amount - 上次伤害, 0)`，只在本次有差值时更新 `Value`，不刷新免疫时间。
5. 若 `applied > 0`：生命值 ≤ `applied` 时调用 `kill()`，否则 `set_value(CurrentValue - applied)`。**无论最终是否实际掉血，只要通过前述检查，函数都返回 `True`**（例如在免疫窗口内再次受击、差值被扣完时）。

参数与异常要点：`source` 参数当前未被使用；函数不抛业务异常。`apply_damage` 的 docstring 还提到 `bypass_immunity`、`bypass_invulnerable` 两个不存在的参数，调用时无法传入。

**组件的获取**（推荐用法，`CommandClass` 中也以此为主）：

```python
from main_source.bedrock_edition.GameClass.entity import (
    EntityHealthComponent, EntityEffectComponent, EntityItemComponent,
)

health = entity.get_component(EntityHealthComponent)                # 用组件类
health = entity.get_component("minecraft:health")                   # 或用 Identifier
effects = entity.get_component(EntityEffectComponent, bottom=True)  # 从基础定义那一层取
```

### 3.2 `Player`

构造：`Player(id: str = "minecraft:player", new: bool = True)`（`entity.py:1468-1498`）。`id` 不是 `minecraft:player` 会抛 `ValueError`。默认出生点为 `MinecraftWorld.SpawnLocation`，并在父类初始化之后再创建玩家特有的容器与管理器。

追加属性：

| 属性 | 类型 | 初值/说明 |
| --- | --- | --- |
| `Sneaking` / `Climbing` / `Sprinting` / `Swimming` | `bool` | 均为 `False` |
| `SelectedSlotIndex` | `int` | 当前选中快捷栏槽位，默认 0 |
| `FogStack` | `List` | 默认空 |
| `UnlockRecipe` | `Set[str]` | 已解锁配方 ID |
| `SpawnPoint` | `List` | 世界出生点坐标 |
| `Ability` | `AbilityManager` | 能力开关 |
| `LevelInfo` | `LevelManager` | 经验等级与进度 |
| `GameMode` | `GameModeManager` | 当前游戏模式 |
| `InputPermission` | `InputPermissionManager` | 输入权限 |
| `HotBar` | `Container` | 快捷栏，`Size=9` |
| `Inventory` | `Container` | 主背包，`Size=27` |
| `EnderChestInventory` | `Container` | 末影箱，`Size=27` |

方法：

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `__update_mainhand__` | `()` | 把 `HotBar.Items[SelectedSlotIndex]` 写入 `EntityWearArmorComponent.Hand` 槽位 0；**不复制**，是同一个对象引用 |
| `__tick__` | `()` | 先执行 `Entity.__tick__()`，再刷新主手 |
| `__loot__` | `()` | 先执行实体掉落逻辑；若 `keepinventory` 关闭，则掉落副手、盔甲、快捷栏、主背包，并在世界中生成物品实体 |
| `serialization` | `-> nbt.TAG_Compound` | 在实体存档基础上写入 `Dimension`、潜行/攀爬/疾跑/游泳、`SelectedSlotIndex`、`SpawnPoint`、`LevelInfo`、`GameMode`、`UnlockRecipe`、`HotBar`、`Inventory`、`EnderChestInventory`（会复用 `ItemStack.serialization()`；其中 `HotBar` 字段内容有误，见“已知问题”1） |
| `deserialization` | `(tag, cache=False)`，classmethod | `cache=True` 时只在 `context.OnlinePlayer` 中按 `UniqueID` 查找已有玩家，找到返回该对象，找不到返回 `None`（不读取存档）；`cache=False` 时从 `Dimension` 恢复维度（失败回退 overworld），调用父类反序列化，再恢复玩家字段和三个容器 |

说明：两个下划线包围的方法名（`__tick__`、`__update_mainhand__` 等）不是 Python 名称修饰的私有方法，外部可以直接调用；项目里的 `CommandClass/sub_compiler_2.py:808` 就显式调用了 `player.__update_mainhand__()`。手动修改 `HotBar`/`Inventory` 后如需立刻反映到主手物品，应主动调用它（否则要等下一次玩家 tick）。

### 3.3 实体组件类

所有组件继承 `EntityComponent`（`entity.py:132-149`），基类持有 `self.entity`，并提供以下可覆写接口（默认均为空实现）：`__tick__()`、`from_json(obj: dict)`、`from_nbt(nbt_obj)`、`to_nbt(nbt_obj)`。注意 `from_json`/`from_nbt` 均返回自身，便于链式调用。

#### `EntityPropertyComponent` — `minecraft:property`

属性/接口：

| 成员 | 说明 |
| --- | --- |
| `Properties: Dict[str, str \| int \| bool \| float]` | 当前属性值 |
| `Config: Dict[str, list]` | 属性约束；格式 `[bool]`、`[int, min, max]`、`[float, min, max]`、`[str, *枚举值]` |
| `from_json(obj)` | 从实体定义 `description.properties` 读取属性定义（不看传入的 `obj`） |
| `from_nbt` / `to_nbt` | 读写根下的 `Properties` 复合标签；按类型写 Byte/Int/Float/String |
| `has_property(name)` | 是否存在 |
| `get_property(name)` | 不存在时返回 `None` |
| `set_property(name, value) -> bool` | 未知属性或值不合法返回 `False`；对 int/float/bool 属性传入字符串会随机取一个合法值（用于事件里的随机表达式）；enum 会校验值是否在枚举列表 |

#### `EntityEffectComponent` — `minecraft:effect`

- 效果存储为私有字典（无公开遍历接口），键为 `Constants.EFFECT` 中的效果名，值为 `{"amplifier": int, "duration": int}`。
- `add_effect(effect_name, amplifier, duration) -> bool`（`entity.py:257-280`）：
  - 效果名不在 `Constants.EFFECT` 返回 `False`；`amplifier < 0` 抛 `ValueError`，`duration < -1` 抛 `ValueError`。
  - `duration > 0` 时按秒转刻（×20），`instant_damage`/`instant_health` 除外（不乘 20）。
  - 已有同效果时：等级更高或等级相同且时长更长才替换，否则忽略并返回 `False`。
- `remove_effect(name) -> bool`、`has_effect(name) -> bool`、`get_effect_duration(name) -> int`（没有返回 `-1`）、`get_effect_amplifier(name) -> int`（没有返回 `-1`）。
- `to_nbt` 写根下 `ActiveEffects` 列表，元素为 `{Id: 效果名字符串, Amplifier: Byte, Duration: Int}`；`from_nbt` 会先清空，再按同样结构读回（校验名称、类型和取值范围）。
- `__tick__` 每刻把每个效果时长减 1，减到 0 才移除（注意无期限效果 `-1` 会一直递减）。

#### `EntityAABBComponent` — `minecraft:collision_box`

`Width: int = 1`、`Height: int = 1`，`from_json` 从 `width`/`height` 读取（源码不强制转为整数，实际可为浮点）。选择器 `dx/dy/dz`、传送碰撞检查会读取它。

#### `EntityRideableComponent` — `minecraft:rideable`

| 成员 | 说明 |
| --- | --- |
| `SeatCount: int` | 座位数，默认 `0`，来自 JSON `seat_count` |
| `FamilyTypes: Set[str]` | 允许的乘客家族，来自 `family_types` |
| `SeatPos: List[dict]` | 各座位定义（含 `min_rider_count`、`max_rider_count`、`position`）；`from_json` 对缺失字段补默认值 |
| `can_add_rider(entity) -> bool` | 目标有效、乘客数 < `SeatCount`、目标有 type_family 组件；`FamilyTypes` 为空则不限家族，否则要求家族有交集 |
| `add_rider(entity) -> bool` | 成功时加入 `Passengers`、必要时把乘客从旧载具卸下、设置 `VehicleEntity`，并把乘客从世界登记表中摘除 |
| `eject_rider(entity=None) -> List[Entity]` | 传 `entity` 只卸下该乘客；传 `None` 卸下全部；乘客位置同步到载具位置并重新登记到世界；不匹配/不成功返回空列表 |
| `__tick__` | 根据当前乘客数筛出符合条件的座位，把每位乘客的 `Pos` 设为载具位置 + 座位偏移 |

#### `EntityAttackComponent` — `minecraft:attack`

`DamageMin` / `DamageMax`（float）、`EffectName`（可为 `None`）、`EffectDuration`、`EffectAmplifier`；`from_json` 支持 `damage` 为数字、二元列表或 `{"range_min", "range_max"}`；`get_damage()` 在 `[DamageMin, DamageMax]` 上均匀随机。

#### `EntityHealthComponent` — `minecraft:health`

`CurrentValue`、`EffectiveMin`、`EffectiveMax`。`from_json` 默认 `min=0`、`max=20`，`value` 可为数字或 `{"range_min", "range_max"}`；`set_value(value)` 会把值夹在 `[EffectiveMin, EffectiveMax]`；`from_nbt`/`to_nbt` 使用根下 `Attributes` 复合标签中的 `minecraft:health`（Float）。玩家在 `trigger_spawn` 时被强制赋予该组件（`EffectiveMin=0`、`EffectiveMax=20`、`CurrentValue=20`）。

#### `EntityWearArmorComponent` — `minecraft:wear_armor`

`Hand`（`Container`，`Size=2`：主手/副手）与 `Equippable`（`Container`，`Size=4`：靴子/护腿/胸甲/头盔）。`to_nbt` 写 `HandItems`、`ArmorItems` 列表（空槽写空 Compound）；`from_nbt` 用 `SimulatorModule.ItemStack.deserialization()` 回填。玩家和 `type_family` 含 `mob` 的实体会在 `trigger_spawn` 时自动获得该组件。

#### `EntityEquippableComponent` — `minecraft:equippable`

`EquipItem: List[ItemStack]`（与槽位一一对应，可含 `None`）与 `Config: List[dict]`（`from_json` 仅保存各槽位的 `accepted_items`）。`set_item(slot, item) -> bool` 检查槽位范围与 `accepted_items`，替换时触发 `on_unequip`、装备时触发 `on_equip` 事件；`to_nbt`/`from_nbt` 使用 `EquipItems` 列表。

#### `EntityFireImmuneComponent` — `minecraft:fire_immune`

空标记组件，仅靠“是否存在该组件”参与 `apply_damage` 的火焰免疫判断。

#### `EntityInventoryComponent` — `minecraft:inventory`

`Container`（`Size` 默认 5，来自 `inventory_size`）。`to_nbt` 把每个槽位（含空槽）写为 `Items` 列表项 `{Slot: Byte, Item?: Compound}`；`from_nbt` 按 `Slot` 回填，忽略越界槽位与空物品。

#### `EntityItemComponent` — `minecraft:item`

`ItemStack: Optional[ItemStack]`；`from_nbt` 读取根下 `Item` 复合标签反序列化，`to_nbt` 在非空时写回。物品实体就是用该组件保存物品。

#### `EntityLootComponent` — `minecraft:loot`

`Table: str`，来自 JSON `table`。

#### `EntityMarkVariantComponent` / `EntityVariantComponent` — `minecraft:mark_variant` / `minecraft:variant`

`Value: int`，默认 0，来自 JSON `value`。

#### `EntityScaleComponent` — `minecraft:scale`

`Value: float`，默认 1.0，来自 JSON `value`（会 `float()` 转换）。

#### `EntityTypeFamilyComponent` — `minecraft:type_family`

`Family: Set[str]`，来自 JSON `family` 列表；`has_family(name) -> bool`。选择器、和平模式清除怪物、骑乘家族校验都会使用它。

#### `EntityDamageSensorComponent` — `minecraft:damage_sensor`

`Sensors: List[dict]`：`from_json` 接受 `{"triggers": [...]}`、列表或单个字典，并把条目追加到 `Sensors`。条目由 `apply_damage` 逐条解释（见 3.1 的伤害流程）。

### 3.4 `EntityComponentManager`

这是一个纯 classmethod 的装配/事件管理器（`entity.py:921-1055`）：

| 方法 | 签名 | 说明 |
| --- | --- | --- |
| `trigger_spawn` | `(entity)` | 若 `GameSource.ENTITY` 无该实体定义则直接返回；把实体 ID 压入 `EntityGroupStack`，创建该 ID 的组件组字典；根据定义做特殊初始化（`minecraft:item` 加物品组件；`minecraft:player` 加生命/效果/穿戴组件并设 0~20 的生命；有 `description.properties` 时加属性组件）；遍历基础 `components` 创建并 `from_json`；若 type_family 含 `mob`，额外加效果与穿戴组件 |
| `trigger_rebuild` | `(entity)` | 读档后按 `EntityGroupStack` 重建各组件组；即使组定义不存在也会 `setdefault` 一个空字典，保证后续查找不报 `KeyError` |
| `trigger_event` | `(entity, event_name)` | 从实体定义 `events` 查找并执行事件；事件不存在静默返回 |
| `_process_event_object` | `(entity, event_obj)`（内部） | 解释 add/remove/trigger/sequence/randomize/first_valid/set_property |
| `_apply_add_remove` | `(entity, event_obj)`（内部） | 先 remove 组件组名，再按需创建组内组件并 add 到栈 |
| `_create_component` | `(comp_id, entity)`（内部） | 从 `ComponentMapping` 查类并实例化；未知 ID 返回 `None` |
| `_check_filters` | `(entity, filters)`（内部） | 当前固定为 `random.random() < 0.4` 占位 |

### 3.5 管理器类

| 类 | 主要成员 | 说明 |
| --- | --- | --- |
| `InputPermissionManager` | 类常量 `Camera=1, Movement=2, LateralMovement=4, Sneak=5, Jump=6, Mount=7, Dismount=8, MoveForward=9, MoveBackward=10, MoveLeft=11, MoveRight=12`；`PermissionMap` 字符串名→编号；`_disabled: set[int]` | `set_permission(permission, enabled=True)`：`enabled=False` 时禁止（加入 `_disabled`），`True` 时恢复；`get_permission(permission) -> bool`：不在 `_disabled` 即允许（默认全部允许） |
| `LevelManager` | `Level: int`（默认 0）、`Progress: float`（0.0~1.0） | `add_experience(amount)` 先由“当前等级 + 进度”折算总经验，再反算等级与进度；`_total_exp` / `_level_from_total` / `_exp_to_next` 为静态换算实现；`set_level(new_level)` 仅设置等级（不重算进度）；`serialization()` 输出 `{Level: Int, Progress: Float}`；`deserialization(tag)` 是实例方法，读回上述字段 |
| `GameModeManager` | `SURVIVAL=0, CREATIVE=1, ADVENTURE=2, DEFAULT=5, SPECTATOR=6`；`SHORT_MAP` 支持 `'s'/'c'/'a'/'d'`、整数、完整名 | `Mode` 为只读 property；`query_mode(mode)` 解析并返回模式（`DEFAULT` 会替换为 `MinecraftWorld.DefaultGamemode`），无效输入抛 `ValueError`；`match_mode(modes) -> bool`；`set_mode(mode)` 修改当前模式；`SHORT_MAP` 未收录 `'6'`/整数 `6`，但可用 `"spectator"` |
| `AbilityManager` | `worldbuilder=True`、`mayfly=False`、`mute=False` | 支持下标读写（`ability["mayfly"]` 等价于属性访问）；本类不负责序列化 |

### 3.6 `ItemStack`

构造：`ItemStack(id: str, amount: int = 1, damage: int = 0)`（`item.py:135-163`）。构造时：

1. 通过 `MCBELab.TransforBlock(id, damage)` + `MCBELab.UpgradeBlock(...)` 归一化方块/物品 ID（把旧 ID、数字数据值和物品 ID 映射成当前 ID），再经 `MCBELab.UpgradeItem(id)` 升级物品 ID；ID 不含 `:` 时补 `minecraft:`。
2. 设置 `Count = np.int8(amount)`、`Damage = np.int16(damage)` 及各类开关/列表默认值。
3. 再调用一次 `TransforBlock(self.Identifier, damage)` 取方块状态；若 `GameSource.BLOCK` 中存在该 ID，则把 `Identifier` 改成方块 ID，并通过 `context.SimulatorModule.BlockPermutation(BlockID, BlockState)` 生成 `BlockPermutation`（可放置方块映射）。
4. 读取 `GameSource.ITEM[Identifier]`：若定义里有 `"damage"` 则自动添加 `ItemDurabilityComponent`，有 `"can_enchant"` 则自动添加 `ItemEnchantableComponent`。

类属性与实例属性：

| 属性 | 类型 | 说明 |
| --- | --- | --- |
| `context`（类属性） | `MinecraftSimulator` | 由绑定子类注入 |
| `lock_mode`（类属性） | `List[str]` | `['none', 'inventory', 'slot']` |
| `Identifier` | `str` | 归一化后的物品/方块 ID |
| `Count` | `np.int8` | 数量；容器/命令大多通过它或 `int(item.Count)` 读写 |
| `Damage` | `np.int16` | 物品数据值/损伤（写入根 `Damage`）；工具的实际耐久损伤另见耐久组件的 `Damage` |
| `KeepOnDeath` | `bool` | 默认 `False`；序列化到 `tag["minecraft:keep_on_death"]` |
| `Unbreakable` | `bool` | 默认 `False`；序列化到根 `Unbreakable` |
| `LockMode` | `Literal["none","inventory","slot"]` | 默认 `"none"`；序列化到 `tag["minecraft:item_lock"]` 的索引 |
| `CanDestroy` | `List[str]` | 根 `CanDestroy` 字符串列表 |
| `CanPlaceOn` | `List[str]` | 根 `CanPlaceOn` 字符串列表 |
| `BlockPermutation` | `BlockPermutation \| None` | 若物品是方块，构造时生成；序列化到根 `Block` |
| `__Component` | `Dict[str, ItemComponent]` | 私有；由构造过程按物品定义自动实例化 |

属性：

| 属性 | 签名 | 说明 |
| --- | --- | --- |
| `MaxCount` | `property -> int` | 每次实时查 `GameSource.ITEM[Identifier].get("max_count", 64)`；未知 ID 也是 64 |

方法：

| 方法 | 签名 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `__repr__` / `__str__` | - | 字符串 | `"<Item ID, Count>"` / `Identifier` |
| `has_component` | `(component_id: str \| ItemComponent) -> bool` | 是否存在 | 传入带 `Identifier` 属性的类/实例或字符串 |
| `get_component` | `(component_id: str \| ItemComponent) -> Optional[ItemComponent]` | 组件或 `None` | 本文件只有耐久与附魔两类，按需存在 |
| `get_components` | `() -> List[ItemComponent]` | 组件列表 | 返回值的副本列表 |
| `compatible_with` | `(item_stack) -> bool` | 能否合并 | 规则：不同对象（`self is item_stack` 直接 `False`）、任一方 `MaxCount == 1` → `False`；`Identifier`、`Damage`、`BlockPermutation` 必须分别相等；`ItemDurabilityComponent` 与 `ItemEnchantableComponent` 的存在性必须一致且内容相等 |
| `stackable_with` | `(item_stack) -> bool` | 是否执行了合并 | 先要求 `compatible_with` 且双方 `Count > 0`；取 `min` 最大堆叠数，若总量不超上限则全部并入 `self`、另一方置 0，否则填满 `self`、余量留在另一方；**会直接修改双方 `Count`** |
| `copy` | `() -> ItemStack` | 新对象 | 用 `self.__class__(Identifier, int(Count), int(Damage))` 新建，复制 `KeepOnDeath`、`LockMode`、`CanDestroy`、`CanPlaceOn`，并把组件经 NBT 往返克隆（`Unbreakable` 未复制，见“已知问题”） |
| `serialization` | `() -> nbt.TAG_Compound` | NBT | 写 `Name`、`Count`（Byte）、`Damage`（Short）、`Unbreakable`（Byte）、`tag`（含 `minecraft:keep_on_death`、`minecraft:item_lock`，以及各组件写入的 `Damage`/`ench`）、可选 `Block`、`CanDestroy`、`CanPlaceOn` |
| `deserialization` | `(nbt_obj) -> Optional[ItemStack]`，classmethod | 物品或 `None` | 无 `Name` 或 `Name == "minecraft:air"` 返回 `None`；用 `cls(Name)` 构造后恢复数量、数据值、破坏/放置列表、方块置换、Unbreakable、死亡保留与锁模式，再调用已有组件的 `from_nbt` |

兼容性判断的详细说明：

- `compatible_with` 只检查本文件实现的两个组件类型；其它属性是否会影响合并取决于是否进入该列表。
- 比较依赖 `BlockPermutation.__eq__()`；若 `BlockPermutation` 均存在但状态不同则不可堆叠。
- `ItemDurabilityComponent.__eq__` 只比较 `Damage`；`ItemEnchantableComponent.__eq__` 比较内部附魔字典；基类 `ItemComponent.__eq__` 恒为 `True`（用于没有额外数据的组件）。
- 同一个对象不能和自己合并；容器 `Container.add_item` 也会跳过已在容器中的同一对象（`sundries_type.py:73`）。

### 3.7 物品组件

`ItemComponent`（`item.py:9-21`）：持有 `Item` 引用；`Identifier` 未在基类中直接定义（子类各自定义）；`__eq__` 恒 `True`；`from_nbt`/`to_nbt` 默认空实现。

**`ItemDurabilityComponent` — `minecraft:durability`**（`item.py:23-51`）

| 成员 | 说明 |
| --- | --- |
| `Damage: int` | 当前耐久损伤，默认 0 |
| `MaxDurability`（property） | 实时读取 `GameSource.ITEM[Identifier]["damage"]`；不是整数时返回 `None` |
| `from_nbt` / `to_nbt` | 读写根 `tag` 复合标签下的 `Damage`（Int） |
| `__eq__` | 同类且 `Damage` 相同 |

本类不提供“扣耐久/修复”方法，调用方直接改 `Damage`（命令 `clear` 的匹配逻辑就是读它，见 `CommandClass/sub_compiler_1.py:329-330`）。

**`ItemEnchantableComponent` — `minecraft:enchantable`**（`item.py:53-121`）

- 附魔存储在私有字典 `__Ench: Dict[str,int]` 中，没有公开的枚举接口。
- `can_add_enchantment(enchant_id, lvl) -> bool`：要求物品定义的 `can_enchant` 列表包含该附魔、`lvl <= Constants.ENCHANT[enchant_id]["max_lvl"]`、且尚未有该附魔。
- `add_enchantment(enchant_id, lvl) -> bool`：通过上述检查才写入并返回 `True`。
- `remove_enchantment(enchant_id) -> bool`：存在才删除并返回 `True`。
- `has_enchantment(enchant_id) -> bool`。
- `set_enchantment_level(enchant_id, lvl) -> bool`：直接覆盖等级；附魔名不存在或等级不在 `1..max_lvl` 返回 `False`。
- `from_nbt` 读取 `tag.ench` 列表（每项 `{id: Short, lvl: Short}`），经 `MCBELab.EnchantID` 映射成名字；`to_nbt` 反向写入 `EnchantID.index(name)`。

### 3.8 模拟器上下文绑定（`SimulatorModule` / `bind_context`）

`GameClass/sundries_type.py:5-24` 的 `bind_context(_context)` 是一个类装饰器工厂：

```python
def bind_context(_context):
    def decorator(cls):
        class Wrapped(cls):
            context = _context
            create_count = 1
            def __init__(self, *args, **kwargs):
                if self.context is None:
                    raise RuntimeError(f"{cls.__name__} not initialized with context")
                super().__init__(*args, **kwargs)
        Wrapped.__name__ = cls.__name__
        Wrapped.__doc__ = cls.__doc__
        return Wrapped
    return decorator
```

`MinecraftSimulator.SimulatorModule`（`thread.py:1064-1074`）在模拟器构造时用 `bind_context(self)` 生成四个绑定子类并挂在 `SimulatorModule` 上：

- `SimulatorModule.Entity`
- `SimulatorModule.Player`
- `SimulatorModule.ItemStack`
- `SimulatorModule.BlockPermutation`

意义：

- `Entity`/`Player`/`ItemStack` 源码里的 `context` 只是占位；**真正可用的是 `game.SimulatorModule.*` 这四个子类**。它们仍是原类的子类，`isinstance(entity, Entity)`、`isinstance(item, ItemStack)` 仍然成立。
- 绑定类通过类属性把同一个模拟器实例传给所有实例；`Entity.deserialization()`、`ItemStack.deserialization()` 等 classmethod 里使用的 `cls.context` 也来自绑定子类，所以反序列化必须通过绑定类调用（如 `game.SimulatorModule.Entity.deserialization(tag, dimension)`）。
- 直接构造原始 `Entity`/`ItemStack` 时 `self.context` 为 `None`，会在构造函数访问 `context.MinecraftWorld`/`context.GameSource` 时抛 `AttributeError`；直接调用原始类的 `deserialization` 同样会因 `cls.context` 为 `None` 失败。
- `SimulatorModule` 在 `MinecraftSimulator.__init__` 中创建（`thread.py:1293`），早于 `MinecraftWorld`、`DimensionManager` 等属性赋值；由于绑定只保存引用，构造时不会访问这些属性，运行时才使用，因此可以利用到已初始化完成的世界对象。

## 4. API 调用方法

### 4.1 导入路径

`GameClass/__init__.py` 目前只导出了 `MinecraftSimulator`，实体/物品类需要从子模块导入：

```python
from main_source.bedrock_edition.GameClass.thread import MinecraftSimulator
from main_source.bedrock_edition.GameClass.entity import (
    Entity, Player,
    EntityComponent, EntityHealthComponent, EntityEffectComponent,
    EntityRideableComponent, EntityTypeFamilyComponent, EntityWearArmorComponent,
    EntityInventoryComponent, EntityItemComponent, EntityEquippableComponent,
    EntityPropertyComponent, EntityDamageSensorComponent, EntityAABBComponent,
    EntityScaleComponent, EntityAttackComponent, EntityLootComponent,
    InputPermissionManager, LevelManager, GameModeManager, AbilityManager,
    EntityComponentManager,
)
from main_source.bedrock_edition.GameClass.item import (
    ItemStack, ItemComponent, ItemDurabilityComponent, ItemEnchantableComponent,
)
```

`CommandClass` 中常用的导入方式是 `from ..GameClass import entity as EntityDefine` 再写 `EntityDefine.EntityHealthComponent`；也可以像那样按需导入。

### 4.2 用法示例

**示例 1：召唤实体并读取组件**（需要已启动的模拟器与维度）

```python
from main_source.bedrock_edition.GameClass.thread import MinecraftSimulator
from main_source.bedrock_edition.GameClass.entity import (
    EntityHealthComponent, EntityTypeFamilyComponent,
)

def spawn_demo(game: MinecraftSimulator):
    dimension = game.DimensionManager.get_dimension("overworld")
    zombie = dimension.spawn_entity("minecraft:zombie", (0, 70, 0), (0, 0))
    health = zombie.get_component(EntityHealthComponent)
    family = zombie.get_component(EntityTypeFamilyComponent)
    return {
        "uid": zombie.UniqueID,
        "max_health": health.EffectiveMax,
        "health": health.CurrentValue,
        "is_monster": "monster" in family.Family if family else False,
    }
```

说明：`Dimension.spawn_entity(id, pos, rotation)` 会在内部用 `SimulatorModule.Entity(id)` 创建实体、设置位置与旋转、绑定 `Dimension` 并按参数登记到区块/`EntityCache`；`spawn_event` 参数可指定生成后触发的事件。和平模式（`Difficulty == 0`）下召唤含 `monster` 家族的实体还会抛出 `SummonFalidError`（`dimension.py:1093-1094`，异常名按源码拼写）。

**示例 2：造成伤害、杀死与立即移除**

```python
def damage_demo(entity):
    hit = entity.apply_damage(4.0, "entity_attack")   # 4 点伤害 = 2 颗心
    if hit:
        entity.apply_damage(100.0, "override")       # 无视免疫的强制伤害写法
    entity.kill()          # 若存在生命组件，延迟 1 刻掉落，等待 tick 死亡流程
    # entity.remove()      # 如必须立刻从世界删除（非玩家）再调用；玩家请勿依赖此方法清理
```

要点：

- `apply_damage` 返回值表示“通过了免疫/有效性检查”，不保证真的扣血（免疫窗口内可能为 `True` 但差值被扣完）。
- 伤害类型要使用 `Constants.DAMAGE_CAUSE` 中的名称（或源码逻辑中的 `override`/`self_destruct`）；命令编译器会在编译期校验。
- `kill()` 不会立即把实体移出世界；非玩家实体在后续 tick 中因 `DeathTime > 10` 才会 `remove()`。实体一旦失效，除白名单外读取属性会抛 `AttributeError`。

**示例 3：骑乘关系**

```python
from main_source.bedrock_edition.GameClass.entity import EntityRideableComponent

def ride_demo(horse, rider):
    ride = horse.get_component(EntityRideableComponent)
    if ride is None:
        return False
    if not ride.add_rider(rider):   # 内部会检查有效、座位数、家族
        return False
    # 指定乘客下车，或 ride.eject_rider() 让全部乘客下车
    ride.eject_rider(rider)
    return True
```

**示例 4：玩家背包、主手与经验**

```python
def player_demo(game: MinecraftSimulator):
    player = game.OnlinePlayer[0]

    # 主手（当前选中快捷栏槽位）物品直接取引用
    item = player.HotBar.Items[player.SelectedSlotIndex]

    # 用绑定类构造物品并放入快捷栏
    sword = game.SimulatorModule.ItemStack("minecraft:diamond_sword", 1, 0)
    enchant = sword.get_component("minecraft:enchantable")
    if enchant is not None:
        enchant.add_enchantment("sharpness", 3)
    player.HotBar.set_item(player.SelectedSlotIndex, sword)

    # 让“快捷栏选中物品 → 主手槽位”的映射立刻更新
    player.__update_mainhand__()

    # 经验、游戏模式、能力、输入权限
    player.LevelInfo.add_experience(120)
    player.GameMode.set_mode("creative")
    player.Ability["mayfly"] = True
    player.InputPermission.set_permission("jump", False)

    # 由主手/副手 + 盔甲容器直接读取
    from main_source.bedrock_edition.GameClass.entity import EntityWearArmorComponent
    wear = player.get_component(EntityWearArmorComponent, bottom=True)
    off_hand = wear.Hand.get_item(1) if wear else None
    return item, off_hand
```

要点：`player.HotBar.get_item(slot)` 默认返回深拷贝，`deepcopy=False` 才返回槽位里的原对象；`player.HotBar.Items[i]` 直接拿原引用。容器接口（`add_item`/`get_item`/`set_item`/`clear_all` 等）见 [支撑模块与通用类型](support.md)。

**示例 5：物品堆叠、复制与序列化**

```python
def item_demo(game: MinecraftSimulator):
    cls = game.SimulatorModule.ItemStack
    a = cls("minecraft:dirt", 10)
    b = cls("minecraft:dirt", 60)

    if a.compatible_with(b):
        a.stackable_with(b)        # 假设堆叠上限为 64：a 变 64，b 剩 6

    tag = a.serialization()
    restored = cls.deserialization(tag)   # 需要绑定上下文已就绪
    clone = a.copy()                      # 组件经 NBT 往返复制
    return a, b, restored, clone
```

注意：`ItemStack.deserialization` 遇到 `minecraft:air` 会返回 `None`；`Count` 使用 `np.int8`，写入超过 127 的数量会溢出（正常物品 `MaxCount` 不会超过 64，但不要凭此构造异常数据）。

**示例 6：生成物品实体并放入物品**

```python
def drop_item_demo(game: MinecraftSimulator, dimension, pos, stack):
    from main_source.bedrock_edition.GameClass.entity import EntityItemComponent

    entity = dimension.spawn_entity("minecraft:item", pos, (0, 0))
    comp = entity.get_component(EntityItemComponent)
    if comp is not None:
        comp.ItemStack = stack.copy()   # 避免与掉落来源共用同一个 ItemStack 对象
    return entity
```

这与 `Entity.__loot__()`、`Player.__loot__()` 与 `/give` 溢出掉落物品实体的做法一致（`entity.py:1163-1166`、`1531-1533`、`sub_compiler_1.py:1173-1175`）。

**示例 7：实体存档与读档**

```python
def save_load_demo(game: MinecraftSimulator, entity, dimension):
    cls = game.SimulatorModule.Entity
    tag = entity.serialization()
    restored = cls.deserialization(tag, dimension)
    return restored
```

读档后可直接 `restored.get_component(...)` / `restored.serialization_dict()`。`Entity.deserialization` 需要 `tag` 中的 `Identifier` 在 `GameSource.ENTITY` 中存在，否则返回 `None`；`enable_old_uniqueID=False` 可避免恢复旧存档的 UniqueID（结构加载时使用，见 `thread.py:952`）。

**示例 8：触发实体事件 / 设置属性 / 调制药水效果**

```python
from main_source.bedrock_edition.GameClass.entity import (
    EntityEffectComponent, EntityPropertyComponent,
)

def event_demo(entity):
    entity.trigger_event("minecraft:entity_spawned")     # 事件名以实体定义为准
    prop = entity.get_component(EntityPropertyComponent, bottom=True)
    if prop is not None and prop.has_property("my_flag"):   # 属性名需存在于实体定义
        prop.set_property("my_flag", True)
    effect = entity.get_component(EntityEffectComponent, bottom=True)
    if effect is not None:
        effect.add_effect("speed", 1, 10)                # 10 秒、等级 1
        duration_ticks = effect.get_effect_duration("speed")  # 200
    return entity
```

### 4.3 异常与边角情况

- `get_component` / `has_component` 接受组件类或字符串 Identifier；没有该组件返回 `None` / `False`，不会抛异常（但实体已失效时先触发 `__getattribute__` 的 `AttributeError`）。
- `Entity(id)` 使用未在 `GameSource.ENTITY` 声明的 ID 时不会在构造阶段报错，`trigger_spawn` 直接返回，实体没有组件；随后的行为可能很有限。建议预先校验 ID。
- `Dimension.spawn_entity` 在和平模式下召唤 `monster` 家族会抛 `SummonFalidError`。
- `ItemStack.deserialization` 可能因异常锁模式值在 `lock_mode[...]` 处抛 `IndexError`；读取损坏/跨版本的物品 NBT 时应在调用方捕获或校验。
- `Container` 的越界槽位会抛 `IndexError`，传入错误类型抛 `TypeError`，`Size` 超过 100 抛 `ValueError`（见 `sundries_type.py`）。
- `GameModeManager.query_mode` 对无效模式字符串/整数抛 `ValueError`；`set_mode` 同样会抛。
- `EntityEffectComponent.add_effect` 对负数等级/时长（`< -1`）抛 `ValueError`，未知效果名返回 `False`。
- `Player.deserialization(cache=True)` 在在线玩家列表里查不到时返回 `None`，这是“缓存命中”语义而非读档失败；读档请用 `cache=False`。

### 4.4 常见坑

1. **不要直接构造 `Entity`/`Player`/`ItemStack` 原始类**。它们依赖 `context`，原始类的 `context` 为 `None`；应使用 `SimulatorModule` 绑定的子类，或通过 `Dimension.spawn_entity()` 创建。
2. **`Identifier` 不能改**，改 ID 请新建实体/物品；`ItemStack` 则没有此限制，但改动后组件集合不会自动重新发现。
3. **组件的“覆盖”语义**：`get_component` 默认取最新组件组里的同 ID 组件；只想读基础定义里的组件时加 `bottom=True`。
4. **组件组不受支持则静默跳过**：未知组件 ID 不会报错，也不会出现在 `get_components()` 里。
5. **玩家死亡与移除不是同一回事**：玩家 `remove()` 只解除乘骑关系，不会令 `IsValid=False` 或从计分板摘除；判断某实体是否还能使用请先看 `IsValid`，失效后可用 `serialization_dict()` 做渲染数据。
6. **掉落与删除是延迟的**：`kill()` 延迟 1 刻掉落、死亡实体要等 tick 才移除；需要立即删除时显式 `remove()`。
7. **`HotBar` 与主手不同步**：直接改 `HotBar.Items` 后，主手 `wear_armor.Hand[0]` 要等玩家 tick 或显式调用 `__update_mainhand__()` 才更新。
8. **物品组件只有耐久和附魔**：`LockMode`、`Unbreakable`、`KeepOnDeath` 等是普通属性；不要把命令/JSON 中的“组件”概念直接套到 `get_component` 上。
9. **`Damage` 有两处**：物品根标签的 `ItemStack.Damage` 与耐久组件 `tag.Damage` 是两套数据；工具类命令比较耐久损伤时读的是组件，不是根 `Damage`。
10. **读档路径**：`Player` 存档中的 `HotBar` 字段当前其实写的是 `Inventory` 的内容（见“已知问题”），如果只依赖存档恢复快捷栏，需要留意。

