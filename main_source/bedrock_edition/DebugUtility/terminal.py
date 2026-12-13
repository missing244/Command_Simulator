from . import MCCommandParser as CommandParser, GameClass, CommandClass
from typing import List, Dict, Union, Literal, Tuple, Callable
import re, functools, webbrowser, json
from .. import Constants
MinecraftSimulator = GameClass.MinecraftSimulator
CompileError = CommandClass.CompileError
CommandContext = CommandClass.CommandContext
CommandResult = CommandClass.CommandResult
ParserResult = CommandParser.ParserResult
MCCommandCall = CommandClass.MCCommandCall
MCFUNCTION_COMMAND_ERROR_START = re.compile("[ ]{0,}/")
MCFUNCTION_NONE_COMMAND = re.compile("[ ]{0,}$|[ ]{0,}#")


TerminalCommandParser = CommandParser.ParserSystem.Command_Parser( 
    CommandParser.SpecialMatch.Command_Root().add_leaves(
        CommandParser.BaseMatch.KeyWord("Command_Start","#").add_leaves(
            CommandParser.BaseMatch.Char("Command", "reload").add_leaves(
                CommandParser.BaseMatch.END_NODE
            ),
            CommandParser.BaseMatch.Char("Command", "testing").add_leaves(
                CommandParser.BaseMatch.Char("TestType", "reset").add_leaves(
                    CommandParser.BaseMatch.Enum("ResetType","all_load_chunk",
                        "all_scoreboard", "all_ticking_area").add_leaves(
                        CommandParser.BaseMatch.END_NODE
                    )
                ),
                CommandParser.BaseMatch.Char("TestType", "set_area").add_leaves(
                    CommandParser.BaseMatch.Enum("DimensionID", *list(Constants.DIMENSION_INFO)).add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.Int("Int").add_leaves(
                            CommandParser.BaseMatch.END_NODE
                        ))))))
                    )
                ),
                CommandParser.BaseMatch.Char("TestType", "set_test").add_leaves(
                    CommandParser.BaseMatch.Int("Int", min_value=1).add_leaves( 
                        CommandParser.BaseMatch.Enum("OpenWeb","false","true").add_leaves(
                            CommandParser.BaseMatch.END_NODE
                        )
                    )
                )
            ),
            CommandParser.BaseMatch.Char("Command", "command").add_leaves(
                CommandParser.BaseMatch.Enum("Argument", "tick_start_loop", "tick_end_loop",
                    "tick_start_delay", "tick_end_delay").add_leaves(
                    CommandParser.BaseMatch.Int("Int").add_leaves(
                        CommandParser.BaseMatch.AnyMsg("Command").add_leaves( CommandParser.BaseMatch.END_NODE )
                    )
                ),
            ),
            CommandParser.BaseMatch.AnyMsg("Note").add_leaves( CommandParser.BaseMatch.END_NODE )
        )
    )
)

def Terminal_Compiler(_game:MinecraftSimulator, s:str) -> Union[None, ParserResult, functools.partial] :
    Terminal_Command = {
        "reload" : command_reload,
        "testing" : command_testing,
        "command" : command_command,
    }
    parser_result = TerminalCommandParser.parser_v2(s, _game.GameVersion)
    if not parser_result.success : return parser_result
    Command = parser_result.tokens[0]["token"]
    if Command not in Terminal_Command : return None
    return Terminal_Command[Command](_game, parser_result)


def command_reload(_game:MinecraftSimulator, parser_result:ParserResult) :
    return functools.partial(reload_doing, s=parser_result.command)

def Function_Checker(_game:MinecraftSimulator) :
    from ..CommandClass import CompileError
    MCFUNCTIONS = _game.GameSource.MCFUNCTIONS
    mcfunction_error:Dict[str, List[Tuple[int, int, str, str]]] = {}

    for sub_path, (abs_path, version, contents) in MCFUNCTIONS.copy().items() :
        function_calls:List[Callable[[CommandContext, MinecraftSimulator], CommandResult]] = []
        for lines, command_str in enumerate(contents, start=1) :
            if MCFUNCTION_NONE_COMMAND.match(command_str) : continue

            _re = MCFUNCTION_COMMAND_ERROR_START.match(command_str)
            if _re :
                mcfunction_error.setdefault(abs_path, []).append( (lines, _re.end()-1, command_str, "mcfunction命令不能以/开头") )
                continue

            func_object = _game.CommandManager.compile(command_str, version)
            if isinstance(func_object, ParserResult) :
                _idx = func_object.error.pos[0]
                mcfunction_error.setdefault(abs_path, []).append( (lines, _idx, command_str, str(func_object.error)) )
                continue
            elif isinstance(func_object, CompileError) : 
                _idx = func_object.parser_result.tokens[func_object.start_index]["start"]
                mcfunction_error.setdefault(abs_path, []).append( (lines, _idx, command_str, str(func_object.message)) )
                continue
            else : function_calls.append(func_object)
        MCFUNCTIONS[sub_path] = (abs_path, version, function_calls)

    return mcfunction_error

