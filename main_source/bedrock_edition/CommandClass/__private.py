from dataclasses import dataclass, field
from .. import Constants, np, MCCommandParser, MCStructureManage
from ..GameClass.entity import Entity, Player
from ..GameClass.block import BlockPermutation
from ..GameClass.item import ItemStack, ItemDurabilityComponent
from ..GameClass.item import ItemEnchantableComponent
from ..GameClass.dimension import Dimension
from ..GameClass import entity as EntityDefine
from ..GameClass.thread import MinecraftSimulator
from typing import Dict, Union, List, Tuple, Literal, Callable, Iterable, Optional
import struct, io, json


# 方块操作记录（CommandResult.affected_blocks）——用"方块调色板下标"描述被改动的方块，
# 下标即 context.dimension.Permutations 中的位置（同一维度内有效）：
#   ("setblock", x, y, z, block_index)
#   ("fill",  x1, y1, z1, x2, y2, z2, block_index, replace_condition_index)
#   ("clone", x1, y1, z1, x2, y2, z2, x3, y3, z3, filter_condition_index)
#   ("structure_save", x1, y1, z1, x2, y2, z2, name)
#   ("structure_load", x1, y1, z1, rotate, mirror, name)
# 坐标均为方块坐标：(x1,y1,z1)~(x2,y2,z2) 是源区域（fill 里就是填充区域）的两个端点且已排序，
# (x3,y3,z3) 是 clone 的目标起点；
# 末位是该操作涉及的"第二个方块"（fill 的替换条件方块 / clone 的 filter 过滤方块）的调色板下标，
# 该方块不存在、或条件谓词无法唯一确定某个方块时为 None。
# 1 -> "setblock"   
# 2 -> "fill-destroy"    3 -> "fill-hollow"   4 -> "fill-keep"   5 -> "fill-outline"   6 -> "fill-replace"
# 10 -> "clone-replace"        11 -> "clone-masked"        12 -> "clone-filtered"
# 13 -> "clone-replace-move"   14 -> "clone-masked-move"   15 -> "clone-filtered-move"
# 20 -> "structure_save"   21 -> "structure_load"
BlockOP = Union[
    Tuple[Literal[1], int, int, int, int],
    Tuple[Literal[2,3,4,5,6], int, int, int, int, int, int, int, Optional[int]],
    Tuple[Literal[10,11,12,13,14,15], int, int, int, int, int, int, int, int, int, Optional[int],
    Tuple[Literal[20], int, int, int, int, int, int, str],
    Tuple[Literal[21], int, int, int, str, Literal[0,1,2,3], Literal[0,1,2,3]]
    #rotate: 0,1,2,3 -> 0/90/180/270 度；mirror: 0,1,2,3 -> "none","x","z","xz"
]]
#实体操作记录
# 1 -> "none"   2 -> "summon"   3 -> "kill"    4 -> "tp"
EntityOP = Union[
    Tuple[Literal[1,2,3], List[Entity]],
    Tuple[Literal[4], List[Entity], Literal[0, 1, 2, 3], float, float, float] #0, 1, 2, 3是维度
]
#粒子操作记录
# 0 -> "add"
ParticleOP = Union[
    Tuple[Literal[0], float, float, float],
]


MCCommandCall = Callable[[MinecraftSimulator, "CommandContext"], "CommandResult"]
SelectorCallFunction = Callable[[MinecraftSimulator, "CommandContext"], List[Entity]]
PosCallFunction = Callable[["CommandContext"], Tuple[np.float32, np.float32, np.float32]]
RotationCallFunction = Callable[["CommandContext"], Tuple[np.float32, np.float32]]
BlockConditionCall = Callable[[BlockPermutation], bool]
ItemStackApplierCall = Callable[[ItemStack], ItemStack]
JsonTextCall = Callable[["CommandContext", MinecraftSimulator], str]

@dataclass
class CompileError(Exception):
    """所有命令编译异常的基类"""
    message: str
    start_index: int  # 在扁平 TokenList 中的起始位置
    end_index: int    # 结束位置（用于高亮错误区域）
    parser_result: MCCommandParser.ParserResult = None

    def __post_init__(self) -> None:
        super().__init__(self.message)

    def __str__(self) -> str:
        base = f"[位置 {self.start_index}-{self.end_index}] {self.message}"
        return base

