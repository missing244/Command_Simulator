from .compiler import CommandPerProcess
from .__private import *
from . import CompileError
import functools, string, random, math, itertools, json, copy
from typing import Dict, Union, List, Tuple, Literal, Callable
from .. import MathFunction


# ==============================================================================================
# 模块级公共工具
# ==============================================================================================

def __facing_rotation__(origin:List[float], target:List[float]) -> List[float] :
    """计算从 origin 指向 target 的 (yaw, pitch)（单位：度）。"""
    direction = MathFunction.Vector3(target[0] - origin[0], target[1] - origin[1], target[2] - origin[2])
    yaw, pitch = direction.to_minecraft_rotation()
    return [float(yaw), float(pitch)]

def __facing_angle__(context:CommandContext, game:MinecraftSimulator, facing_get, facing_type:str, origin:List[float]) :
    """
    统一解析 facing 参数（坐标 / 实体选择器 / 旋转角）。
    :return: (rotation, error_message)，两者至少有一个为 None
    """
    if facing_get is None : return (None, None)
    if facing_type == "rotation" : return ([float(i) for i in facing_get(context)], None)
    if facing_type == "pos" : return (__facing_rotation__(origin, [float(i) for i in facing_get(context)]), None)

    entity_list:List[Entity] = facing_get(context, game)
    if not entity_list : return (None, "没有与目标选择器匹配的目标")
    return (__facing_rotation__(origin, [float(i) for i in entity_list[0].Pos]), None)