def reload_doing(context:CommandContext, _game:MinecraftSimulator, s:str) :
    from . import CBDeployCompiler, HtmlClass
    _game.GameSource.MCFUNCTIONS.clear()
    _game.GameSource.update_BP_mcfunction()
    _game.DimensionManager.get_dimension("overworld").__reload_CB_chunk__()

    error_dict = Function_Checker(_game)
    cb_compiler = CBDeployCompiler(_game)
    cb_compiler.compile()

    if error_dict or cb_compiler.open_errors or cb_compiler.errors :
        _game.GameSource.MCFUNCTIONS.clear()
        html_content = HtmlClass.CommandLoadHTML
        for ph, data in [
            (r"/*__FUNC_COMPILE_ERRORS__*/{}", error_dict),
            (r"/*__CB_FILES__*/{}", cb_compiler.open_errors),
            (r"/*__CB_COMPILE_ERRORS__*/{}", cb_compiler.errors)]:
            html_content = html_content.replace(ph, json.dumps(data), 1)

        if _game.WebsiteRegister :
            website_str = _game.WebsiteRegister(html_content)
            HtmlClass.setTimeOut(2, webbrowser.open_new, website_str)
            return CommandResult(False, s, "文件存在错误，请注意修改\n即将打开错误反馈网页", [context])
        else : return CommandResult(False, s, "文件存在错误，请注意修改", [context])
    else : 
        cb_compiler.write_in_world()
        return CommandResult(True, s, "已成功重载函数和命令方块", [context])


def command_testing(_game:MinecraftSimulator, parser_result:ParserResult) :
    command = parser_result.command
    tokens = parser_result.tokens
    test_type = tokens[1]["token"]

    if test_type == "reset" :
        reset_type = tokens[2]["token"]
        return functools.partial(reset_test_data, s=command, reset_type=reset_type)

    if test_type == "set_area" :
        dimension = tokens[2]["token"]
        coords = [tokens[i]["token"] for i in range(3, 9)]
        start_pos, end_pos = coords[0:3], coords[3:6]
        for i in range(3) :
            if start_pos[i] > end_pos[i] : start_pos[i], end_pos[i] = end_pos[i], start_pos[i]
        return functools.partial(set_test_area, s=command, dimension=dimension,
            start_pos=tuple(start_pos), end_pos=tuple(end_pos))

    if test_type == "set_test" :
        time = tokens[2]["token"]
        web_view = tokens[3]["token"] == "true"
        return functools.partial(start_test, s=command, time=time, web_view=web_view)

    return None

def reset_test_data(context:CommandContext, _game:MinecraftSimulator, s:str, reset_type:str) :
    """#testing reset <ResetType>：清空测试环境。"""
    if reset_type == "all_load_chunk" :
        unloaded = 0
        for _, dimension in _game.DimensionManager :
            unloaded += dimension.__unload_all_chunk__()
        message = "已卸载所有加载区块（%d 个），区块实体已释放" % unloaded

    elif reset_type == "all_scoreboard" :
        scoreboard = _game.MinecraftWorld.Scoreboard
        removed = 0
        for objective in list(scoreboard) :
            if scoreboard.remove_objective(objective) : removed += 1
        message = "已清空计分板（移除 %d 个计分项）" % removed

    elif reset_type == "all_ticking_area" :
        removed = 0
        for _, dimension in _game.DimensionManager :
            removed += dimension.TickingArea.AreaCount
            dimension.TickingArea.remove_all()
        message = "已清空所有常加载区域（%d 个）" % removed

    else :
        return CommandResult(False, s, "未知的重置类型：%s" % reset_type, [context])
    return CommandResult(True, s, message, [context])

def set_test_area(context:CommandContext, _game:MinecraftSimulator, s:str, dimension:str,
    start_pos:Tuple[int, int, int], end_pos:Tuple[int, int, int]) :
    """#testing set_area <DimensionID> <x1> <y1> <z1> <x2> <y2> <z2>"""
    _dim = _game.DimensionManager.get_dimension(dimension)
    if _dim is None : return CommandResult(False, s, "维度提供了无效的参数", [context])

    _game.DebugTerminal.DebugManager.set_testArea(_dim, start_pos, end_pos)
    message = "已设置测试区域：维度=%s\n区域=%s ~ %s" % (dimension, start_pos, end_pos)
    return CommandResult(True, s, message, [context])