class CommandContext :
    """
    命令上下文对象（标准类实现）
    CommandContext序列化:
        int64   executor_id       // 执行者 UniqueID，若无则为 0
        int16   dimension         // 0=主世界  1=地狱  2=末地
        float32 pos_x
        float32 pos_y
        float32 pos_z
        float32 ry
        float32 rx
    """
    DIMENSION_ID_MAP = {"overworld": 0, "nether": 1, "the_end": 2}

    def __init__(self, executer: Union[Entity, Literal["Server", "CommandBlock"]], 
        dimension:Dimension, pos:List[float], rotate:List[float]):
        self.executer = executer
        self.dimension = dimension
        self.location = [np.float32(i) for i in pos]
        self.rotation = [np.float32(i) for i in rotate]

    def __repr__(self) -> str:
        return (
            f"CommandContext(executer={self.executer!r}, "
            f"dimension={self.dimension}, pos={self.location!r}, "
            f"rotate={self.rotation!r})"
        )


    def with_executor(self, entity:Optional[Entity]) -> 'CommandContext':
        return self.__class__(entity, self.dimension, self.location, self.rotation)

    def with_position(self, pos:List[float]) -> 'CommandContext':
        return self.__class__(self.executer, self.dimension, pos, self.rotation)

    def with_dimension(self, dim:Dimension) -> 'CommandContext':
        scale1 = Constants.DIMENSION_INFO[self.dimension.Identifier]["scale"]
        scale2 = Constants.DIMENSION_INFO[dim.Identifier]["scale"]
        location = self.location.copy()
        location[0] = location[0] * (scale1 / scale2)
        location[2] = location[2] * (scale1 / scale2)
        return self.__class__(self.executer, dim, location, self.rotation)

    def with_rotation(self, rot:List[float]) -> 'CommandContext':
        return self.__class__(self.executer, self.dimension, self.location, rot)


    def serialization(self) -> bytes:
        """序列化为紧凑二进制格式（小端序）"""
        if isinstance(self.executer, Entity) : executor_id = self.executer.UniqueID
        elif self.executer == "Server" : executor_id = int.from_bytes(b"\xff\xff\xff\xff\xff\xff\xff\xf0", "big", signed=True)
        elif self.executer == "CommandBlock" : executor_id = int.from_bytes(b"\xff\xff\xff\xff\xff\xff\xff\xf1", "big", signed=True)
        dim_name = self.dimension.Identifier
        dim_id = self.DIMENSION_ID_MAP.get(dim_name, 0)
        pos = [i.value for i in self.location]
        rot = [i.value for i in self.rotation]

        #打包：< 小端，q=int64, h=int16, f=float32
        return struct.pack(
            "<qhfffff",
            executor_id,
            dim_id,
            pos[0], pos[1], pos[2],
            rot[0], rot[1])

    def serialization_lightweight(self) -> dict :
        executer = self.executer
        if not isinstance(executer, str) : executer = repr(executer)

        return {
            "executer": executer,
            "dimension": Constants.DIMENSION_INFO[self.dimension.Identifier]["translate"],
            "pos": [round(float(value), 5) for value in self.location],
            "rotation": [round(float(value), 5) for value in self.rotation],
        }

