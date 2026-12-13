import threading, os, zipfile, json, functools, re, inspect, traceback, time, random, math, sys
from . import jsonc, nbt
from .. import Constants, MCCommandParser, MCStructureManage, np
from pathlib import Path
from typing import List, Dict, Set, Union, Literal, Tuple, TypedDict
from typing import Callable, Optional, Type, Protocol, Sequence, Any
HARDCORE_FILE = zipfile.ZipFile(os.path.realpath(os.path.join(__file__, "..", "..", "hardcore.zip")), "r")
CommonStructure = MCStructureManage.CommonStructure
ParserResult = MCCommandParser.ParserResult

if "TypeDefine" :
    class BlockRegisterData(TypedDict) :
        state: Dict[str, Union[bool, int, str]]

    class RunTimeCallback(Protocol):
        def __call__(self, _game:"MinecraftSimulator", *args, **kwargs) :
            ...


class StartupGameSource :

    def __init__(self, main_thread:"MinecraftSimulator") :
        self.main_thread = main_thread
        self.world_path = main_thread.WorldPath
        self.current_root_path = Path.cwd()
        self.RP_folders:Dict[Path, None] = {}
        self.BP_folders:Dict[Path, Optional[Tuple[int, int, int]]] = {}
        self.RP_load_errors:Dict[str, List[str]] = {}
        self.BP_load_errors:Dict[str, List[str]] = {}
        self.RP_read_errors:Dict[str, List[str]] = {}
        self.BP_read_errors:Dict[str, List[str]] = {}

        self.FOG:Dict[str, None] = json.loads(HARDCORE_FILE.read("[RP]fog.json"))
        self.SOUND:Dict[str, None] = json.loads(HARDCORE_FILE.read("[RP]sound.json"))
        self.PARTICLE:Dict[str, None] = json.loads(HARDCORE_FILE.read("[RP]particle.json"))
        self.ANIMATION:Dict[str, None] = json.loads(HARDCORE_FILE.read("[RP]animations.json"))
        self.ANIMATION_CONTROLLER:Dict[str, None] = json.loads(HARDCORE_FILE.read("[RP]animation_controller.json"))

        self.ITEM:Dict[str, Dict] = json.loads(HARDCORE_FILE.read("[BP]item.json"))
        self.BLOCK:Dict[str, Union[None, BlockRegisterData]] = json.loads(HARDCORE_FILE.read("[BP]block.json"))
        self.ENTITY:Dict[str, Dict] = json.loads(HARDCORE_FILE.read("[BP]entity.json"))
        self.RECIPE:Dict[str, None] = json.loads(HARDCORE_FILE.read("[BP]recipe.json"))
        self.LOOT_TABLE:Dict[str, Dict] = json.loads(HARDCORE_FILE.read("[BP]loot_table.json"))
        self.FEATURE:Dict[str, None] = json.loads(HARDCORE_FILE.read("[BP]feature.json"))
        self.FEATURE_RULE:Dict[str, None] = json.loads(HARDCORE_FILE.read("[BP]feature_rule.json"))
        self.CAMERA_PERSET:Dict[str, None] = json.loads(HARDCORE_FILE.read("additional_data.json"))["camera_perset"]

        self.DIALOGUES:Dict[str, None] = {}
        self.AIM_ASSIST:Dict[str, None] = {}
        self.TEMPLATE_POOL:Dict[str, None] = {}
        self.TEMPLATE_STRUCTURE:Dict[str, None] = {}
        self.MCFUNCTIONS:Dict[str, Tuple[str, Tuple[int, int, int], List[Union[str, RunTimeCallback]]]] = {}

        if not main_thread.IsChallenge : self.__pack_loader__()

    def __manifest_verify__(self, paths:List[Path]) -> Tuple[List[Path], Dict[str, List[str]]] :

        def validate_uuid(uuid_str: str) -> bool:
            """检查字符串是否为有效的 UUID 格式"""
            pattern = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
            return bool(re.match(pattern, uuid_str, re.IGNORECASE))

        def validate_version_array(version) -> bool:
            """检查版本数组是否为包含三个整数的列表"""
            if not isinstance(version, list) : return False
            if len(version) != 3 : return False
            return all(isinstance(v, int) for v in version)

        success_load:Dict[Path, Optional[Tuple[int, int, int]]] = {}
        errors:Dict[str, List[str]] = {}

        for pack_path in paths :
            manifest_path = pack_path / 'manifest.json'
            pack_root_path = pack_path.absolute().relative_to(self.current_root_path)
            current_error = errors[str(pack_root_path)] = []

            if not manifest_path.is_file() : 
                current_error.append(f"{pack_root_path} 无 manifest.json 文件")
                continue

            # 1. 根字段检查
            try : data = jsonc.JsoncParser.parse_file(manifest_path)
            except : current_error.append(f"{pack_root_path} manifest.json 文件读取失败(编码错误或内容语法错误)") ; continue
            required_root_fields = ["format_version", "header", "modules"]
            for field in required_root_fields :
                if field not in data : current_error.append(f"缺少根字段: {field}")
            if current_error : continue

            # format_version检查
            if not isinstance(data["format_version"], int) : current_error.append("format_version 必须是整数") ; continue
            elif not(1 <= data["format_version"] <= 2) : current_error.append("format_version 应为 1或2") ; continue

            # 2. header 对象检查
            header = data["header"]
            if not isinstance(header, dict) : current_error.append("header 必须是一个对象") ; continue

            required_header_fields = ["description", "name", "uuid", "version"]
            for field in required_header_fields :
                if field not in header : current_error.append(f"header 中缺少字段: {field}")

            if "description" in header and not isinstance(header["description"], str):
                current_error.append("header.description 必须是字符串")
            if "name" in header and not isinstance(header["name"], str):
                current_error.append("header.name 必须是字符串")
            if "uuid" in header and (not isinstance(header["uuid"], str) or not validate_uuid(header["uuid"])):
                current_error.append(f"header.uuid 不是有效的 UUID: {header.get('uuid')}")
            if "version" in header and not validate_version_array(header["version"]):
                current_error.append("header.version 必须是包含三个整数的数组 (例如 [1,0,0])")
            if "min_engine_version" in header and not validate_version_array(header["min_engine_version"]):
                current_error.append("header.min_engine_version 必须是包含三个整数的数组")

            if not current_error : 
                if "min_engine_version" not in header : success_load[pack_path] = self.main_thread.GameVersion
                else : success_load[pack_path] = tuple(header["min_engine_version"])[0:3]

        return success_load, errors

    def __pack_loader__(self):
        RP_root_path = self.world_path / 'resource_packs'
        if RP_root_path.is_dir() : self.RP_folders = [p for p in RP_root_path.iterdir() if p.is_dir()]
        BP_root_path = self.world_path / 'behavior_packs'
        if BP_root_path.is_dir() : self.BP_folders = [p for p in BP_root_path.iterdir() if p.is_dir()]
        self.RP_folders, self.RP_load_errors = self.__manifest_verify__(self.RP_folders)
        self.BP_folders, self.BP_load_errors = self.__manifest_verify__(self.BP_folders)


    def update_RP_animations(self) :
        for RP_path in self.RP_folders :
            target_path = RP_path / 'animations'
            pack_root_path = RP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.RP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("animation错误(JsonParserError)：%s" % file_path)
                else : 
                    if not isinstance(content, dict): ErrorAppend("animation错误(JsonRootTypeError)：%s" % file_path)
                    else: self.ANIMATION.update( (i, None) for i in content.keys() )

    def update_RP_controllers(self) :
        for RP_path in self.RP_folders :
            target_path = RP_path / 'animation_controllers'
            pack_root_path = RP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.RP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("animation_controller错误(JsonParserError)：%s" % file_path)
                else : 
                    if not isinstance(content, dict): ErrorAppend("animation_controller错误(JsonRootTypeError)：%s" % file_path)
                    else: self.ANIMATION_CONTROLLER.update( (i, None) for i in content.keys() )

    def update_RP_fogs(self) :
        for RP_path in self.RP_folders :
            target_path = RP_path / 'fogs'
            pack_root_path = RP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.RP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("fog错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content['minecraft:fog_settings']['description']['identifier']
                except : ErrorAppend("fog错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) and ":" in k : self.FOG[k] = None
                else : ErrorAppend("fog错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_RP_particles(self) :
        for RP_path in self.RP_folders :
            target_path = RP_path / 'particles'
            pack_root_path = RP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.RP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("particle错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content['particle_effect']['description']['identifier']
                except : ErrorAppend("particle错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) and ":" in k : self.PARTICLE[k] = None
                else : ErrorAppend("particle错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_RP_sounds(self) :
        for RP_path in self.RP_folders :
            file_path = RP_path / 'sounds' / 'sound_definitions.json'
            pack_root_path = RP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.RP_read_errors.setdefault(str(pack_root_path), []).append

            if not file_path.is_file() : continue
            try : content = jsonc.JsoncParser.parse_file(file_path)
            except : ErrorAppend("sound错误(JsonParserError)：%s" % file_path)
            else : 
                if not isinstance(content, dict): ErrorAppend("sound错误(JsonRootTypeError)：%s" % file_path)
                else: self.SOUND.update( (i, None) for i in content.keys() )

    def update_BP_blocks(self) :

        def validate_state_value(data:Union[list, dict]) -> bool:
            """
            验证输入格式是否符合预期。

            规则：
            - 如果是列表：
                - 所有元素类型必须相同，且只能是 str、bool 或 int 中的一种。
            - 如果是字典：
                - 必须只包含一个键 "values"。
                - "values" 的值必须是一个字典，且仅包含键 "min" 和 "max"。
                - "min" 和 "max" 的值必须是整数（int）。
            - 其他情况返回 False。
            """
            # 处理列表
            if isinstance(data, list):
                if not data : return False # 不允许空列表
                first_type = type(data[0]) # 获取第一个元素的真实类型（注意 bool 是 int 的子类，需严格区分）
                allowed_types = (str, bool, int)
                if first_type not in allowed_types : return False
                return all(type(item) is first_type for item in data) # 检查所有元素类型是否与第一个元素相同

            # 处理字典
            if isinstance(data, dict) :
                if "values" not in data : return False   # 根字典有一个键 "values"
                values_dict = data["values"]
                if not isinstance(values_dict, dict) : return False  # values_dict 必须是字典
                if "min" not in values_dict or "max" not in values_dict  : return False # values_dict 只能包含 "min" 和 "max"
                if not isinstance(values_dict["min"], int) or not isinstance(values_dict["max"], int) : return False
                return True

            # 其他类型
            return False

        for BP_path in self.BP_folders :
            target_path = BP_path / 'blocks'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("block错误(JsonParserError)：%s" % file_path) ; continue
                try : block_id = content['minecraft:block']['description']['identifier']
                except : ErrorAppend("block错误(JsonKeyPathError)：%s" % file_path) ; continue

                if not isinstance(block_id, str) or ":" not in block_id : 
                    ErrorAppend("block错误(IdentifierNameError)：%s" % file_path) ; continue
                block_state = content['minecraft:block']['description'].get("states", {})
                if not isinstance(block_state, dict) : ErrorAppend("block错误(StateDefineError)：%s" % file_path) ; continue
                ErrorTest = [k for k, v in block_state.items() if not validate_state_value(v)]
                if ErrorTest : ErrorAppend("block错误(StateValueError)：%s" % file_path) ; continue
                
                block_components = content['minecraft:block'].get("components", {})
                if not isinstance(block_components, dict) : ErrorAppend("block错误(ComponentDefineError)：%s" % file_path) ; continue
                block_loot = block_components.get("minecraft:loot")
                if not block_loot or not block_state : self.BLOCK[block_id] = None
                else : self.BLOCK[block_id] = {"block_state": block_state, "block_loot":block_loot}

    def update_BP_items(self) :
        valid_slots = {"slot.armor.chest", "slot.armor.feet", "slot.armor.legs"}
        valid_enchat = {
        'g_armor': ['soul_speed', 'mending', 'aqua_affinity', 'feather_falling', 'depth_strider', 
            'blast_protection', 'swift_sneak', 'frost_walker', 'fire_protection', 'protection', 
            'thorns', 'projectile_protection', 'respiration', 'vanishing', 'unbreaking', 'binding'], 
        'g_tool': ['sharpness', 'smite', 'bane_of_arthropods', 'efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'g_digging': ['efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'armor_head': ["protection", "fire_protection", "blast_protection", "projectile_protection","thorns", 
            "respiration", "aqua_affinity", "unbreaking", "mending", "binding", "vanishing"], 
        'armor_torso': ['protection', 'fire_protection', 'blast_protection', 'projectile_protection', 'thorns', 
            'unbreaking', 'mending', 'binding', 'vanishing'], 
        'armor_feet': ['protection', 'fire_protection', 'feather_falling', 'blast_protection', 'projectile_protection', 
            'thorns', 'depth_strider', 'unbreaking', 'frost_walker', 'mending', 'binding', 'vanishing', 'soul_speed'], 
        'armor_legs': ['protection', 'fire_protection', 'blast_protection', 'projectile_protection', 'thorns', 
            'unbreaking', 'mending', 'binding', 'vanishing', 'swift_sneak'], 
        'sword': ['sharpness', 'smite', 'bane_of_arthropods', 'knockback', 'fire_aspect', 'looting', 'unbreaking', 'mending', 'vanishing'], 
        'bow': ['unbreaking', 'power', 'punch', 'flame', 'infinity', 'mending', 'vanishing'],
        'spear': ['sharpness', 'smite', 'bane_of_arthropods', 'knockback', 'fire_aspect', 'looting', 'unbreaking', 'mending', 'vanishing', 'lunge'], 
        'crossbow': ['unbreaking', 'mending', 'vanishing', 'multishot', 'piercing', 'quick_charge'], 
        'melee_spear': ['unbreaking', 'mending', 'vanishing', 'impaling', 'riptide', 'loyalty', 'channeling'], 
        'hoe': ['efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'shears': ['efficiency', 'silk_touch', 'unbreaking', 'mending', 'vanishing'], 
        'flintsteel': ["unbreaking", "mending", "vanishing"], 
        'shield': ["unbreaking", "mending", "vanishing"], 
        'axe': ['sharpness', 'smite', 'bane_of_arthropods', 'efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'pickaxe': ['efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'shovel': ['efficiency', 'silk_touch', 'unbreaking', 'fortune', 'mending', 'vanishing'], 
        'fishing_rod': ['unbreaking', 'luck_of_the_sea', 'lure', 'mending', 'vanishing'], 
        'carrot_stick': ["unbreaking", "mending", "vanishing"], 
        'elytra': ['unbreaking', 'mending', 'binding', 'vanishing'], 
        'cosmetic_head': ["binding", "vanishing"]}
        all_enchant = list(json.loads(HARDCORE_FILE.read("[SV]enchant.json")).keys())
        for BP_path in self.BP_folders :
            target_path = BP_path / 'items'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("item错误(JsonParserError)：%s" % file_path) ; continue
                try : item_id = content['minecraft:item']['description']['identifier']
                except : ErrorAppend("item错误(JsonKeyPathError)：%s" % file_path) ; continue

                if not isinstance(item_id, str) or ":" not in item_id : 
                    ErrorAppend("item错误(IdentifierNameError)：%s" % file_path) ; continue
                else : self.ITEM[item_id] = {}

                try : max_durability = content["minecraft:item"]["components"]["minecraft:durability"]["max_durability"]
                except : pass
                else : 
                    if not isinstance(max_durability, int): ErrorAppend("item错误(DurabilityTypeError)：%s" % file_path)
                    elif not(1 <= max_durability <= 32767) : ErrorAppend("item错误(DurabilityValueError)：%s" % file_path)
                    else : self.ITEM[item_id]["damage"] = max_durability
                try : max_stack_size = content["minecraft:item"]["components"]["minecraft:max_stack_size"]
                except : pass
                else : 
                    if not isinstance(max_stack_size, int): ErrorAppend("item错误(StackTypeError)：%s" % file_path)
                    elif not(1 <= max_stack_size <= 64) : ErrorAppend("item错误(StackValueError)：%s" % file_path)
                    else : self.ITEM[item_id]["max_count"] = max_stack_size

                try: wearable = content["minecraft:item"]["components"]["minecraft:wearable"]
                except : pass
                else :
                    slot = wearable.get("slot") if isinstance(wearable, dict) else None
                    if slot in valid_slots: self.ITEM[item_id]["wear_slot"] = slot

                try: enchantable = content["minecraft:item"]["components"]["minecraft:enchantable"]
                except : pass
                else :
                    slot = enchantable.get("slot") if isinstance(enchantable, dict) else None
                    if slot == "none" : pass
                    elif slot == "all" : self.ITEM[item_id]["can_enchant"] = all_enchant.copy()
                    elif slot in valid_enchat: self.ITEM[item_id]["can_enchant"] = valid_enchat[slot].copy()

    def update_BP_entities(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'entities'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("entity错误(JsonParserError)：%s" % file_path) ; continue
                try : entity_id = content['minecraft:entity']['description']['identifier']
                except : ErrorAppend("entity错误(JsonKeyPathError)：%s" % file_path) ; continue

                entity_data = content.get("minecraft:entity", {})
                if not isinstance(entity_data.get("events", None), dict) : entity_data["events"] = {}
                if not isinstance(entity_data.get("components", None), dict) : entity_data["components"] = {}
                if not isinstance(entity_data.get("component_groups", None), dict) : entity_data["component_groups"] = {}
                if entity_id in self.ENTITY : 
                    for i in {"events", "components", "component_groups"} :
                        for k,v in entity_data[i].items() : self.ENTITY[entity_id][k] = v
                else : self.ENTITY[entity_id] = entity_data

    def update_BP_recipes(self) :
        recipe_types = ["minecraft:recipe_brewing_mix", "minecraft:recipe_furnace", "minecraft:recipe_shaped", 
            "minecraft:recipe_shapeless", "minecraft:recipe_smithing_transform", "minecraft:recipe_smithing_trim"]
        for BP_path in self.BP_folders :
            target_path = BP_path / 'recipes'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("recipe错误(JsonParserError)：%s" % file_path) ; continue

                recipe_id = None
                for recipe_type in recipe_types :
                    try : recipe_id = content[recipe_type]['description']['identifier']
                    except : continue
                    else : break
                if recipe_id is None : ErrorAppend("recipe错误(JsonKeyPathError)：%s" % file_path) ; continue
                if not isinstance(recipe_id, str) : ErrorAppend("recipe错误(IdentifierNameError)：%s" % file_path)
                else : self.RECIPE[recipe_id] = None

    def update_BP_cameras(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'cameras'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("camera错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content['minecraft:camera_preset']['identifier']
                except : ErrorAppend("camera错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) and ":" in k : self.CAMERA_PERSET[k] = None
                else : ErrorAppend("camera错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_BP_dialogue(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'dialogue'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("dialogue错误(JsonParserError)：%s" % file_path) ; continue
                try : scenes_list = content['minecraft:npc_dialogue']['scenes']
                except : ErrorAppend("dialogue错误(JsonKeyPathError)：%s" % file_path) ; continue

                if not isinstance(scenes_list, list) : ErrorAppend("dialogue错误(SceneDefineTypeError)：%s" % file_path) ; continue
                for scenes in scenes_list :
                    if not isinstance(scenes, dict) : continue
                    scene_name = scenes.get("scene_tag")
                    if scene_name is None : ErrorAppend("dialogue错误(SceneNameUndefindError)：%s" % file_path) ; continue
                    if not isinstance(scene_name, str) : ErrorAppend("dialogue错误(SceneNameError)：%s" % file_path) ; continue
                    self.DIALOGUES[scene_name] = None

    def update_BP_loots(self) :
        
        def validate_loot_table_manual(data: dict) -> bool:
            if "pools" not in data: raise ValueError("缺少 'pools' 字段")
            if not isinstance(data["pools"], list): raise ValueError("'pools' 必须是数组")
            for idx, pool in enumerate(data["pools"]): _validate_pool(pool, f"pools[{idx}]")
            return True

        def _validate_pool(pool: dict, path: str):
            if not isinstance(pool, dict): raise ValueError(f"{path} 必须是对象")
            if "rolls" not in pool: raise ValueError(f"{path} 缺少 'rolls'")
            if "entries" not in pool: raise ValueError(f"{path} 缺少 'entries'")

            # 验证 rolls 类型
            rolls = pool["rolls"]
            if isinstance(rolls, (int, float)):
                if rolls < 0: raise ValueError(f"{path}.rolls 不能为负数")
            elif isinstance(rolls, dict):
                if "min" not in rolls or "max" not in rolls:
                    raise ValueError(f"{path}.rolls 对象必须包含 'min' 和 'max'")
                if not isinstance(rolls["min"], int) or not isinstance(rolls["max"], int):
                    raise ValueError(f"{path}.rolls.min/max 必须为整数")
                if rolls["min"] < 0 or rolls["max"] < 0:
                    raise ValueError(f"{path}.rolls.min/max 不能为负数")
            else: raise ValueError(f"{path}.rolls 类型错误：仅支持整数或对象")

            # 验证 entries
            if not isinstance(pool["entries"], list):
                raise ValueError(f"{path}.entries 必须是数组")
            for e_idx, entry in enumerate(pool["entries"]):
                _validate_entry(entry, f"{path}.entries[{e_idx}]")

        def _validate_entry(entry: dict, path: str):
            if not isinstance(entry, dict): raise ValueError(f"{path} 必须是对象")
            if "type" not in entry: raise ValueError(f"{path} 缺少 'type'")
            etype, eweight = entry["type"], entry.get("weight", 1)
            if etype not in {"item", "loot_table", "empty"}:
                raise ValueError(f"{path}.type 值无效: {etype}")

            if etype in {"item", "loot_table"}:
                if "name" not in entry: raise ValueError(f"{path} 缺少 'name'（因为 type={etype}）")
                if not isinstance(entry["name"], str): raise ValueError(f"{path}.name 必须是字符串")

            if not isinstance(eweight, int): raise ValueError(f"{path}.weight 必须是整数")

            if "functions" in entry:
                if not isinstance(entry["functions"], list): raise ValueError(f"{path}.functions 必须是数组")
                for f_idx, func in enumerate(entry["functions"]):
                    if not isinstance(func, dict) or "function" not in func:
                        raise ValueError(f"{path}.functions[{f_idx}] 缺少 'function' 或不是对象")

        for BP_path in self.BP_folders :
            target_path = BP_path / 'loot_tables'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.rglob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("loot_table错误(JsonParserError)：%s" % file_path) ; continue
                if not isinstance(content, dict) : ErrorAppend("loot_table错误(JsonTypeError)：%s" % file_path) ; continue
                try : validate_loot_table_manual(content)
                except Exception as e : ErrorAppend("loot_table错误(ContentError)：%s(%s)" % (file_path, e.args[0])) ; continue

                name = str(file_path.relative_to(target_path)).replace("\\", "/")
                self.LOOT_TABLE[name] = content

    def update_BP_features(self) :
        feature_types = [
            "minecraft:aggregate_feature", "minecraft:cave_carver_feature", "minecraft:fossil_feature",
            "minecraft:geode_feature", "minecraft:growing_plant_feature", "minecraft:height_difference_filter_feature",
            "minecraft:multiface_feature", "minecraft:nether_cave_carver_feature", "minecraft:ore_feature",
            "minecraft:partially_exposed_blob_feature", "minecraft:scatter_feature", "minecraft:search_feature",
            "minecraft:sequence_feature", "minecraft:single_block_feature", "minecraft:snap_to_surface_feature",
            "minecraft:structure_template_feature", "minecraft:surface_relative_threshold_feature",
            "minecraft:tree_feature", "minecraft:underwater_cave_carver_feature", "minecraft:vegetation_patch_feature",
            "minecraft:weighted_random_feature"]
        for BP_path in self.BP_folders :
            target_path = BP_path / 'features'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("feature错误(JsonParserError)：%s" % file_path) ; continue

                feature_id = None
                for feature_type in feature_types :
                    try : feature_id = content[feature_type]["description"]['identifier']
                    except : continue
                    else : break
                if feature_id is None : ErrorAppend("feature错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(feature_id, str) : self.FEATURE[feature_id] = None
                else : ErrorAppend("feature错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_BP_feature_rules(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'feature_rules'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("feature_rule错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content["minecraft:feature_rules"]["description"]['identifier']
                except : ErrorAppend("feature_rule错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) : self.FEATURE_RULE[k] = None
                else : ErrorAppend("feature_rule错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_BP_template_pools(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'worldgen' / 'template_pools'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("template_pool错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content["minecraft:template_pool"]["description"]['identifier']
                except : ErrorAppend("template_pool错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) and ":" in k : self.TEMPLATE_POOL[k] = None
                else : ErrorAppend("template_pool错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_BP_template_structures(self) :
        for BP_path in self.BP_folders :
            target_path = BP_path / 'worldgen' / 'structures'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = self.BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.glob("*.json") :
                if not file_path.is_file() : continue
                try : content = jsonc.JsoncParser.parse_file(file_path)
                except : ErrorAppend("template_structure错误(JsonParserError)：%s" % file_path) ; continue
                try : k = content["minecraft:jigsaw"]["description"]['identifier']
                except : ErrorAppend("template_structure错误(JsonKeyPathError)：%s" % file_path) ; continue
                if isinstance(k, str) and ":" in k : self.TEMPLATE_STRUCTURE[k] = None
                else : ErrorAppend("template_structure错误(IdentifierNameError)：%s" % file_path) ; continue

    def update_BP_mcfunction(self) :
        BP_read_errors: Dict[str, List[str]] = {}
        for BP_path in self.BP_folders :
            target_path = BP_path / 'functions'
            pack_root_path = BP_path.absolute().relative_to(self.current_root_path)
            ErrorAppend = BP_read_errors.setdefault(str(pack_root_path), []).append

            for file_path in target_path.rglob("*.mcfunction") :
                if not file_path.is_file() : continue
                try : content = open(file_path, "r", encoding="utf-8").read().split("\n")
                except : ErrorAppend("functions错误(TextDecodeError)：%s" % file_path) ; continue

                name = str(file_path.relative_to(target_path)).replace("\\", "/")[:-11]
                self.MCFUNCTIONS[name] = (str(file_path), self.BP_folders.get(BP_path), content)
        return BP_read_errors


    def deserialization(self) :
        from ..DebugUtility import HtmlClass
        import webbrowser

        call_func = [value for name, value in inspect.getmembers(self, callable)
            if name.startswith('update') and name != "update_BP_mcfunction"]
        for func in call_func : func()

        error_list = [self.RP_load_errors, self.RP_read_errors, self.BP_load_errors, self.BP_read_errors]
        if any(any(len(j) for j in i.values()) for i in error_list) :
            html_content = HtmlClass.WorldLoadHTML
            for ph, data in [
                (r"/*__RP_LOAD_ERRORS__*/{}", self.RP_load_errors),
                (r"/*__RP_READ_ERRORS__*/{}", self.RP_read_errors),
                (r"/*__BP_LOAD_ERRORS__*/{}", self.BP_load_errors),
                (r"/*__BP_READ_ERRORS__*/{}", self.BP_read_errors)]:
                if not any(data.values()) : continue
                new_data = {i:j for i,j in data.items() if j}
                html_content = html_content.replace(ph, json.dumps(new_data), 1)
            if self.main_thread.WebsiteRegister :
                website = self.main_thread.WebsiteRegister(html_content)
                HtmlClass.setTimeOut(2, webbrowser.open_new, website)

        return self

class DimensionManager:
    """管理多个维度（世界）"""

    def __init__(self, main_thread:"MinecraftSimulator") :
        from .dimension import Dimension
        self.__main_thread:MinecraftSimulator = main_thread
        self.__dimensions: Dict[str, Dimension] = {}

        for k in Constants.DIMENSION_INFO.keys() :
            self.__dimensions[k] = Dimension(main_thread, k)

    def __iter__(self):
        return iter(self.__dimensions.items())

    def __tick__(self) :
        for _dim in self.__dimensions.values() :
            _dim.__tick__()


    def get_dimension(self, id:Constants.DimensionID) :
        id = id.replace("minecraft:", "", 1)
        if id not in Constants.DIMENSION_INFO : raise ValueError(f"{id}不是有效的维度名")
        return self.__dimensions.get(id)


    def serialization(self) : 
        for _,dim in self.__dimensions.items() : dim.serialization()

    def deserialization(self) : 
        for _,dim in self.__dimensions.items() : dim.deserialization()

class TickEventScheduler :
    """
    register_interval注册的循环函数
    返回break字符串会终止循环
    """

    def __init__(self) :
        self.__global_tick:int = 0
        self.__events_start:Dict[int, List[Tuple[int, Callable]]] = {}
        self.__events_end:Dict[int, List[Tuple[int, Callable]]] = {}

    def unregister_delay(self, callback, all=False):
        """按对象身份注销 callback。all=True 删全部，否则只删最先找到的一个。"""
        for events in (self.__events_start, self.__events_end):
            for tick, bucket in events.items():
                for time_calls in bucket.copy():
                    interval_time, calls = time_calls
                    if interval_time : continue

                    calls_func = calls.func if isinstance(calls, functools.partial) else calls
                    callback_func = callback.func if isinstance(callback, functools.partial) else callback
                    if calls_func is callback_func : 
                        bucket.remove(time_calls)
                        if not all : return None

    def unregister_interval(self, callback, all=False):
        """按对象身份注销 callback。all=True 删全部，否则只删最先找到的一个。"""
        for events in (self.__events_start, self.__events_end):
            for tick, bucket in events.items():
                for time_calls in bucket.copy():
                    interval_time, calls = time_calls
                    if not interval_time : continue

                    calls_func = calls.func if isinstance(calls, functools.partial) else calls
                    callback_func = callback.func if isinstance(callback, functools.partial) else callback
                    if calls_func.__code__ is callback_func.__code__ : 
                        bucket.remove(time_calls)
                        if not all : return None

    def register_delay(self, tick:int, callback:Callable, end_of_tick=False):
        """注册一个延时事件， tick 后执行一次 callback"""
        if tick <= 0: raise ValueError("tick must be > 0")
        events_save = self.__events_start if not end_of_tick else self.__events_end
        next_run_time = self.__global_tick + tick
        if next_run_time not in events_save : events_save[next_run_time] = []
        events_save[next_run_time].append((0, callback))

    def register_interval(self, tick:int, callback:Callable, end_of_tick=False):
        """注册一个循环事件，每 tick 执行一次 callback"""
        events_save = self.__events_start if not end_of_tick else self.__events_end
        if tick <= 0: raise ValueError("tick must be > 0")
        next_run_time = self.__global_tick + tick
        if next_run_time not in events_save : events_save[next_run_time] = []
        events_save[next_run_time].append((tick, callback))

    def __tick_start__(self) -> None:
        """
        外部循环调用的驱动方法。
        应在主循环中频繁调用（如每帧或每轮事件循环）。
        """
        calls = self.__events_start.get(self.__global_tick, ())
        for interval_time, callback in calls :
            result = callback()
            if result == "break" : continue
            if interval_time : self.register_interval(interval_time, callback)
        if calls : del self.__events_start[self.__global_tick]

    def __tick_end__(self) -> None:
        """
        外部循环调用的驱动方法。
        应在主循环中频繁调用（如每帧或每轮事件循环）。
        """
        calls = self.__events_end.get(self.__global_tick, ())
        for interval_time, callback in calls :
            result = callback()
            if result == "break" : continue
            if interval_time : self.register_interval(interval_time, callback, True)
        if calls : del self.__events_end[self.__global_tick]
        self.__global_tick += 1

class StructureManager:
    """管理 .mcstructure 文件，支持懒加载和双模式保存"""

    def __init__(self, main_thread:"MinecraftSimulator") :
        self.__challenge = main_thread.IsChallenge
        self.__root_dir = main_thread.WorldPath / "structures"
        self.__cache: Dict[str, MCStructureManage.CommonStructure] = {}
        if not main_thread.IsChallenge : 
            for path in self.__root_dir.glob("*.mcstructure") : 
                self.__cache[path.stem] = path.absolute()

    def __contains__(self, item:str):
        return item in self.__cache

    def __delitem__(self, key:str):
        path = self.__cache.pop(key, None)
        if isinstance(path, Path) :                    # 懒加载前是磁盘路径
            try : os.remove(path)
            except FileNotFoundError : pass
            return None
        file_path = self.__root_dir / f"{key}.mcstructure"   # 内存结构：顺手清掉可能存在的同名文件
        if file_path.exists() : os.remove(file_path)

    def __set_structure_outside__(self, name:str, path:Path) :
        self.__cache[name] = path


    def get_structure(self, name:str) :
        if name not in self.__cache: return None
        file_path = self.__cache[name]
        if isinstance(self.__cache[name], Path) :
            with open(file_path, 'rb') as _f :
                self.__cache[name] = MCStructureManage.CommonStructure.from_buffer(_f)
        return self.__cache[name]

    def set_structure(self, name:str, structure:CommonStructure, mode:Literal["disk", "memory"]="disk") -> None:
        self.__cache[name] = structure
        if mode == "memory" or self.__challenge : return None
        self.__root_dir.mkdir(parents=True, exist_ok=True)
        file_path = self.__root_dir / f"{name}.mcstructure"
        with open(file_path, 'wb') as _f : structure.save_as(_f, MCStructureManage.Codecs.MCSTRUCTURE)


    def create_structure(self, dimension, start_pos:Sequence[int], end_pos:Sequence[int],
            include_blocks:bool=True, include_entities:bool=True, unload_ok:bool=False) -> CommonStructure:
        from .dimension import Dimension, UnloadedChunksError
        from package.MCBELab.block_entity import GetNbtUID, GenerateBlockEntityNBT
        if not isinstance(dimension, Dimension) : raise ValueError("无效的dimension参数")

        dim_height = dimension.Height
        dim_height_min = dimension.HeightMin
        x1, y1, z1 = (math.floor(i) for i in start_pos[:3])
        x2, y2, z2 = (math.floor(i) for i in end_pos[:3])
        if x1 > x2 : x1, x2 = x2, x1
        if y1 > y2 : y1, y2 = y2, y1
        if z1 > z2 : z1, z2 = z2, z1
        if y1 < dimension.HeightMin : y1 = dimension.HeightMin
        if y2 >= dimension.HeightMax : y2 = dimension.HeightMax-1
        size_x, size_y, size_z = x2 - x1 + 1, y2 - y1 + 1, z2 - z1 + 1
        StructureObj = CommonStructure((size_x, size_y, size_z))
        target = StructureObj.block_index
        # 记录结构的世界原点：加载时实体的相对坐标 = 存档 Pos - origin
        StructureObj.origin[0], StructureObj.origin[1], StructureObj.origin[2] = x1, y1, z1

        if include_blocks :
            #转移方块调色板数据
            struct_blocks:List[CommonStructure.BLOCKTYPE] = []
            struct_blocks_nbt_int_tag:List[Union[None, int]] = []
            for _permutation in dimension.Permutations :
                struct_block = CommonStructure.BLOCKTYPE(_permutation.name, _permutation.states)
                struct_blocks.append(struct_block)
                __tag = GetNbtUID(_permutation.name)
                if __tag == 1 : struct_blocks_nbt_int_tag.append(1)
                elif __tag == 2 : struct_blocks_nbt_int_tag.append(2)
                else : struct_blocks_nbt_int_tag.append(None)
            StructureObj.block_palette.__init__(struct_blocks)

            # 涉及的 chunk 范围
            cx_min, cx_max, cz_min, cz_max = x1//16, x2//16, z1//16, z2//16
            # ---- 1. 预校验：所有涉及 chunk 已加载且活跃 ----
            if not unload_ok :
                for cx in range(x1//16*16, (x2//16*16)+16, 16):
                    for cz in range(z1//16*16, (z2//16*16)+16, 16):
                        if not dimension.is_chunk_active((cx, 0, cz)) : 
                            raise UnloadedChunksError(f"区块{(cx, cz)}不是活跃区块")
            # ---- 2. 逐 chunk、逐行切片拷贝 ----
            for cx in range(cx_min, cx_max + 1):
                for cz in range(cz_min, cz_max + 1):
                    try : chunk = dimension.__get_chunk__((cx, cz), False)
                    except : continue
                    src = chunk.BlockIndex

                    # 该 chunk 与请求范围的交集（全局坐标）
                    posx_low = max(cx*16, x1)
                    posx_high = min(cx*16 + 15, x2)
                    chunk_z_low = max(cz*16, z1) % 16
                    chunk_z_high = (min(cz*16 + 15, z2) % 16) + 1
                    z_len = chunk_z_high - chunk_z_low
                    struct_z_low = cz*16 + chunk_z_low - z1        # ★ 外层算一次

                    for chunk_x in range(posx_low%16, (posx_high%16)+1) :
                        for chunk_y in range(y1-dim_height_min, y2+1-dim_height_min) :
                            chunk_idx_origin = (chunk_x * dim_height + chunk_y) * 16
                            src_start = chunk_idx_origin + chunk_z_low
                            src_end = chunk_idx_origin + chunk_z_high
                            struct_idx_origin = ((cx*16+chunk_x-x1) * size_y + (chunk_y+dim_height_min-y1)) * size_z
                            tgt_start = struct_idx_origin + struct_z_low
                            tgt_end = tgt_start + z_len
                            scr_sclice = src[src_start:src_end]
                            target[tgt_start:tgt_end] = scr_sclice

                            for idx, block_idx in enumerate(scr_sclice) :
                                int_tag = struct_blocks_nbt_int_tag[block_idx]
                                if not int_tag : continue      # 只有容器 / 命令方块带方块实体数据

                                # 方块实体数据不在调色板里，要从世界里的方块对象上读
                                world_pos = (cx * 16 + chunk_x,
                                    chunk_y + dim_height_min,
                                    cz * 16 + chunk_z_low + idx)
                                try : block_obj = dimension.get_block(world_pos)
                                except Exception : continue

                                block_nbt = block_obj.serialization()
                                if block_nbt is None : continue
                                StructureObj.block_nbt[tgt_start + idx] = block_nbt

        else : StructureObj.block_index.clear()

        if include_entities :
            from .entity import Entity, Player
            for entity in dimension.EntityCache :
                if not isinstance(entity, Entity) or isinstance(entity, Player) : continue
                if not entity.IsValid : continue
                if entity.VehicleEntity is not None : continue      # 乘客随载具一起序列化，避免重复
                pos = entity.Pos
                if not(x1 <= math.floor(pos[0]) <= x2) : continue
                if not(y1 <= math.floor(pos[1]) <= y2) : continue
                if not(z1 <= math.floor(pos[2]) <= z2) : continue

                try : entity_tag = entity.serialization()
                except Exception : traceback.print_exc() ; continue
                StructureObj.entity_nbt.append(entity_tag)

        return StructureObj

    def place_structure(self, name:str, dimension, to_pos:Sequence[float],
            rotation:Literal["0_degrees", "90_degrees", "180_degrees", "270_degrees"]="0_degrees",
            mirror:Literal["none", "x", "z", "xz"]="none",
            include_entities:bool=True, include_blocks:bool=True,
            integrity:float=100.0, seed:str=None) :
        """
        把已加载的结构放到 dimension 的 to_pos 处（一次性放置，不做逐方块/逐层动画）。
        -----------------------
        * rotation   : 0/90/180/270 度，先做镜像再旋转（与命令参数顺序一致）
        * mirror     : none / x / z / xz
        * integrity  : 完整度百分比，0~100；<100 时按比例随机跳过方块
        * seed       : 完整度随机种子，None 表示用随机序列
        * waterlogged 与 CommonStructure.contain_index 按约定不处理
        -----------------------
        :return: 本次放置生成并登记进世界的实体列表（include_entities=False 时为空）
        """
        from .dimension import Dimension, UnloadedChunksError
        from .entity import Entity

        if not isinstance(dimension, Dimension) : raise TypeError("dimension 传入了非维度对象")
        if len(to_pos) < 3 : raise ValueError("to_pos 至少需要 3 个分量")

        structure_obj = self.get_structure(name)
        if structure_obj is None : raise ValueError("不存在的结构：%s" % name)

        main_thread = dimension.MainThread
        BlockPermutation = main_thread.SimulatorModule.BlockPermutation
        size = [int(i) for i in structure_obj.size]
        origin = [int(i) for i in structure_obj.origin]
        start = [math.floor(i) for i in to_pos[:3]]
        height_min, height_max = dimension.HeightMin, dimension.HeightMax
        rng = random.Random(seed) if seed is not None else random.Random()

        def transform(pos_x:int, pos_z:int) -> Tuple[int, int] :
            """先镜像再旋转"""
            mirror_x, mirror_z = pos_x, pos_z
            if mirror in ("x", "xz") : mirror_x = size[0] - 1 - mirror_x
            if mirror in ("z", "xz") : mirror_z = size[2] - 1 - mirror_z
            if rotation == "90_degrees" : mirror_x, mirror_z = size[2] - 1 - mirror_z, mirror_x
            elif rotation == "180_degrees" : mirror_x, mirror_z = size[0] - 1 - mirror_x, size[2] - 1 - mirror_z
            elif rotation == "270_degrees" : mirror_x, mirror_z = mirror_z, size[0] - 1 - mirror_x
            return mirror_x, mirror_z

        # 预扫描：目标包围盒覆盖的区块必须都在内存里，避免放到一半才抛异常
        if include_blocks and start[1] < height_max and start[1] + size[1] - 1 >= height_min :
            if rotation in ("90_degrees", "270_degrees") :
                extent_x, extent_z = size[2], size[0]
            else :
                extent_x, extent_z = size[0], size[2]
            for chunk_x in range(start[0] // 16, (start[0] + extent_x - 1) // 16 + 1) :
                for chunk_z in range(start[2] // 16, (start[2] + extent_z - 1) // 16 + 1) :
                    if not dimension.is_chunk_active((chunk_x * 16, 0, chunk_z * 16)) :
                        raise UnloadedChunksError("区块(%d, %d)未载入内存，无法放置结构" % (chunk_x, chunk_z))

        # 遍历所有要放的方块（含完整度随机跳过）
        if include_blocks and structure_obj.block_index :
            for pos_x in range(size[0]) :
                for pos_y in range(size[1]) :
                    for pos_z in range(size[2]) :
                        index = (pos_x * size[1] + pos_y) * size[2] + pos_z
                        block = structure_obj.block_palette[structure_obj.block_index[index]]
                        if block is None or block.name == "minecraft:structure_void": continue
                        
                        offset_x, offset_z = transform(pos_x, pos_z)
                        target = (start[0] + offset_x, start[1] + pos_y, start[2] + offset_z)
                        if not(height_min <= target[1] < height_max) : continue
                        if integrity < 100 and rng.uniform(0, 100) > integrity : continue
                        permutation = BlockPermutation(block.name, dict(block.states))

                        dimension.set_block_permutation(target, permutation)
                        block_nbt = structure_obj.block_nbt.get(index)
                        if block_nbt is not None :
                            block_obj = dimension.get_block(target)
                            block_obj.deserialization(block_nbt)
                            # deserialization 会把 x/y/z 读成结构里的原始坐标，
                            # 放到新位置后必须改回目标坐标，否则缓存的方块实体位置是错的
                            block_obj.x = target[0]
                            block_obj.y = target[1]
                            block_obj.z = target[2]

        # 实体：位置 = 存档 Pos - structure_world_origin + 放置起点，并同步旋转/镜像
        entity_list:List["Entity"] = []
        if include_entities and structure_obj.entity_nbt :
            EntityClass = main_thread.SimulatorModule.Entity
            for entity_tag in list(structure_obj.entity_nbt) :
                pos_tag = entity_tag.get("Pos")
                if not isinstance(pos_tag, nbt.TAG_List) or len(pos_tag) != 3 : continue
                offset_x = float(pos_tag[0].value) - origin[0]
                offset_y = float(pos_tag[1].value) - origin[1]
                offset_z = float(pos_tag[2].value) - origin[2]
                if mirror in ("x", "xz") : offset_x = size[0] - 1 - offset_x
                if mirror in ("z", "xz") : offset_z = size[2] - 1 - offset_z
                if rotation == "90_degrees" : offset_x, offset_z = size[2] - 1 - offset_z, offset_x
                elif rotation == "180_degrees" : offset_x, offset_z = size[0] - 1 - offset_x, size[2] - 1 - offset_z
                elif rotation == "270_degrees" : offset_x, offset_z = offset_z, size[0] - 1 - offset_x

                target_pos = [start[0] + offset_x, start[1] + offset_y, start[2] + offset_z]
                if not(height_min <= target_pos[1] < height_max) : continue

                entity = EntityClass.deserialization(entity_tag, dimension, enable_old_uniqueID=False)
                if entity is None : continue
                for index in range(3) : entity.Pos[index] = np.float32(target_pos[index])

                # 朝向：先镜像再旋转（与方块变换一致）
                yaw = float(entity.Rotation[0])
                if mirror in ("x", "xz") : yaw = -yaw
                if mirror in ("z", "xz") : yaw = 180.0 - yaw
                if rotation == "90_degrees" : yaw += 90.0
                elif rotation == "180_degrees" : yaw += 180.0
                elif rotation == "270_degrees" : yaw += 270.0
                entity.Rotation[0] = np.float32(yaw % 360.0)

                chunk = dimension.__load_chunk__((math.floor(target_pos[0]) // 16, math.floor(target_pos[2]) // 16))
                if entity not in chunk.Entities : chunk.Entities.append(entity)
                if entity not in dimension.EntityCache : dimension.EntityCache.append(entity)
                entity_list.append(entity)

        return entity_list

class TerminalManager :

    def __init__(self, main_thread:"MinecraftSimulator") -> None :
        from .. import CommandClass
        from ..DebugUtility import DebugManager
        self.MainThread = main_thread
        Overworld = self.MainThread.DimensionManager.get_dimension("overworld")

        self.TerminalSending:bool = False
        self.TerminalCommand:str = ""
        self.TerminalRunCallback:Callable[[List[Tuple[int, Union[ParserResult, 
            CommandClass.CompileError, CommandClass.CommandResult]]]], None] = None                #终端命令执行回调函数
        self.DefaultContext = CommandClass.CommandContext("Server", Overworld, [0, 0, 0], [0, 0])

        self.DebugManager:DebugManager = DebugManager(self.MainThread)

    def __tick__(self) :
        if not self.TerminalSending : return None
        if self.TerminalRunCallback :
            self.TerminalRunCallback(self.__execute())
        self.TerminalCommand = ""
        self.TerminalSending = False

    def __execute(self) :
        from .. import CommandClass
        PASS_PATTERN = re.compile(r'^pass\s+(\d+)$')
        TerminalFeedback:List[Tuple[int, Union[ParserResult, 
            CommandClass.CompileError, CommandClass.CommandResult]]] = []
        RELOAD_PATTERN = re.compile(r'^#reload$')

        lines = self.TerminalCommand.split("\n")
        reload_lines = set()
        # ---------- 预扫描：优先执行 #reload ----------
        for line, raw_line in enumerate(lines):
            content = raw_line.strip()
            if RELOAD_PATTERN.match(content) :
                if not reload_lines :
                    feedback = (line, self.run_command(raw_line))
                    TerminalFeedback.append(feedback)
                reload_lines.add(line)

        skip_remaining = 0
        for line, raw_line in enumerate(lines) :
            content = raw_line.strip()
            if not content : continue             #空行不计入 skip

            # 已经优先执行过的 #reload，跳过
            if line in reload_lines: continue

            # ---------- 1. 分析终端命令，注释无视 skip----------
            if content.startswith("#") :
                feedback = (line, self.run_command(raw_line))
                TerminalFeedback.append( feedback )
                continue

            # ---------- 2. 跳过 ----------
            if skip_remaining > 0 : 
                skip_remaining -= 1
                continue

            # ---------- 3. end：立即终止 ----------
            if content == "end" : break

            # ---------- 4. pass <int> ----------
            re_result = PASS_PATTERN.match(content)
            if re_result :
                skip_remaining = int(re_result.group(1))
                continue

            # ---------- 5. 执行普通命令 ----------
            result = self.MainThread.CommandManager.run_command(
                self.DefaultContext, raw_line, self.MainThread.GameVersion)
            TerminalFeedback.append( (line, result) )

        return TerminalFeedback


    def run_command(self, command:str) :
        from .. import DebugUtility

        call_obj = DebugUtility.Terminal_Compiler(self.MainThread, command)
        if call_obj is None : return None
        elif isinstance(call_obj, ParserResult) : return call_obj
        else : return call_obj(self.DefaultContext, self.MainThread)

    def set_run_callback(self, callback:Callable[[List[Tuple[str, Any]]], None]) :
        self.TerminalRunCallback = callback

    def set_command(self, s:str) :
        self.TerminalCommand = s
        self.TerminalSending = True

class SimulatorModule :

    def __init__(self, context:"MinecraftSimulator") :
        from .sundries_type import bind_context
        from .entity import Entity, Player
        from .block  import BlockPermutation
        from .item   import ItemStack
        self.Entity:Type[Entity] = bind_context(context)(Entity)
        self.Player:Type[Player] = bind_context(context)(Player)
        self.ItemStack:Type[ItemStack] = bind_context(context)(ItemStack)
        self.BlockPermutation:Type[BlockPermutation] = bind_context(context)(BlockPermutation)

class FunctionScheduledManager :
    """
    /schedule 的计划表。

    四类计划：
        delay                       —— 若干刻后执行一次（t 刻 / s 秒 / d 天）
        on_area_loaded area         —— 矩形区域内的全部区块载入后执行一次
        on_area_loaded circle       —— 中心区块周围半径 r 个区块（切比雪夫距离，即正方形）
                                       内的全部区块载入后执行一次
        on_area_loaded tickingarea  —— 指定常加载区域出现后执行一次

    命中后计划即被移除；函数体从 GameSource.MCFUNCTIONS 中查找并执行。
    """

    UNIT_TICKS = {"t": 1, "s": 20, "d": 24000}

    def __init__(self, main_thread:"MinecraftSimulator") :
        self.MainThread = main_thread
        self.__delay:List[List[Any]] = []                       # [函数名, 剩余刻]
        self.__area:List[Dict[str, Any]] = []                   # 区域计划


    # ───────────────────────── 查询 ─────────────────────────
    def __all_loaded(self, dimension, start:Tuple[int, int], end:Tuple[int, int]) -> bool :
        from .dimension import Dimension
        if not isinstance(dimension, Dimension) : raise TypeError("dimension 传入了非维度对象")

        for cx in range(start[0], end[0] + 1) :
            for cz in range(start[1], end[1] + 1) :
                if not dimension.is_chunk_active((cx * 16, 0, cz * 16)) : return False
        return True

    def __tickingarea_loaded(self, dimension, name:str) -> bool :
        from .dimension import Dimension
        if not isinstance(dimension, Dimension) : raise TypeError("dimension 传入了非维度对象")
        return dimension.TickingArea.has_tickingarea(name)

    def __to_chunk(self, pos:Sequence[float]) -> Tuple[int, int] :
        return math.floor(pos[0]) // 16, math.floor(pos[2]) // 16

    # ───────────────────────── 添加计划 ─────────────────────────
    def add_delay(self, function:str, time:int, unit:str="t", replace:bool=True) :
        """加入延时计划；replace=True 时先移除该函数的旧延时计划（默认行为）"""
        if replace : self.clear_delay(function)
        ticks = max(0, int(time)) * self.UNIT_TICKS.get(unit.lower(), 1)
        if time == 0 : return self.__run(function, immediately=True)
        else : self.__delay.append([function, ticks])
        return ticks

    def add_area(self, function:str, context, start_pos:Sequence[float],
            end_pos:Sequence[float]) :
        """矩形区域；区域已全部载入则立即执行"""
        from ..CommandClass.__private import CommandContext
        if not isinstance(context, CommandContext) : raise TypeError("context 传入了非上下文对象")
        x1, z1 = self.__to_chunk(start_pos)
        x2, z2 = self.__to_chunk(end_pos)
        return self.__add_area(function, context, (min(x1, x2), min(z1, z2)),
            (max(x1, x2), max(z1, z2)))

    def add_circle(self, function:str, context, center_pos:Sequence[float], radius:int) :
        """圆形区域；半径单位为区块，按切比雪夫距离展开为正方形"""
        from ..CommandClass.__private import CommandContext
        if not isinstance(context, CommandContext) : raise TypeError("context 传入了非上下文对象")
        cx, cz = self.__to_chunk(center_pos)
        r = max(0, int(radius))
        return self.__add_area(function, context, (cx-r, cz-r), (cx+r, cz+r))

    def add_tickingarea(self, function:str, context, name:str) :
        """常加载区域；已经存在则立即执行，否则等它被创建"""
        from ..CommandClass.__private import CommandContext
        if not isinstance(context, CommandContext) : raise TypeError("context 传入了非上下文对象")
        if self.__tickingarea_loaded(context.dimension, name) :
            return self.__run(function, context, immediately=True)
        self.__area.append({"Function":function, "Context":context, "TickingArea":name})
        return True

    def __add_area(self, function:str, context, start:Tuple[int, int], end:Tuple[int, int]) :
        from ..CommandClass.__private import CommandContext
        if not isinstance(context, CommandContext) : raise TypeError("context 传入了非上下文对象")
        if self.__all_loaded(context.dimension, start, end) :
            return self.__run(function, context, immediately=True)
        self.__area.append({"Function":function, "Context":context, "Start":start, "End":end})
        return True

    # ───────────────────────── 移除计划 ─────────────────────────
    def clear(self, function:str) -> int :
        """移除该函数的全部计划（延时 + 区域）"""
        return self.clear_delay(function) + self.clear_area(function)

    def clear_delay(self, function:str) -> int :
        return self.__remove(self.__delay, lambda e : e[0] == function)

    def clear_area(self, function:str) -> int :
        return self.__remove(self.__area, lambda e : e["Function"] == function)

    def clear_tickingarea(self, name:str, function:str=None) -> int :
        """按常加载区域名移除；function 为 None 时移除该区域的全部计划"""
        return self.__remove(self.__area, lambda e : e.get("TickingArea") == name
            and (function is None or e["Function"] == function))

    @staticmethod
    def __remove(entries:list, match:Callable[[Any], bool]) -> int :
        before = len(entries)
        entries[:] = [entry for entry in entries if not match(entry)]
        return before - len(entries)

    # ───────────────────────── 每刻推进 ─────────────────────────
    def __tick__(self) :
        for entry in list(self.__delay) :
            if all(e is not entry for e in self.__delay) : continue     # 已被其他计划清除
            entry[1] -= 1
            if entry[1] <= 0 :
                self.__delay[:] = [e for e in self.__delay if e is not entry]
                self.__run(entry[0])

        for entry in list(self.__area) :
            if all(e is not entry for e in self.__area) : continue      # 已被其他计划清除
            if entry.get("TickingArea") is not None :
                if not self.__tickingarea_loaded(entry["Context"].dimension, entry["TickingArea"]) : continue
            else :
                if not self.__all_loaded(entry["Context"].dimension, entry["Start"], entry["End"]) : continue
            self.__area[:] = [e for e in self.__area if e is not entry]
            self.__run(entry["Function"], entry["Context"])

    # ───────────────────────── 执行 ─────────────────────────
    def __run(self, function:str, context=None, immediately=False) :
        from ..CommandClass import CommandContext, CommandResult
        game = self.MainThread
        registry = game.GameSource.MCFUNCTIONS
        if function not in registry : return None

        if context is None : context = CommandContext("Server", 
            game.DimensionManager.get_dimension("overworld"),
            list(game.MinecraftWorld.SpawnLocation), [0, 0])

        if immediately : return game.CommandManager.run_command(context, f"function {function}", game.GameVersion)
        result:CommandResult = game.CommandManager.run_command(context, f"function {function}", game.GameVersion)
        result.output = "[/schedule达成条件]" + result.output
        test_mode = self.MainThread.DebugTerminal.DebugManager.__get_feedback__()
        if test_mode : test_mode.set_result(result)

class CommandManager:

    def __init__(self, simulator:"MinecraftSimulator") :
        from .. import CommandClass
        self.Simulator = simulator
        self.SyntaxErrorData: Dict[str, MCCommandParser.ParserResult] = {}
        self.CompileErrorData: Dict[str, CommandClass.CompileError] = {}
        self.CompileData: Dict[str, RunTimeCallback] = {}

    def compile(self, command:str, version:Tuple[int, int, int]=None) :
        from .. import CommandClass

        version = self.Simulator.GameVersion if version is None else version
        search_key = (command, version)
        if search_key in self.CompileData : return self.CompileData[search_key]
        if search_key in self.CompileErrorData : return self.CompileErrorData[search_key]
        if search_key in self.SyntaxErrorData : return self.SyntaxErrorData[search_key]

        parser_result = MCCommandParser.Start_Tokenizer_V2(command, version)
        if not parser_result.success : 
            self.SyntaxErrorData[search_key] = parser_result
            return parser_result

        call_func = CommandClass.Start_Compile(self.Simulator, parser_result)
        if isinstance(call_func, CommandClass.CompileError): self.CompileErrorData[search_key] = call_func
        else: self.CompileData[search_key] = call_func
        return call_func

    def run_command(self, context, command:str, version:Tuple[int, int, int]=None) :
        from .. import CommandClass
        context: CommandClass.CommandContext

        if not command.strip() : return None
        version = self.Simulator.GameVersion if version is None else version
        search_key = (command, version)
        callback = self.CompileData.get(search_key)
        if not callback : callback = self.compile(command, version)
        if not callable(callback) : return callback

        try : response:CommandClass.CommandResult = callback(context, self.Simulator)
        except Exception as e : raise RuntimeError("Command run faild", callback, command) from e
        return response

    def search_entity(self, selector_string:str) :
        from .. import CommandClass
        Overworld = self.Simulator.DimensionManager.get_dimension("overworld")
        DefaultContext = CommandClass.CommandContext("Server", Overworld, [0, 0, 0], [0, 0])
        result = self.run_command(DefaultContext, "testfor %s" % selector_string)
        if isinstance(result, CommandClass.CommandResult): 
            if not result.success : return []
            return list(result.affected_entities[0][1])
        elif isinstance(result, CommandClass.CompileError): raise result
        else : raise RuntimeError("selector字符串含有语法错误")

class MinecraftSimulator :
    
    GameVersion = (26, 50, 0)

    def __init__(self, world_path:Path, challenge:bool=False) :
        from .world import World
        from .entity import Player
        from .loot import LootTableManager
        from .cb_run import CommandBlockRunner

        self.WorldPath = world_path
        self.LevelName = "New_World"                              #模拟名(可赋值)
        self.IsChallenge:bool = challenge                         #每周挑战标志位(不可赋值)
        self.IsGameStartup:bool = False                           #模拟初始化标志位(不可赋值)
        self.IsGameRunning:bool = False                           #模拟开始运行标志位(不可赋值)
        self.IsGamePausing:bool = False                           #模拟暂停运行标志位(可赋值)
        self.IsGameError:bool = False                             #模拟错误终止标志位(不可赋值)
        self.IsGameEnding:bool = False                            #模拟正常停止标志位(不可赋值)

        self.ErrorCallback:Callable[[str, str], None] = None                 #内部代码异常回调函数
        self.WebsiteRegister:Callable[[Union[bytes, str]], str] = None       #临时网页注册函数（输入网页内容，返回可访问的网站链接）

        self.SimulatorModule = SimulatorModule(self)                                           # 包含模拟世界上下文的对象
        self.TickScheduler = TickEventScheduler()                                              # 延时/循环事件管理器
        self.StructureManage = StructureManager(self)                                          # mcstructure文件管理器(磁盘交互)
        self.GameSource = StartupGameSource(self)                                              # 定义文件加载器(磁盘交互)
        self.LootManager = LootTableManager(self)                                              # 战利品管理器
        self.MinecraftWorld = World(self)                                                      # 世界数据对象(磁盘交互)
        self.DimensionManager = DimensionManager(self)                                         # 维度管理器(磁盘交互)
        self.CommandManager = CommandManager(self)                                             # 命令管理器
        self.DebugTerminal = TerminalManager(self)                                             # 控制终端管理器
        self.FunctionScheduled = FunctionScheduledManager(self)                                # MC函数延时管理器
        self.CommandBlockRunner = CommandBlockRunner(self)                                     # 命令方块执行器

        self.OnlinePlayer:List[Player] = [                                           ]         # 在线玩家列表
        self.LoopThread:threading.Thread = threading.Thread(target=self.__game_looping__)      # Tick循环线程

        try : 
            with open(self.WorldPath/"levelname.txt", mode="r", encoding="utf-8") as _f :
                self.LevelName = _f.read().replace("\n", "")
        except : self.LevelName = "New_World"

    def __setattr__(self, name, value):
        if hasattr(self, "IsGameEnding") and self.IsGameEnding : raise RuntimeError("Simulator实例已停止运行")
        super().__setattr__(name, value)


    def player_serialization(self):
        if self.IsChallenge or (not self.OnlinePlayer) : return None

        player_file = self.WorldPath / "playerdata.nbt"
        dict1 = nbt.TAG_Compound()
        for player in self.OnlinePlayer: dict1[str(player.UniqueID)] = player.serialization()
        nbt.write_to_nbt_file(player_file, dict1, "gzip", "little")

    def player_deserialization(self, default_count=5):
        PlayerType = self.SimulatorModule.Player

        def reset_player() :
            for i in range(len(self.OnlinePlayer), default_count) : 
                _player = PlayerType()
                _player.Dimension = self.DimensionManager.get_dimension("overworld")
                _player.CustomName = "Player" + str(i)
                _player.Pos[0] += np.float32( random.random() * 32 )
                _player.Pos[1] += np.float32( random.random() * 32 )
                _player.Pos[2] += np.float32( random.random() * 32 )
                self.OnlinePlayer.append(_player)

        if self.IsChallenge: 
            reset_player()
            return None

        player_file = self.WorldPath / "playerdata.nbt"
        self.OnlinePlayer.clear()

        try : tag = nbt.read_from_nbt_file(player_file, "gzip", "little").get_tag()
        except : reset_player()
        else :
            if not isinstance(tag, nbt.TAG_Compound) : reset_player()
            else :
                for _, player_tag in tag.items() :
                    player = PlayerType.deserialization(player_tag)
                    if isinstance(player, PlayerType): self.OnlinePlayer.append(player)
                if len(self.OnlinePlayer) < 5 : reset_player()


    def __start_up__(self, load_player:bool=True) :
        if self.IsGameEnding : raise RuntimeError("Simulator实例已停止运行")

        self.IsGameStartup = True
        self.GameSource.deserialization()
        self.MinecraftWorld.deserialization()
        self.DimensionManager.deserialization()
        if load_player : self.player_deserialization()

        self.IsGameStartup = False
        self.IsGameRunning = True
        self.LoopThread.start()

    def __ending__(self) :
        if self.IsGameEnding : raise RuntimeError("Simulator实例已结束")
        self.IsGameRunning = False
        if self.LoopThread.ident is None : 
            self.IsGameEnding = True ; return None
        if self.IsChallenge : 
            self.IsGameEnding = True ; return None

        os.makedirs(self.WorldPath, exist_ok=True)
        with open(self.WorldPath/"levelname.txt", mode="w+", encoding="utf-8") as _f : 
            _f.write(self.LevelName)
        self.MinecraftWorld.serialization()
        self.DimensionManager.serialization()
        self.player_serialization()
        
        self.IsGameEnding = True

    def __game_looping__(self) :
        while self.IsGameRunning :
            try : 
                if not self.IsGamePausing :
                    self.MinecraftWorld.__tick__()
                    self.DimensionManager.__tick__()
                    for _player in self.OnlinePlayer : _player.__tick__()
                    self.TickScheduler.__tick_start__()
                    self.CommandBlockRunner.__tick__()
                    #终端命令必须在 __tick_end__ 之前执行：测试窗口的“建记录”回调排的是
                    #下一拍的 start 桶，只有在这里注册才能赶在下一拍命令方块执行之前生效，
                    #否则窗口第一拍的执行结果会因为没有记录而被丢弃
                    self.FunctionScheduled.__tick__()
                    self.DebugTerminal.__tick__()
                    self.TickScheduler.__tick_end__()
            except : 
                self.IsGameRunning = False
                self.IsGameError = True
                if self.ErrorCallback : self.ErrorCallback(
                "游戏运行出现错误\n请查看日志获取详细信息", traceback.format_exc())
                break
            else : time.sleep(0.1)

        self.__ending__()