def start_test(context:CommandContext, _game:MinecraftSimulator, s:str, time:int, web_view:bool) :
    """#testing set_test <TestTime> <OpenWeb>：开始测试（区域由 set_area 预先配置）。"""
    DebugManager = _game.DebugTerminal.DebugManager
    DebugManager.set_testTime(time)
    DebugManager.set_testCallback()
    DebugManager.set_testWebview(web_view)

    area = DebugManager.AreaSetting
    if area is None : area_message = "未设置测试区域，本次不会记录区域快照"
    else :
        _dim, start_pos, end_pos = area
        area_message = "测试区域：%s %s ~ %s" % (_dim.Identifier, start_pos, end_pos)

    message = "已开始测试：测试时间=%d\n网页反馈=%s\n%s" % (time, web_view, area_message)
    return CommandResult(True, s, message, [context])


def command_command(_game:MinecraftSimulator, parser_result:ParserResult) :
    token_list = parser_result.tokens
    time = token_list[2]["token"]
    if time <= 0 : return CompileError("时间只能为正数", 2, 2)
    command_object = _game.CommandManager.compile(token_list[3]["token"], _game.GameVersion)
    if not callable(command_object) : return command_object

    if token_list[1]["token"] == "tick_start_loop" : func = command_loop_start
    if token_list[1]["token"] == "tick_end_loop" : func = command_loop_end
    if token_list[1]["token"] == "tick_start_delay" : func = command_delay_start
    if token_list[1]["token"] == "tick_end_delay" : func = command_delay_end
    return functools.partial(func, s=token_list[3]["token"].strip(), time=time, command_obj=command_object)

def command_loop_start(context:CommandContext, _game:MinecraftSimulator, s:str, time:int, command_obj:MCCommandCall) :
    _context = CommandContext("Server", _game.DimensionManager.get_dimension("overworld"),
        [0, 0, 0], [0, 0])
    def callback() :
        TestSave = _game.DebugTerminal.DebugManager.__get_feedback__()
        result = command_obj(_context, _game)
        result.output = "[StartTick循环]" + result.output
        TestSave.Results.append(result)
    _game.TickScheduler.unregister_interval(callback, all=True)
    _game.TickScheduler.register_interval(time, callback)
    return CommandResult(True, s, f"已设置tick开始循环函数: 时间={time}", [context])

def command_loop_end(context:CommandContext, _game:MinecraftSimulator, s:str, time:int, command_obj:MCCommandCall) :
    _context = CommandContext("Server", _game.DimensionManager.get_dimension("overworld"),
        [0, 0, 0], [0, 0])
    def callback() :
        TestSave = _game.DebugTerminal.DebugManager.__get_feedback__()
        result = command_obj(_context, _game)
        result.output = "[EndTick循环]" + result.output
        TestSave.Results.append(result)
    _game.TickScheduler.unregister_interval(callback, all=True)
    _game.TickScheduler.register_interval(time, callback, end_of_tick=True)
    return CommandResult(True, s, f"已设置tick结束循环函数: 时间={time}", [context])

def command_delay_start(context:CommandContext, _game:MinecraftSimulator, s:str, time:int, command_obj:MCCommandCall) :
    _context = CommandContext("Server", _game.DimensionManager.get_dimension("overworld"),
        [0, 0, 0], [0, 0])
    def callback() :
        TestSave = _game.DebugTerminal.DebugManager.__get_feedback__()
        result = command_obj(_context, _game)
        result.output = "[StartTick延时]" + result.output
        TestSave.Results.append(result)
    _game.TickScheduler.unregister_delay(callback, all=True)
    _game.TickScheduler.register_delay(time, callback)
    return CommandResult(True, s, f"已设置tick开始延时函数: 时间={time}", [context])

def command_delay_end(context:CommandContext, _game:MinecraftSimulator, s:str, time:int, command_obj:MCCommandCall) :
    _context = CommandContext("Server", _game.DimensionManager.get_dimension("overworld"),
        [0, 0, 0], [0, 0])
    def callback() :
        TestSave = _game.DebugTerminal.DebugManager.__get_feedback__()
        result = command_obj(_context, _game)
        result.output = "[EndTick延时]" + result.output
        TestSave.Results.append(result)
    _game.TickScheduler.unregister_delay(callback, all=True)
    _game.TickScheduler.register_delay(time, callback, end_of_tick=True)
    return CommandResult(True, s, f"已设置tick开始结束函数: 时间={time}", [context])