@dataclass
class CommandResult :
    """
    CommandResult 的二进制序列化格式（版本 2，小端序）：

        bytes   b"CRS2"                 魔数 + 版本
        u8      success                 0/1
        string  command                 u32 字节长度 + UTF-8
        string  output                  u32 字节长度 + UTF-8
        u16     context_history 个数 + 每个 CommandContext.serialization()
        u32     child_results 个数 + 每个 (u32 字节长度 + 子结果字节)
        u8      affected_blocks 是否存在(0/1) + BlockOP 载荷
        u8      affected_entities 是否存在(0/1) + u16 条目数 + 每条 EntityOP 载荷
        u8      affected_particle 是否存在(0/1) + ParticleOP 载荷

    BlockOP 载荷（u8 op + 按类型）:
        1        setblock        : i32 x, y, z, block_index
        2~6      fill 系列       : i32 x1,y1,z1,x2,y2,z2, block_index, i32 条件方块下标(-1=None)
        10~15    clone 系列      : i32 x1,y1,z1,x2,y2,z2, x3,y3,z3, i32 过滤方块下标(-1=None)
        20       structure_save  : i32 x1,y1,z1,x2,y2,z2, string name
        21       structure_load  : i32 x,y,z, u8 rotate, u8 mirror, string name
    EntityOP 载荷（affected_entities 里每条记录对应一次实体操作，可有多条）:
        u8 op(1/2/3), u32 个数, 每个 i64 UniqueID
        op==4（tp）额外：u8 dimension, f32 x, y, z
    ParticleOP 载荷:
        u8 op(0=add), f32 x, y, z
    """

    success: bool
    command: str
    output: str
    context_history: List[CommandContext]
    affected_blocks: BlockOP = None
    affected_entities: List[EntityOP] = field(default_factory=list)
    affected_particle: ParticleOP = None
    child_results: List["CommandResult"] = ()

    MAGIC = b"CRS1"


    def set_affected_entities(self, iterable:Iterable[Entity], op:int=1, addition_data:list=()) :
        """记录一次实体操作（op：1 none / 2 summon / 3 kill / 4 tp）。tp 的 addition_data 为 (维度id, x, y, z)"""
        if op not in (1, 2, 3, 4) : raise ValueError("未知的 EntityOP 操作码：%r" % (op,))
        if op == 4 and len(addition_data) != 4 :
            raise ValueError("EntityOP(tp) 需要 addition_data=(dimension, x, y, z)")
        if op != 4 and addition_data :
            raise ValueError("只有 tp(op 4) 支持 addition_data")
        self.affected_entities.append( (op, list(iterable), *addition_data) )
        return self

    def set_affected_blocks(self, block_op:Optional[BlockOP]) :
        """记录本次命令改动的方块：传入一个 BlockOP 元组，None 表示没有方块改动"""
        self.affected_blocks = None if block_op is None else tuple(block_op)
        return self

    def set_affected_particle(self, particle_op:Tuple[int, float, float, float]) :
        self.affected_particle = particle_op
        return self


    @staticmethod
    def write_string(buf:io.BytesIO, s:str):
        data = s.encode('utf-8')
        str_len = len(data).to_bytes(4, "little", signed=False)
        buf.write(str_len)
        buf.write(data)

    @staticmethod
    def write_number(buf:io.BytesIO, fmt:str, *values) :
        buf.write(struct.pack("<" + fmt, *values))

    @classmethod
    def write_block_op(cls, buf:io.BytesIO, block_op:BlockOP) :
        """按 BlockOP 的 op 码写出对应字段"""
        op = int(block_op[0])
        cls.write_number(buf, "B", op)
        if op == 1 :
            if len(block_op) != 5 : raise ValueError("BlockOP(setblock) 字段数应为 5")
            cls.write_number(buf, "iiii", *block_op[1:])
        elif 2 <= op <= 6 :
            if len(block_op) != 9 : raise ValueError("BlockOP(fill) 字段数应为 9")
            cls.write_number(buf, "iiiiii", *block_op[1:7])
            cls.write_number(buf, "i", int(block_op[7]))
            cls.write_number(buf, "i", -1 if block_op[8] is None else int(block_op[8]))
        elif 10 <= op <= 15 :
            if len(block_op) != 11 : raise ValueError("BlockOP(clone) 字段数应为 11")
            cls.write_number(buf, "iiiiiiiii", *block_op[1:10])
            cls.write_number(buf, "i", -1 if block_op[10] is None else int(block_op[10]))
        elif op == 20 :
            if len(block_op) != 8 : raise ValueError("BlockOP(structure_save) 字段数应为 8")
            x1, y1, z1, x2, y2, z2, name = block_op[1:]
            cls.write_number(buf, "iiiiii", int(x1), int(y1), int(z1), int(x2), int(y2), int(z2))
            cls.write_string(buf, str(name))
        elif op == 21 :
            if len(block_op) != 7 : raise ValueError("BlockOP(structure_load) 字段数应为 7")
            x, y, z, rotate, mirror, name = block_op[1:]
            cls.write_number(buf, "iiiBB", int(x), int(y), int(z), int(rotate), int(mirror))
            cls.write_string(buf, str(name))
        else :
            raise ValueError("未知的 BlockOP 操作码：%r" % (op,))

    @classmethod
    def write_entity_op(cls, buf:io.BytesIO, entity_op:EntityOP) :
        """按 EntityOP 的 op 码写出实体 UniqueID 列表（tp 额外写维度与坐标）"""
        op = int(entity_op[0])
        if op not in (1, 2, 3, 4) : raise ValueError("未知的 EntityOP 操作码：%r" % (op,))

        entities = entity_op[1]
        ids = []
        for item in entities :
            if isinstance(item, Entity) : ids.append(int(item.UniqueID))
            else : raise TypeError("affected_entities 元素必须是 Entity")

        cls.write_number(buf, "BI", op, len(ids))
        for uid in ids : cls.write_number(buf, "q", uid)

        if op == 4 :
            if len(entity_op) != 6 : raise ValueError("EntityOP(tp) 字段数应为 6")
            dimension, x, y, z = entity_op[2:6]
            cls.write_number(buf, "Bfff", int(dimension), float(x), float(y), float(z))
        elif len(entity_op) != 2 :
            raise ValueError("EntityOP(none/summon/kill) 字段数应为 2")

    def serialization(self) -> bytes :
        buf = io.BytesIO()

        buf.write(self.MAGIC)                                         # 魔数 + 版本
        buf.write(b"\x01" if self.success else b"\x00")               # success
        self.write_string(buf, self.command)                          # command
        self.write_string(buf, self.output)                           # output

        # context_history：u16 个数 + 每个 CommandContext
        self.write_number(buf, "H", len(self.context_history))
        for ctx in self.context_history :
            buf.write(ctx.serialization())

        # affected_blocks
        buf.write(b"\x01" if self.affected_blocks is not None else b"\x00")
        if self.affected_blocks is not None :
            self.write_block_op(buf, self.affected_blocks)

        # affected_entities：u8 是否存在 + u16 条目数 + 每条 EntityOP
        has_entities = bool(self.affected_entities)
        buf.write(b"\x01" if has_entities else b"\x00")
        if has_entities :
            self.write_number(buf, "H", len(self.affected_entities))
            for entity_op in self.affected_entities :
                self.write_entity_op(buf, entity_op)

        # affected_particle
        buf.write(b"\x01" if self.affected_particle is not None else b"\x00")
        if self.affected_particle is not None :
            op, x, y, z = self.affected_particle
            self.write_number(buf, "Bfff", int(op), float(x), float(y), float(z))

        return buf.getvalue()

    def serialization_lightweight(self) -> dict :
        contexts = []
        for context in self.context_history :
            contexts.append(context.serialization_lightweight())

        affect_entities = []
        for entity_op in self.affected_entities :
            entities = entity_op[1]
            for entity in entities : affect_entities.append(repr(entity))

        return {
            "success": bool(self.success),
            "command": self.command,
            "output": self.output,
            "contexts": contexts,
            "affect_entities": affect_entities
        }

@dataclass
class CommandRuntimeError(Exception):
    """所有命令编译异常的基类"""
    message: str

    def __str__(self) -> str:
        base = f"{self.__class__.__name__}({self.message})"
        return base

def Quotation_String_Transfor(s: str) -> str:
    """
    去掉首尾双引号，并按指定规则处理转义
    """
    if len(s) < 2 or s[0] != '"' or s[-1] != '"':
        return s

    inner = s[1:-1]
    result = []
    i = 0
    while i < len(inner):
        ch = inner[i]
        if ch == '\\' and i + 1 < len(inner):
            nxt = inner[i + 1]
            if nxt == '\\': result.append('\\')
            elif nxt == '"': result.append('"')
            elif nxt == 'n': result.append('n')
            elif nxt == 'r': result.append('r')
            elif nxt == 't': result.append('t')
            else:
                result.append('\\')
                result.append(nxt)
            i += 2
        else:
            result.append(ch)
            i += 1

    return ''.join(result)