class scriptevent :
    """
    /scriptevent <消息ID: 命名空间:名称> <消息>

    本模拟器没有脚本引擎，只做"仅模拟"反馈。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        message_id = pre_process.args["Message_ID"][0]
        token_index = pre_process.args_token_index["Message_ID"][0]
        if ":" not in message_id :
            raise CompileError("需要提供自定义命名空间", token_index[0], token_index[0])
        if message_id[0:10] == "minecraft:" :
            raise CompileError("需要提供非minecraft的自定义命名空间", token_index[0], token_index[0])

        return functools.partial(cls.run, s=command, message_id=message_id,
            message=pre_process.args["Message"][0])

    def run(context:CommandContext, game:MinecraftSimulator, s:str, message_id:str, message:str) :
        temp = string.Template("已发送脚本事件（仅模拟）").substitute()
        return CommandResult(True, s, temp, [context])

class structure :
    """
    /structure save <名称> <起点> <终点> [是否包含实体] [memory|disk] [是否包含方块]
    /structure load <名称> <起点> [旋转] [镜像] [动画模式] [动画秒数]
        [是否包含实体] [是否包含方块] [是否含水] [完整度] [种子]
    /structure delete <名称>

    全部走 MinecraftSimulator.StructureManage 的 API：
        create_structure / set_structure / get_structure / place_structure / __delitem__
    记录：
        * save 写 BlockOP(op 20, 起点, 终点)；
        * load 写 BlockOP(op 21, 起点, 旋转角度, 镜像码, 名称)，
          放置出来的实体按 EntityOP(op 2 = summon) 记录。
    已知限制：
        * place_structure 不支持动画，animationMode / animationSeconds 被忽略；
        * waterlogged 与 CommonStructure.contain_index 不处理。
    """

    # 与旧实现一致的区域上限（x/z 最多 64 格，y 最多 320 格）
    MAX_SIZE = (64, 320, 64)

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        model = pre_process.args["Model"][0]
        name = Quotation_String_Transfor(pre_process.args["Structure_Name"][0])

        if model == "save" :
            positions = pre_process.positions
            if len(positions) < 2 : raise CompileError("structure save 需要起点与终点坐标")
            return functools.partial(cls.save, s=command, name=name,
                start_pos=positions[0], end_pos=positions[1],
                save_mode = pre_process.args.get("Save_Mode", ("memory", ))[0],
                has_entity = pre_process.args.get("IncludeEntities", ("true", ))[0] == "true",
                has_block = pre_process.args.get("IncludeBlocks", ("true", ))[0] == "true")

        if model == "load" :
            positions = pre_process.positions
            if not positions : raise CompileError("structure load 需要起点坐标")
            seed = pre_process.args.get("Seed", (None, ))[0]
            return functools.partial(cls.load, s=command, name=name, start_pos=positions[0],
                rotation = pre_process.args.get("Rotation", ("0_degrees", ))[0],
                mirror = pre_process.args.get("Mirror", ("none", ))[0],
                has_entity = pre_process.args.get("Include_Entities", ("true", ))[0] == "true",
                has_block = pre_process.args.get("Include_Blocks", ("true", ))[0] == "true",
                integrity = float(pre_process.args.get("Integrity", (100.0, ))[0]),
                seed = Quotation_String_Transfor(seed) if seed is not None else None)

        return functools.partial(cls.delete, s=command, name=name)

    def save(context:CommandContext, game:MinecraftSimulator, s:str, name:str, start_pos:PosCallFunction,
            end_pos:PosCallFunction, save_mode:Literal["disk", "memory"]="memory",
            has_entity:bool=True, has_block:bool=True) :
        start = [math.floor(i) for i in start_pos(context)]
        end = [math.floor(i) for i in end_pos(context)]
        for index in range(3) :
            if start[index] > end[index] : start[index], end[index] = end[index], start[index]

        area = [end[index] - start[index] + 1 for index in range(3)]
        for index in range(3) :
            if not(0 < area[index] <= structure.MAX_SIZE[index]) :
                temp = string.Template("区域$pos1 ~ $pos2超过64*320*64大小").substitute(
                    pos1 = tuple(start), pos2 = tuple(end))
                return CommandResult(False, s, temp, [context])

        from ..GameClass.dimension import UnloadedChunksError
        try : structure_obj = game.StructureManage.create_structure(context.dimension, start, end,
            include_blocks=has_block, include_entities=has_entity)
        except (UnloadedChunksError, ValueError) as structure_error :
            return CommandResult(False, s, str(structure_error), [context])

        try : game.StructureManage.set_structure(name, structure_obj, save_mode)
        except Exception as save_error :
            return CommandResult(False, s, "保存结构失败：%s" % save_error, [context])

        temp = string.Template("区域$pos1 ~ $pos2内保存为结构 $name（$mode）").substitute(
            pos1 = tuple(start), pos2 = tuple(end), name = name,
            mode = "写入磁盘" if save_mode == "disk" else "仅内存")
        return CommandResult(True, s, temp, [context]).set_affected_blocks(
            (20, start[0], start[1], start[2], end[0], end[1], end[2], name))

    def load(context:CommandContext, game:MinecraftSimulator, s:str, name:str, start_pos:PosCallFunction,
             rotation:Literal["0_degrees", "90_degrees", "180_degrees", "270_degrees"]="0_degrees",
             mirror:Literal["none", "x", "z", "xz"]="none",
             has_entity:bool=True, has_block:bool=True,
             integrity:float=100.0, seed:str=None) :
        if name not in game.StructureManage :
            return CommandResult(False, s, "不存在结构 %s" % name, [context])

        structure_obj = game.StructureManage.get_structure(name)
        if structure_obj is None : return CommandResult(False, s, "不存在结构 %s" % name, [context])

        start = [math.floor(i) for i in start_pos(context)]
        height_min, height_max = context.dimension.HeightMin, context.dimension.HeightMax
        if not(height_min <= start[1] < height_max) :
            return CommandResult(False, s, "无法在%s位置加载结构" % (tuple(start), ), [context])

        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError
        try :
            entity_list = game.StructureManage.place_structure(name, context.dimension, start,
                rotation = rotation, mirror = mirror,
                include_entities = has_entity, include_blocks = has_block,
                integrity = integrity, seed = seed)
        except (UnloadedChunksError, IllegalPositionError) as position_error :
            return CommandResult(False, s, str(position_error), [context])
        except ValueError as value_error :
            return CommandResult(False, s, str(value_error), [context])

        temp = string.Template("已在$pos1加载结构 $name").substitute(
            pos1 = tuple(start), name = name)
        # 旋转/镜像都按枚举码记录：旋转 0/1/2/3 = 0/90/180/270 度，镜像 0/1/2/3 = none/x/z/xz
        rotation_code = {"0_degrees":0, "90_degrees":1, "180_degrees":2, "270_degrees":3}.get(rotation, 0)
        mirror_code = {"none":0, "x":1, "z":2, "xz":3}.get(mirror, 0)
        result = CommandResult(True, s, temp, [context]).set_affected_blocks(
            (21, start[0], start[1], start[2], name, rotation_code, mirror_code))
        if entity_list : result.set_affected_entities(entity_list, 2)      # 结构内实体 = summon
        return result

    def delete(context:CommandContext, game:MinecraftSimulator, s:str, name:str) :
        if name not in game.StructureManage :
            return CommandResult(False, s, "不存在结构 %s" % name, [context])

        del game.StructureManage[name]
        temp = string.Template("已删除结构 $name").substitute(name = name)
        return CommandResult(True, s, temp, [context])

class stopsound :
    """
    /stopsound <目标: 玩家选择器> [声音ID]

    本模拟器没有声音播放栈，只做"仅模拟"反馈。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_player_only_selector
        command = pre_process.parser_result.command
        entity_func:SelectorCallFunction = pre_process.selectors[0]
        func_token_index = pre_process.selectors_token_index[0]
        if not is_player_only_selector(entity_func) :
            raise CompileError("选择器是非玩家类型", func_token_index[0], func_token_index[0])

        sound_name = pre_process.args.get("Sound_Type", (None, ))[0]
        if sound_name is not None and sound_name not in _game.GameSource.SOUND :
            token_index = pre_process.args_token_index["Sound_Type"][0]
            raise CompileError("不存在的声音ID：%s" % sound_name, token_index[0], token_index[0])

        return functools.partial(cls.run, s=command, entity_get=entity_func)

    def run(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        player = ", ".join(str(i) for i in entity_list)
        temp = string.Template("以下玩家已停止播放声音:\n$players").substitute(players=player)
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

class summon_1_0_0 :
    """
    /summon <实体ID> [坐标] [事件] [名称]        （1.19.70 及更早的语法树）

    该分支不支持 facing 参数（facing 属于 1.19.80 及以上的语法树）。
    """

    VERSION = (0, 0, 0)

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        entity_id = pre_process.args["Entity_Type"][0]
        entity_id = entity_id if ":" in entity_id else "minecraft:%s" % entity_id
        token_index = pre_process.args_token_index["Entity_Type"][0]
        if entity_id not in _game.GameSource.ENTITY :
            raise CompileError("不存在的实体ID：%s" % entity_id, token_index[0], token_index[0])
        if not _game.GameSource.ENTITY[entity_id]["description"].get("is_summonable", True) :
            raise CompileError("不能被召唤的实体ID：%s" % entity_id, token_index[0], token_index[0])

        entity_name = pre_process.args.get("Entity_Name", (None, ))[0]
        return functools.partial(cls.run, s=command, entity_id=entity_id,
            pos_get = pre_process.positions[0] if pre_process.positions else None,
            entity_event = pre_process.args.get("Entity_Event", (None, ))[0],
            entity_name = Quotation_String_Transfor(entity_name) if entity_name is not None else None)

    def run(context:CommandContext, game:MinecraftSimulator, s:str, entity_id:str, pos_get:PosCallFunction=None,
            entity_event:str=None, entity_name:str=None) :
        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError, SummonFalidError
        summon_pos = [float(i) for i in pos_get(context)] if pos_get is not None else [float(i) for i in context.location]
        try : entity = context.dimension.spawn_entity(entity_id, summon_pos, (0, 0), entity_event)
        except (UnloadedChunksError, IllegalPositionError, SummonFalidError) as spawn_error :
            return CommandResult(False, s, str(spawn_error), [context])
        if entity_name : entity.CustomName = entity_name

        temp = string.Template("成功召唤了实体 $name").substitute(name=str(entity))
        return CommandResult(True, s, temp, [context]).set_affected_entities([entity], 2)

class summon_1_70_0 :
    """
    /summon <实体ID> [坐标] [旋转|facing <坐标|选择器>] [事件] [名称]     （1.19.80 及以上的语法树）
    """

    VERSION = (1, 19, 80)

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_single_entity_selector
        command = pre_process.parser_result.command
        entity_id = pre_process.args["Entity_Type"][0]
        entity_id = entity_id if ":" in entity_id else "minecraft:%s" % entity_id
        token_index = pre_process.args_token_index["Entity_Type"][0]
        if entity_id not in _game.GameSource.ENTITY :
            raise CompileError("不存在的实体ID：%s" % entity_id, token_index[0], token_index[0])
        if not _game.GameSource.ENTITY[entity_id]["description"].get("is_summonable", True) :
            raise CompileError("不能被召唤的实体ID：%s" % entity_id, token_index[0], token_index[0])

        facing_get, facing_type = None, None
        if "facing" in pre_process.args.get("Argument", ()) :
            if len(pre_process.positions) > 1 : facing_get, facing_type = pre_process.positions[1], "pos"
            elif pre_process.selectors :
                func_token_index = pre_process.selectors_token_index[-1]
                if not is_single_entity_selector(pre_process.selectors[-1]) :
                    raise CompileError("选择器是非单目标类型", func_token_index[0], func_token_index[0])
                facing_get, facing_type = pre_process.selectors[-1], "entity"
        elif pre_process.rotations : facing_get, facing_type = pre_process.rotations[0], "rotation"

        entity_name = pre_process.args.get("Entity_Name", (None, ))[0]
        return functools.partial(cls.run, s=command, entity_id=entity_id,
            pos_get = pre_process.positions[0] if pre_process.positions else None,
            facing_get = facing_get, facing_type = facing_type,
            entity_event = pre_process.args.get("Entity_Event", (None, ))[0],
            entity_name = Quotation_String_Transfor(entity_name) if entity_name is not None else None)

    def run(context:CommandContext, game:MinecraftSimulator, s:str, entity_id:str, pos_get:PosCallFunction=None,
            facing_get=None, facing_type:str=None, entity_event:str=None, entity_name:str=None) :
        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError, SummonFalidError
        summon_pos = [float(i) for i in pos_get(context)] if pos_get is not None else [float(i) for i in context.location]
        rotation, error = __facing_angle__(context, game, facing_get, facing_type, summon_pos)
        if error is not None : return CommandResult(False, s, error, [context])

        try : entity = context.dimension.spawn_entity(entity_id, summon_pos,
            rotation if rotation is not None else (0, 0), entity_event)
        except (UnloadedChunksError, IllegalPositionError, SummonFalidError) as spawn_error :
            return CommandResult(False, s, str(spawn_error), [context])
        if entity_name : entity.CustomName = entity_name

        temp = string.Template("成功在 $pos 召唤了\n实体 $name $rotate").substitute(
            pos = tuple("%.4f" % float(i) for i in entity.Pos), name=str(entity),
            rotate = tuple(round(float(i), 4) for i in entity.Rotation))
        return CommandResult(True, s, temp, [context]).set_affected_entities([entity], 2)

class tag :
    """
    /tag <目标: 选择器> add <标签>
    /tag <目标: 选择器> remove <标签>
    /tag <目标: 选择器> list

    注：语法树里 list 分支的 token 类型是 Command（会落进 args["Command"]），
        add/remove 分支才是 Argument。
    """

    MAX_TAG_COUNT = 32767

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        entity_func:SelectorCallFunction = pre_process.selectors[0]

        if "Argument" in pre_process.args :
            tag_name = Quotation_String_Transfor(pre_process.args["Tag"][0])
            if pre_process.args["Argument"][0] == "add" :
                return functools.partial(cls.add, s=command, entity_get=entity_func, tag_name=tag_name)
            return functools.partial(cls.remove, s=command, entity_get=entity_func, tag_name=tag_name)

        return functools.partial(cls.list, s=command, entity_get=entity_func)

    def add(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction, tag_name:str) :
        entity_list:List[Entity] = entity_get(context, game)
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        success_list, faild_list = [], []
        for entity in entity_list :
            if tag_name in entity.Tags or len(entity.Tags) >= tag.MAX_TAG_COUNT :
                faild_list.append(str(entity)) ; continue
            entity.Tags.add(tag_name)
            success_list.append(str(entity))

        success = string.Template("$text:\n$entity")
        result_str = string.Template("$success$is_line$faild").substitute(
        success = success.substitute(text="以下实体成功添加了标签", entity=", ".join(success_list)) if success_list else "",
        is_line = "\n" if success_list and faild_list else "",
        faild = success.substitute(text="以下实体无法添加标签", entity=", ".join(faild_list)) if faild_list else "")
    
        return CommandResult(bool(success_list), s, result_str, [context]).set_affected_entities(entity_list)

    def remove(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction, tag_name:str) :
        entity_list:List[Entity] = entity_get(context, game)
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        success_list, faild_list = [], []
        for entity in entity_list :
            if tag_name not in entity.Tags :
                faild_list.append(str(entity)) ; continue
            entity.Tags.discard(tag_name)
            success_list.append(str(entity))

        success = string.Template("$text:\n$entity")
        result_str = string.Template("$success$is_line$faild").substitute(
        success = success.substitute(text="以下实体成功删除了标签", entity=", ".join(success_list)) if success_list else "",
        is_line = "\n" if success_list and faild_list else "",
        faild = success.substitute(text="以下实体无法删除标签", entity=", ".join(faild_list)) if faild_list else "")
        return CommandResult(bool(success_list), s, result_str, [context]).set_affected_entities(entity_list)

    def list(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction) :
        entity_list:List[Entity] = entity_get(context, game)
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        temp = string.Template("$entity -> $tags")
        text = string.Template("以下实体打印标签：\n$success").substitute(
            success = "\n".join(temp.substitute(entity=str(i), tags=", ".join(sorted(i.Tags))) for i in entity_list))
        return CommandResult(True, s, text, [context]).set_affected_entities(entity_list)

class teleport :
    """
    /teleport <目的地: 目标> [true|false] [true|false]                   （传送命令执行者）
    /teleport <受害者: 目标> <目的地: 目标> [true|false] [true|false]
    /teleport <目的地: 坐标> [yRot] [xRot] [true|false] [true|false]
    /teleport <目的地: 坐标> facing <坐标|目标> [true|false] [true|false]
    /teleport <受害者: 目标> <目的地: 坐标> [yRot] [xRot] [true|false] [true|false]
    /teleport <受害者: 目标> <目的地: 坐标> facing <坐标|目标> [true|false] [true|false]

    朝向同步规则（与基岩版一致）：
        - 目的地是实体     → 水平旋转角与该实体一致，垂直旋转角归零；
        - 目的地是坐标     → 未给 rotation / facing 时保留原朝向；
        - facing 坐标|实体 → 朝向由目的地坐标指向目标；
        - [yRot] [xRot]    → 使用给定角度，相对角度以被传送实体自身的朝向为基准。

    传送本身交给 Dimension.teleport_entity 处理：checkForBlocks 传给它做碰撞箱检查；
    forceProvidedPositionOnDimensionChange 只解析、不生效；
    目的地选择器匹配到多个目标时取第一个。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_single_entity_selector
        command = pre_process.parser_result.command
        tokens = pre_process.parser_result.tokens
        selectors, positions, rotations = pre_process.selectors, pre_process.positions, pre_process.rotations

        check = pre_process.args.get("Check_For_Blocks", (None, ))[0]
        check_block = (check == "true") if check is not None else None
        has_facing = "facing" in pre_process.args.get("Argument", ())

        def build_facing(position_count:int, selector_index:int) :
            """返回 (facing_callable, facing_type)。"""
            if not has_facing : return (rotations[0], "rotation") if rotations else (None, None)
            if len(positions) > position_count : return (positions[position_count], "pos")
            if len(selectors) > selector_index :
                func_token_index = pre_process.selectors_token_index[selector_index]
                if not is_single_entity_selector(selectors[selector_index]) :
                    raise CompileError("选择器是非单目标类型", func_token_index[0], func_token_index[0])
                return (selectors[selector_index], "entity")
            return (None, None)

        # 分支一：第一个参数是选择器 —— 既有可能是待传送目标，也有可能是目的地实体
        if tokens[1]["type"] in ("Selector", "Player_Name") :
            victim_func:SelectorCallFunction = selectors[0]
            if positions :
                facing_get, facing_type = build_facing(1, 1)
                return functools.partial(cls.tp_entity_pos, s=command, victim_get=victim_func,
                    pos_get=positions[0], facing_get=facing_get, facing_type=facing_type, check_block=check_block)

            if len(selectors) > 1 :
                return functools.partial(cls.tp_entity_entity, s=command, victim_get=victim_func,
                    destination_get=selectors[1], check_block=check_block)

            return functools.partial(cls.tp_self_entity, s=command, destination_get=victim_func, check_block=check_block)

        # 分支二：第一个参数是坐标 —— 传送命令执行者
        if not positions : raise CompileError("teleport 缺少目标坐标")
        facing_get, facing_type = build_facing(1, 0)
        return functools.partial(cls.tp_self_pos, s=command, pos_get=positions[0],
            facing_get=facing_get, facing_type=facing_type, check_block=check_block)

    @staticmethod
    def __teleport__(context:CommandContext, game:MinecraftSimulator, s:str, victim_list:List[Entity],
            dimension:Dimension, pos:List[float], rotation=None, check_block:bool=False) -> CommandResult :
        """
        依次把 victim_list 传送到 dimension 的 pos 上。
        rotation：None 保留原朝向 / [yaw, pitch] 固定朝向 / 可调用对象（相对角度需按每个实体自身朝向求值）
        """
        success_list, failed_list = [], []
        dimension_id = CommandContext.DIMENSION_ID_MAP.get(dimension.Identifier, 0)
        for victim in victim_list :
            angle = rotation(context.with_rotation(victim.Rotation)) if callable(rotation) else rotation
            if dimension.teleport_entity(victim, pos, dimension, angle, check_blocks=bool(check_block)) :
                success_list.append(victim)
            else : failed_list.append(victim)

        pos_text = tuple("%.4f" % float(i) for i in pos)
        temp = string.Template("$success$is_line$faild").substitute(
            success = "已将下列实体传送至%s:\n%s" % (pos_text, ", ".join(str(i) for i in success_list)) if success_list else "",
            is_line = "\n" if success_list and failed_list else "",
            faild = "无法将下列实体传送至%s（目标位置被阻挡或实体已失效）:\n%s" % (
                pos_text, ", ".join(str(i) for i in failed_list)) if failed_list else "")

        result = CommandResult(bool(success_list), s, temp, [context])
        for victim in success_list :
            result.set_affected_entities([victim], 4, [dimension_id, float(pos[0]), float(pos[1]), float(pos[2])])
        return result

    def tp_self_pos(context:CommandContext, game:MinecraftSimulator, s:str, pos_get:PosCallFunction,
        facing_get=None, facing_type:str=None, check_block:bool=None) :
        victim = context.executer
        if not isinstance(victim, Entity) : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        tp_pos = [float(i) for i in pos_get(context)]
        angle = facing_get
        if facing_type in ("pos", "entity") :
            angle, error = __facing_angle__(context, game, facing_get, facing_type, tp_pos)
            if error is not None : return CommandResult(False, s, error, [context])

        return teleport.__teleport__(context, game, s, [victim], context.dimension, tp_pos, angle, check_block)

    def tp_self_entity(context:CommandContext, game:MinecraftSimulator, s:str, destination_get:SelectorCallFunction,
                       check_block:bool=None) :
        victim = context.executer
        if not isinstance(victim, Entity) : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        destination_list:List[Entity] = destination_get(context, game)
        if not destination_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        destination = destination_list[0]
        return teleport.__teleport__(context, game, s, [victim], destination.Dimension,
            [float(i) for i in destination.Pos], [float(destination.Rotation[0]), 0.0], check_block)

    def tp_entity_entity(context:CommandContext, game:MinecraftSimulator, s:str, victim_get:SelectorCallFunction,
                         destination_get:SelectorCallFunction, check_block:bool=None) :
        victim_list:List[Entity] = victim_get(context, game)
        if not victim_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        destination_list:List[Entity] = destination_get(context, game)
        if not destination_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        destination = destination_list[0]
        return teleport.__teleport__(context, game, s, victim_list, destination.Dimension,
            [float(i) for i in destination.Pos], [float(destination.Rotation[0]), 0.0], check_block)

    def tp_entity_pos(context:CommandContext, game:MinecraftSimulator, s:str, victim_get:SelectorCallFunction,
                      pos_get:PosCallFunction, facing_get=None, facing_type:str=None, check_block:bool=None) :
        victim_list:List[Entity] = victim_get(context, game)
        if not victim_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        tp_pos = [float(i) for i in pos_get(context)]
        angle = facing_get
        if facing_type in ("pos", "entity") :
            angle, error = __facing_angle__(context, game, facing_get, facing_type, tp_pos)
            if error is not None : return CommandResult(False, s, error, [context])

        return teleport.__teleport__(context, game, s, victim_list, context.dimension, tp_pos, angle, check_block)

class tellraw :
    """
    /tellraw <目标: 玩家选择器> <rawtext JSON>

    JSON 由 pre_process.json_and_text 中的 Rawtext_Compiler 编译，运行期得到纯文本。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_player_only_selector
        command = pre_process.parser_result.command
        entity_func:SelectorCallFunction = pre_process.selectors[0]
        func_token_index = pre_process.selectors_token_index[0]
        if not is_player_only_selector(entity_func) :
            raise CompileError("选择器是非玩家类型", func_token_index[0], func_token_index[0])
        if not pre_process.json_and_text : raise CompileError("tellraw 缺少 rawtext JSON 参数")

        return functools.partial(cls.run, s=command, entity_get=entity_func, rawtext=pre_process.json_and_text[0])

    def run(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction, rawtext) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        temp = string.Template("已为以下玩家显示聊天栏信息：$player\n$msg").substitute(
            player = ", ".join(str(i) for i in entity_list), msg=rawtext(context, game))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

class testfor :
    """
    /testfor <目标: 选择器>
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        return functools.partial(cls.run, s=command, entity_get=pre_process.selectors[0])

    def run(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction) :
        entity_list:List[Entity] = entity_get(context, game)
        if not entity_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        group:Dict[Tuple[str, str], int] = {}
        for entity in entity_list :
            key = (entity.Identifier, str(entity))
            group[key] = group.get(key, 0) + 1
        temp = string.Template("发现了 $count 个实体：\n$detail").substitute(
            count = len(entity_list),
            detail = "\n".join("(%s, %s) -> %d" % (key[0], key[1], count) for key, count in group.items()))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

class testforblock :
    """
    /testforblock <坐标> <方块ID> [方块状态|数据值]

    方块条件由 pre_process.blocks 中的 Condition_Block_Compiler 编译成 test_block(permutation) -> bool。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        if not pre_process.positions : raise CompileError("testforblock 缺少坐标参数")
        if not pre_process.blocks : raise CompileError("testforblock 缺少方块参数")

        return functools.partial(cls.run, s=command, pos_get=pre_process.positions[0], block_test=pre_process.blocks[0])

    def run(context:CommandContext, game:MinecraftSimulator, s:str, pos_get:PosCallFunction, block_test:BlockConditionCall) :
        from ..GameClass.dimension import UnloadedChunksError
        test_pos = [math.floor(i) for i in pos_get(context)]

        height = Constants.DIMENSION_INFO[context.dimension.Identifier]["height"]
        if not(height[0] <= test_pos[1] < height[1]) :
            return CommandResult(False, s, "%s处于世界之外" % (tuple(test_pos), ), [context])

        try : permutation = context.dimension.get_block_permutation(test_pos)
        except UnloadedChunksError :
            return CommandResult(False, s, "起始区域%s为未加载的区块" % (tuple(test_pos), ), [context])

        if not block_test(permutation) :
            return CommandResult(False, s, "%s方块与目标方块不相同" % (tuple(test_pos), ), [context])

        return CommandResult(True, s, "%s方块测试成功" % (tuple(test_pos), ), [context])

class testforblocks :
    """
    /testforblocks <起点1> <终点1> <目标起点> [masked|all]

    逐方块比较两个区域，判定标准：
        1. block_index —— 方块在 Dimension.Permutations 调色板中的下标（等价于"方块+状态"完全一致）；
        2. BlockComponent —— 容器、命令方块等组件的 NBT 数据。
    比较逻辑集中在 __same_block__ 里；masked 模式下跳过源区域的空气。
    """

    MAX_VOLUME = 524288

    @staticmethod
    def __same_block__(dimension:Dimension, pos_a:Tuple[int, int, int], pos_b:Tuple[int, int, int]) -> bool :
        """
        比较两个位置的方块是否一致：先比 block_index（维度调色板下标），再比所有 BlockComponent 导出的 NBT 数据。
        """
        from ..GameClass import nbt

        block_a = dimension.get_block(pos_a)
        block_b = dimension.get_block(pos_b)
        if block_a is None or block_b is None : return False

        # 1) block Permutation相同才算同一个方块（含方块状态）
        if block_a.Permutation != block_b.Permutation : return False

        # 2) BlockComponent：组件种类必须一致，且各自导出的 NBT 数据要完全相同
        component_a = {comp.Identifier : comp for comp in block_a.get_components()}
        component_b = {comp.Identifier : comp for comp in block_b.get_components()}
        if set(component_a) != set(component_b) : return False

        def flatten(tag) :
            """把 NBT 标签展开成可比较的 python 结构（dict / list / 标量）。"""
            if hasattr(tag, "items") : return {key : flatten(value) for key, value in tag.items()}
            if hasattr(tag, "__iter__") and not isinstance(tag, (str, bytes)) :
                return [flatten(item) for item in tag]
            return getattr(tag, "value", tag)

        for identifier, comp_a in component_a.items() :
            data_a, data_b = nbt.TAG_Compound(), nbt.TAG_Compound()
            comp_a.to_nbt(data_a)
            component_b[identifier].to_nbt(data_b)
            if flatten(data_a) != flatten(data_b) : return False
        return True

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        if len(pre_process.positions) < 3 : raise CompileError("testforblocks 需要三组坐标")
        return functools.partial(cls.run, s=command, start1=pre_process.positions[0],
            end1=pre_process.positions[1], start2=pre_process.positions[2],
            mask_mode = pre_process.args.get("Model", ("all", ))[0])

    def run(context:CommandContext, game:MinecraftSimulator, s:str, start1:PosCallFunction, end1:PosCallFunction,
            start2:PosCallFunction, mask_mode:Literal["all", "masked"]="all", max_block:int=MAX_VOLUME) :
        from ..GameClass.dimension import UnloadedChunksError, IllegalPositionError
        start_pos1 = [math.floor(i) for i in start1(context)]
        end_pos1 = [math.floor(i) for i in end1(context)]
        for index in range(3) :
            if start_pos1[index] > end_pos1[index] : start_pos1[index], end_pos1[index] = end_pos1[index], start_pos1[index]
        start_pos2 = [math.floor(i) for i in start2(context)]
        end_pos2 = [start_pos2[index] + end_pos1[index] - start_pos1[index] for index in range(3)]

        height_min, height_max = context.dimension.HeightMin, context.dimension.HeightMax
        for name, pos in (("起始位置", start_pos1), ("结束位置", end_pos1),
                          ("目标起始位置", start_pos2), ("目标结束位置", end_pos2)) :
            if not(height_min <= pos[1] < height_max) :
                return CommandResult(False, s, "%s%s处于世界之外" % (name, tuple(pos)), [context])

        volume = [end_pos1[index] - start_pos1[index] + 1 for index in range(3)]
        if volume[0] * volume[1] * volume[2] > max_block :
            return CommandResult(False, s, "区域大小超过%s个方块" % max_block, [context])

        same_count = 0
        for offset in itertools.product(range(volume[0]), range(volume[1]), range(volume[2])) :
            pos_a = (start_pos1[0] + offset[0], start_pos1[1] + offset[1], start_pos1[2] + offset[2])
            pos_b = (start_pos2[0] + offset[0], start_pos2[1] + offset[1], start_pos2[2] + offset[2])
            try :
                if mask_mode == "masked" and \
                    context.dimension.get_block_permutation(pos_a).name == "minecraft:air" : continue
                same = testforblocks.__same_block__(context.dimension, pos_a, pos_b)
            except (UnloadedChunksError, IllegalPositionError) :
                return CommandResult(False, s, "区域%s ~ %s为未加载的区块" % (
                    tuple(start_pos1), tuple(end_pos1)), [context])

            if not same :
                return CommandResult(False, s, "区域%s ~ %s内存在不相同的方块" % (
                    tuple(start_pos2), tuple(end_pos2)), [context])
            same_count += 1

        temp = string.Template("在$start ~ $end存在$count个相同方块").substitute(
            start=tuple(start_pos2), end=tuple(end_pos2), count=same_count)
        return CommandResult(same_count >= 0, s, temp, [context])

class tickingarea :
    """
    /tickingarea add <起点> <终点> [名称] [true|false]
    /tickingarea add circle <中心> <半径 1~4> [名称] [true|false]
    /tickingarea list [all-dimensions]
    /tickingarea remove <名称|坐标>
    /tickingarea remove_all
    /tickingarea preload <名称|坐标> [true|false]

    数据存放在 Dimension.TickingArea（TickingAreaManager，每维度最多 10 个），坐标按区块存储。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        argument = pre_process.args["Argument"][0]

        if argument == "add" :
            name = pre_process.args.get("Tickingarea_Name", (None, ))[0]
            name = Quotation_String_Transfor(name) if name is not None else None
            preload = pre_process.args.get("Preload", ("false", ))[0] == "true"
            if pre_process.args.get("Model", (None, ))[0] == "circle" :
                radius = pre_process.args["Radius"][0]
                if not(1 <= radius <= 4) :
                    token_index = pre_process.args_token_index["Radius"][0]
                    raise CompileError("区块半径只能在 1~4 范围内", token_index[0], token_index[0])
                return functools.partial(cls.add_circle, s=command, from_pos=pre_process.positions[0],
                    radius=radius, name=name, preload=preload)
            if len(pre_process.positions) < 2 : raise CompileError("tickingarea add 需要起点与终点坐标")
            return functools.partial(cls.add_area, s=command, from_pos=pre_process.positions[0],
                to_pos=pre_process.positions[1], name=name, preload=preload)

        if argument == "list" :
            return functools.partial(cls.print_area, s=command, print_all=("All_Dimensions" in pre_process.args))

        if argument == "remove_all" :
            return functools.partial(cls.remove_area, s=command, remove_all=True)

        if argument == "remove" :
            if "Tickingarea_Name" in pre_process.args :
                return functools.partial(cls.remove_area, s=command,
                    name=Quotation_String_Transfor(pre_process.args["Tickingarea_Name"][0]))
            return functools.partial(cls.remove_area, s=command, pos_get=pre_process.positions[0])

        if argument == "preload" :
            preload = pre_process.args.get("Preload", (None, ))[0]
            if "Tickingarea_Name" in pre_process.args :
                return functools.partial(cls.preload_set, s=command,
                    name=Quotation_String_Transfor(pre_process.args["Tickingarea_Name"][0]),
                    preload = None if preload is None else (preload == "true"))
            return functools.partial(cls.preload_set, s=command, pos_get=pre_process.positions[0],
                preload = None if preload is None else (preload == "true"))

        raise CompileError("未知的 tickingarea 参数：%s" % argument)

    @staticmethod
    def __find_free_name__(manager) -> str :
        for index in range(manager.MaxAreaCount) :
            name = "Area%s" % index
            if not manager.has_tickingarea(name) : return name
        return None

    @staticmethod
    def __add_area__(context:CommandContext, game:MinecraftSimulator, name:str, creator) :
        """返回 (名称, 错误信息)。"""
        manager = context.dimension.TickingArea
        if not manager.has_capacity() : return (None, "常加载区块数量已达到最大值10个")
        if name is not None and manager.has_tickingarea(name) : return (None, "已存在常加载区块 %s" % name)

        if name is None :
            name = tickingarea.__find_free_name__(manager)
            if name is None : return (None, "常加载区块数量已达到最大值10个")

        creator(name)
        return (name, None)

    def add_circle(context:CommandContext, game:MinecraftSimulator, s:str, from_pos:PosCallFunction, radius:int,
                   name:str=None, preload:bool=False) :
        start_pos = [math.floor(i) for i in from_pos(context)]
        def creator(identifier:str) :
            context.dimension.TickingArea.create_circle(identifier, start_pos, radius, preload)
        name, error = tickingarea.__add_area__(context, game, name, creator)
        if error is not None : return CommandResult(False, s, error, [context])

        temp = string.Template("成功添加了常加载区块 $name").substitute(name=name)
        return CommandResult(True, s, temp, [context])

    def add_area(context:CommandContext, game:MinecraftSimulator, s:str, from_pos:PosCallFunction,
                 to_pos:PosCallFunction, name:str=None, preload:bool=False) :
        start_pos = [math.floor(i) for i in from_pos(context)]
        end_pos = [math.floor(i) for i in to_pos(context)]
        for index in range(3) :
            if start_pos[index] > end_pos[index] : start_pos[index], end_pos[index] = end_pos[index], start_pos[index]

        chunk_count = (abs(end_pos[0] // 16 - start_pos[0] // 16) + 1) * (abs(end_pos[2] // 16 - start_pos[2] // 16) + 1)
        if chunk_count > 100 : return CommandResult(False, s, "常加载区块内记录的区块数量大于100个", [context])

        def creator(identifier:str) :
            context.dimension.TickingArea.create_square(identifier, start_pos, end_pos, preload)
        name, error = tickingarea.__add_area__(context, game, name, creator)
        if error is not None : return CommandResult(False, s, error, [context])

        temp = string.Template("成功添加了常加载区块 $name").substitute(name=name)
        return CommandResult(True, s, temp, [context])

    @staticmethod
    def __match_chunk__(area:dict, chunk_pos:Tuple[int, int]) -> bool :
        return area["StartPos"][0] <= chunk_pos[0] <= area["EndPos"][0] and \
               area["StartPos"][1] <= chunk_pos[1] <= area["EndPos"][1]

    def print_area(context:CommandContext, game:MinecraftSimulator, s:str, print_all:bool=False) :
        temp_square = string.Template("维度 $dimension 常加载区块 $name : $pos1 ~ $pos2")
        temp_circle = string.Template("维度 $dimension 常加载区块 $name : 半径 = $radius")

        # TickingArea 是每个维度各一份；print_all 时遍历全部维度
        dimensions = list(game.DimensionManager) if print_all else \
            [(context.dimension.Identifier, context.dimension)]

        text_list = []
        for dimension_name, dimension in dimensions :
            for identifier, area in dimension.TickingArea :
                if area["AreaType"] == "circle" :
                    radius = (area["EndPos"][0] - area["StartPos"][0] - 1) // 2
                    text_list.append(temp_circle.substitute(
                        dimension=dimension_name, name=identifier, radius=radius))
                else :
                    text_list.append(temp_square.substitute(dimension=dimension_name, name=identifier,
                        pos1="(%s, %s)" % (area["StartPos"][0], area["StartPos"][1]),
                        pos2="(%s, %s)" % (area["EndPos"][0], area["EndPos"][1])))

        if text_list : return CommandResult(True, s, string.Template("$len 个常加载区块正在运行：\n$detial").substitute(
            len=len(text_list), detial="\n".join(text_list)), [context])
        return CommandResult(True, s, string.Template("$len 个常加载区块正在运行").substitute(len=len(text_list)), [context])

    def remove_area(context:CommandContext, game:MinecraftSimulator, s:str, pos_get:PosCallFunction=None,
                    name:str=None, remove_all:bool=None) :
        manager = context.dimension.TickingArea
        remove_list = []

        if pos_get is not None :
            start_pos = [math.floor(i) for i in pos_get(context)]
            chunk_pos = (start_pos[0] // 16, start_pos[2] // 16)
            for identifier, area in manager :
                if tickingarea.__match_chunk__(area, chunk_pos) : remove_list.append(identifier)
            if not remove_list :
                return CommandResult(False, s, "%s 没有记录的常加载区块" % (tuple(start_pos), ), [context])

        if name is not None :
            if not manager.has_tickingarea(name) :
                return CommandResult(False, s, "不存在常加载区块 %s" % name, [context])
            remove_list.append(name)

        if remove_all : remove_list.extend([identifier for identifier, _ in manager])

        for identifier in remove_list : manager.remove_tickingarea(identifier)
        temp = string.Template("已移除常加载区块：$name").substitute(name=", ".join(remove_list))
        return CommandResult(True, s, temp, [context])

    def preload_set(context:CommandContext, game:MinecraftSimulator, s:str, pos_get:PosCallFunction=None,
                    name:str=None, preload:bool=None) :
        manager = context.dimension.TickingArea
        area_list = []

        if pos_get is not None :
            start_pos = [math.floor(i) for i in pos_get(context)]
            chunk_pos = (start_pos[0] // 16, start_pos[2] // 16)
            for identifier, area in manager :
                if tickingarea.__match_chunk__(area, chunk_pos) : area_list.append(identifier)
            if not area_list :
                return CommandResult(False, s, "%s 没有记录的常加载区块" % (tuple(start_pos), ), [context])

        if name is not None :
            if not manager.has_tickingarea(name) :
                return CommandResult(False, s, "不存在常加载区块 %s" % name, [context])
            area_list.append(name)

        if preload is not None :
            for identifier, area in manager :
                if identifier in area_list : area["Preload"] = preload
            temp = string.Template("已修改常加载区块的预加载：$name").substitute(name=", ".join(area_list))
            return CommandResult(True, s, temp, [context])

        temp = string.Template("常加载区块 $name 的预加载值为 $value")
        text_list = [temp.substitute(name=identifier, value=bool(area.get("Preload", False)))
                     for identifier, area in manager if identifier in area_list]
        return CommandResult(True, s, "\n".join(text_list), [context])

class time :
    """
    /time add <刻数>
    /time query <day|daytime|gametime|time>
    /time set <刻数|day|noon|sunrise|sunset|night|midnight> [next|previous|stay]
    /time pause | resume                        （1.26.60+）
    /time of <clock> add|set|query|pause|resume ...   （1.26.60+）

    时间存放在 Dimension.Timer（TimeManager），只有 overworld 有时间（nether/the_end 的 Timer 为 None）。
    clock 目前只支持 daylight，其它名字按"不存在的时间"处理。
    """

    TIME_OF_DAY = ("day", "noon", "sunrise", "sunset", "night", "midnight")

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        args = pre_process.args
        # /time of <clock> ... 会在 args["Time_Model"] 里同时留下 "of" 和子模型，取最后一个
        models = args.get("Time_Model", [])
        model = args.get("SubTime_Model", [None])[0] or (models[-1] if models else "")
        clock = args.get("Clock_Name", (None, ))[0]

        if model == "query" :
            return functools.partial(cls.query, s=command, mode=args["Time_Type"][0], clock=clock)
        if model in ("pause", "resume") :
            return functools.partial(cls.set_paused, s=command, paused=(model == "pause"), clock=clock)
        if model == "add" :
            return functools.partial(cls.add, s=command, value=args["Amount"][0], clock=clock)
        if "Time_Int" in args :
            return functools.partial(cls.set, s=command, value=args["Time_Int"][0], clock=clock)
        return functools.partial(cls.set, s=command, marker=args["Time_Marker"][0],
            when=args.get("Time_Marker_When", (None, ))[0], clock=clock)

    @staticmethod
    def __timer__(game:MinecraftSimulator, clock:str=None) :
        """取时间管理器：clock 为 None / daylight 时用维度自己的 Timer。返回 (timer, error)。"""
        if clock is None : clock = "overworld"
        timer = game.DimensionManager.get_dimension("overworld").Timer
        return (timer, None)

    def query(context:CommandContext, game:MinecraftSimulator, s:str,
              mode:Literal["daytime", "gametime", "day", "time"], clock:str=None) :
        timer, error = time.__timer__(game, clock)
        if error is not None : return CommandResult(False, s, error, [context])

        if mode == "daytime" : value = int(timer.get_time_of_day())
        elif mode == "day" : value = int(timer.get_day())
        else : value = int(timer.CurrentTime)          # gametime / time

        temp = string.Template("查询到 $mode 的值为 $value").substitute(mode=mode, value=value)
        return CommandResult(True, s, temp, [context])

    def set_paused(context:CommandContext, game:MinecraftSimulator, s:str, paused:bool, clock:str=None) :
        timer, error = time.__timer__(game, clock)
        if error is not None : return CommandResult(False, s, error, [context])

        timer.Paused = bool(paused)
        temp = string.Template("时间已暂停推进" if paused else "时间已恢复推进")
        return CommandResult(True, s, temp.substitute(), [context])

    def add(context:CommandContext, game:MinecraftSimulator, s:str, value:int, clock:str=None) :
        timer, error = time.__timer__(game, clock)
        if error is not None : return CommandResult(False, s, error, [context])

        timer.set_time(max(0, int(timer.CurrentTime) + int(value)))
        temp = string.Template("时间增加了 $value 刻，当前时刻为 $now").substitute(
            value=value, now=int(timer.get_time_of_day()))
        return CommandResult(True, s, temp, [context])

    def set(context:CommandContext, game:MinecraftSimulator, s:str, value:Union[int, str]=None,
            marker:str=None, when:str=None, clock:str=None) :
        timer, error = time.__timer__(game, clock)
        if error is not None : return CommandResult(False, s, error, [context])

        if value is not None :
            # 与游戏一致：设置的是当天的时间点，而不是整个世界总刻数
            timer.set_time(int(timer.get_day()) * int(timer.TicksPerDay) + int(value))
            show = int(timer.get_time_of_day())
        else :
            marker_time = timer.resolve_time_marker(marker)
            if marker_time is None : return CommandResult(False, s, "未知的时间标记：%s" % marker, [context])

            current, day = int(timer.get_time_of_day()), int(timer.get_day())
            if when == "next" and marker_time <= current : day += 1
            elif when == "previous" and marker_time >= current : day = max(0, day - 1)
            # when 为 None / "stay"：保持当天
            timer.set_time(day * int(timer.TicksPerDay) + marker_time)
            show = marker

        temp = string.Template("将时间设定为 $value").substitute(value=show)
        return CommandResult(True, s, temp, [context])

class titleraw :
    """
    /title <目标: 玩家选择器> clear|reset
    /title <目标: 玩家选择器> times <淡入> <停留> <淡出>
    /title <目标: 玩家选择器> title|subtitle|actionbar <文本或rawtext JSON>
    /titleraw <目标: 玩家选择器> title|subtitle|actionbar <rawtext JSON>

    文本参数由 pre_process.json_and_text 编译（title 是 SelectorMsg，titleraw 是 Rawtext）。
    注：语法树里 times 的第三、四个参数都被命名为 Fade_Out，因此按位置取用。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_player_only_selector
        command = pre_process.parser_result.command
        entity_func:SelectorCallFunction = pre_process.selectors[0]
        func_token_index = pre_process.selectors_token_index[0]
        if not is_player_only_selector(entity_func) :
            raise CompileError("选择器是非玩家类型", func_token_index[0], func_token_index[0])

        model = pre_process.args["Model"][0]
        if model in ("clear", "reset") :
            return functools.partial(cls.clear_or_reset, s=command, entity_get=entity_func, mode=model)
        if model == "times" :
            return functools.partial(cls.set_time, s=command, entity_get=entity_func,
                fade_in = pre_process.args["Fade_In"][0], stay = pre_process.args["Fade_Out"][0],
                fade_out = pre_process.args["Fade_Out"][1])
        if not pre_process.json_and_text : raise CompileError("缺少标题文本参数")

        return functools.partial(cls.display, s=command, entity_get=entity_func, type1=model,
            text=pre_process.json_and_text[0])

    def clear_or_reset(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction,
                       mode:Literal["clear", "reset"]) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        line = "已为以下玩家清除所有显示的标题：$player" if mode == "clear" else "已为以下玩家重置所有的标题设置：$player"
        temp = string.Template(line).substitute(player=", ".join(str(i) for i in entity_list))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

    def set_time(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction,
            fade_in:int=0, stay:int=0, fade_out:int=0) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        temp = string.Template("已为以下玩家设置标题淡入/停留/淡出时间为 $in/$stay/$out：$player").substitute(
            **{"in":fade_in}, stay=stay, out=fade_out, player=", ".join(str(i) for i in entity_list))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

    def display(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction,
                type1:Literal["title", "subtitle", "actionbar"], text) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        temp = string.Template("已为以下玩家设置 $type1 标题：$player\n$msg").substitute(
            type1=type1, player=", ".join(str(i) for i in entity_list), msg=text(context, game))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

class toggledownfall :
    """
    /toggledownfall

    在 clear 与 rain/thunder 之间切换 MinecraftWorld.WeatherType。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        return functools.partial(cls.change_weather, s=pre_process.parser_result.command)

    def change_weather(context:CommandContext, game:MinecraftSimulator, s:str) :
        world = game.MinecraftWorld
        if world.WeatherType == "clear" : world.WeatherType = random.choice(("rain", "thunder"))
        else : world.WeatherType = "clear"

        temp = string.Template("将天气更改为 $weather").substitute(weather=world.WeatherType)
        return CommandResult(True, s, temp, [context])

class tell :
    """
    /tell|msg|w <目标: 玩家选择器> <消息>

    消息里的选择器由 pre_process.json_and_text 中的 SelectorMsg_Compiler 编译。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_player_only_selector
        command = pre_process.parser_result.command
        entity_func:SelectorCallFunction = pre_process.selectors[0]
        func_token_index = pre_process.selectors_token_index[0]
        if not is_player_only_selector(entity_func) :
            raise CompileError("选择器是非玩家类型", func_token_index[0], func_token_index[0])
        if not pre_process.json_and_text : raise CompileError("tell 缺少消息参数")

        return functools.partial(cls.send_msg, s=command, entity_get=entity_func, msg=pre_process.json_and_text[0])

    def send_msg(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction, msg) :
        entity_list:List[Player] = [i for i in entity_get(context, game) if isinstance(i, Player)]
        if not entity_list : return CommandResult(False, s, "无选择器匹配的实体", [context])

        executer = context.executer
        temp = string.Template("$player1 向以下玩家发送了悄悄话：\n$player2\n$msg").substitute(
            player1 = str(executer),
            player2 = ", ".join(str(i) for i in entity_list), msg=msg(context, game))
        return CommandResult(True, s, temp, [context]).set_affected_entities(entity_list)

class volumearea :
    """
    /volumearea add <功能域ID> <起点> <终点> <名称>
    /volumearea list [all-dimensions]
    /volumearea remove <名称|坐标>
    /volumearea remove_all

    注：模拟器没有功能域（volume area）子系统，这里记录在 MinecraftWorld.VolumeArea 上，
        只做模拟反馈，不参与存档序列化，也不校验功能域 ID 是否存在。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        raise CompileError("volumearea 命令已被移除")

class weather :
    """
    /weather clear|rain|thunder [持续刻数]
    /weather query

    天气存放在 MinecraftWorld.WeatherType；持续刻数记录在 MinecraftWorld.WeatherDuration（新增字段，不参与存档）。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        command = pre_process.parser_result.command
        argument = pre_process.args["Argument"][0]
        if argument == "query" : return functools.partial(cls.query, s=command)

        return functools.partial(cls.set, s=command, weather_name=argument)

    def query(context:CommandContext, game:MinecraftSimulator, s:str) :
        temp = string.Template("当前的天气：$weather").substitute(weather=game.MinecraftWorld.WeatherType)
        return CommandResult(True, s, temp, [context])

    def set(context:CommandContext, game:MinecraftSimulator, s:str, weather_name:Literal["clear", "rain", "thunder"]) :
        world = game.MinecraftWorld
        world.WeatherType = weather_name

        temp = string.Template("将天气更改为 $weather").substitute(weather=world.WeatherType)
        return CommandResult(True, s, temp, [context])

class xp :
    """
    /xp <数量> [目标: 玩家选择器]
    /xp <数量>L [目标: 玩家选择器]

    经验等级存放在 Player.LevelInfo（LevelManager：Level / Progress / add_experience / set_level）。
    注：语法树的 Amount 用了 Int("Amount","L","l")，单位字符 L 不会进入 token，
        只能从 parser_result.command 的原文里按 token 的字符区间判断。
    """

    @classmethod
    def __compiler__(cls, _game:MinecraftSimulator, pre_process:CommandPerProcess) :
        from .selector import is_player_only_selector
        command = pre_process.parser_result.command
        args = pre_process.args
        level_value = args.get("AmountLevel", (None, ))[0]
        point_value = args.get("Amount", (None, ))[0]

        entity_func:SelectorCallFunction = None
        if pre_process.selectors :
            entity_func = pre_process.selectors[0]
            func_token_index = pre_process.selectors_token_index[0]
            if not is_player_only_selector(entity_func) :
                raise CompileError("选择器是非玩家类型", func_token_index[0], func_token_index[0])

        if level_value is not None :
            return functools.partial(cls.modify_level, s=command, entity_get=entity_func, value=int(level_value))
        if point_value <= 0 : raise CompileError("经验数量需要正数")
        return functools.partial(cls.modify_point, s=command, entity_get=entity_func, value=int(point_value))

    def modify_level(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction=None,
            value:int=0) :
        if entity_get is not None : entity_list = entity_get(context, game)
        else : entity_list = [context.executer] if isinstance(context.executer, Entity) else []
        player_list:List[Player] = [i for i in entity_list if isinstance(i, Player)]
        if not player_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        for player in player_list : player.LevelInfo.set_level(max(0, int(player.LevelInfo.Level) + int(value)))

        temp = string.Template("$player 的等级变为 $value")
        text = string.Template("以下玩家的经验值发生变化：\n$msg").substitute(
            msg = "\n".join(temp.substitute(player=str(i), value=i.LevelInfo.Level) for i in player_list))
        return CommandResult(True, s, text, [context]).set_affected_entities(player_list)

    def modify_point(context:CommandContext, game:MinecraftSimulator, s:str, entity_get:SelectorCallFunction=None,
                     value:int=0) :
        if entity_get is not None : entity_list = entity_get(context, game)
        else : entity_list = [context.executer] if isinstance(context.executer, Entity) else []
        player_list:List[Player] = [i for i in entity_list if isinstance(i, Player)]
        if not player_list : return CommandResult(False, s, "没有与目标选择器匹配的目标", [context])

        for player in player_list : player.LevelInfo.add_experience(value)

        temp = string.Template("$player 的等级变为 $value1 : $value2")
        text = string.Template("以下玩家的经验值发生变化：\n$msg").substitute(
            msg = "\n".join(temp.substitute(player=str(i), value1=i.LevelInfo.Level,
                value2=round(float(i.LevelInfo.Progress), 4)) for i in player_list))
        return CommandResult(True, s, text, [context]).set_affected_entities(player_list)


