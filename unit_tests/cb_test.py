"""
命令方块功能测试客户端
====================================================================
通过 app_test.py 的 HTTP 终端验证 CommandBlockRunner：
    * 循环方块每刻执行；
    * 脉冲方块需要红石 + 上升沿触发；
    * 有条件 / 无条件的链式约束；
    * 断链（中间不是链式方块 / 链式方块单独存在）不执行；
    * TickDelay 延时；
    * maxcommandchainlength / commandblocksenabled 两条游戏规则。

用法：
    python app_test.py --port 8899 --world save_world/__headless_test__ --idle-timeout 600
    python cb_test.py http://127.0.0.1:8899
====================================================================
"""

import json
import sys
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8899"
RESULTS = []


# ───────────────────────── HTTP 工具 ─────────────────────────
def post(path:str, payload:dict) :
    request = urllib.request.Request(BASE + path,
        data = json.dumps(payload).encode("utf-8"), method="POST",
        headers = {"Content-Type" : "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response :
        body = json.loads(response.read().decode("utf-8"))
    if not body.get("ok") : raise RuntimeError("%s 失败：%s" % (path, body))
    return body["data"]


def cmd(command:str) : return post("/command", {"command" : command})
def get_state() :
    with urllib.request.urlopen(BASE + "/state", timeout=120) as response :
        return json.loads(response.read().decode("utf-8"))["data"]
def now() : return get_state()["current_tick"]
def cb(**kwargs) : return post("/command_block", kwargs)
def read(pos) : return post("/command_block", {"pos" : list(pos), "read" : True})


# ───────────────────────── 测试窗口 ─────────────────────────
# 命令方块只在「测试窗口」内执行（由 #testing 打开、每刻自动递减）。
# 这里让 tick() 自己保证窗口始终有富余，场景代码不用关心窗口。
WINDOW_LEFT = 0
WINDOW_AREA = (1600, -64, 1600, 1610, -20, 1600)


def open_window(size:int) :
    global WINDOW_LEFT
    post("/debug", {"command" : "#testing set_area overworld %d %d %d %d %d %d" % WINDOW_AREA})
    post("/debug", {"command" : "#testing set_test %d false" % size})
    WINDOW_LEFT = size


def tick(count:int = 1) :
    global WINDOW_LEFT
    if WINDOW_LEFT < count + 2 : open_window(count + 30)
    data = post("/tick", {"count" : count})
    WINDOW_LEFT -= count
    return data


def block_name(pos) :
    data = post("/blocks", {"start" : list(pos), "end" : list(pos)})
    return data["blocks"][0]["name"] if data["count"] else "minecraft:air"


def check(name:str, condition:bool, detail:str = "") :
    RESULTS.append((name, bool(condition), detail))
    print("%-52s %s %s" % (name, "PASS" if condition else "FAIL", detail), flush=True)


# ───────────────────────── 测试 ─────────────────────────
def main() :
    print("server : %s" % BASE)
    print("world  : %s" % get_state()["world"])
    post("/pause", {"pausing" : True})
    post("/chunk/load", {"chunk" : [100, 100]})
    # 清空测试区域：上一次运行残留的命令方块会占用 maxcommandchainlength 的每刻配额
    print("cleanup:", cmd("fill 1600 -64 1600 1610 -20 1600 air")["output"].replace("\n", " "))

    # ---- 8. maxcommandchainlength（放在最前：它是每刻全局配额，先保证场上只有这条链）----
    cmd("gamerule maxcommandchainlength 2")
    cb(pos = (1606, -36, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1606 -30 1600 glass", reset = True)
    for y, target_y in ((-35, -29), (-34, -28), (-33, -27)) :
        cb(pos = (1606, y, 1600), type = "chain_command_block", facing = 1,
            conditional = False, auto = True, delay = 0,
            command = "setblock 1606 %d 1600 glass" % target_y, reset = True)
    tick(1)
    executed = [read((1606, y, 1600))["last_execution"] > 0 for y in (-36, -35, -34, -33)]
    check("maxcommandchainlength=2: 只执行 2 个",
        executed == [True, True, False, False], "executed=%s" % (executed,))
    cmd("gamerule maxcommandchainlength 65536")
    cmd("fill 1606 -40 1600 1606 -20 1600 air")

    # ---- 0. /setblock 放置的命令方块：写入时即登记方块实体，能被扫描到 ----
    before = post("/chunk/load", {"chunk" : [100, 100]})["block_entities"]
    placed = cmd("setblock 1600 -60 1600 repeating_command_block")
    after = post("/chunk/load", {"chunk" : [100, 100]})["block_entities"]
    check("setblock 放置: 立即登记方块实体",
        placed["success"] and after >= before, "before=%s after=%s" % (before, after))
    cb(pos = (1600, -60, 1600), update = True,
        command = "setblock 1600 -55 1600 stone", auto = True, delay = 0, reset = True)
    tick(1)
    check("setblock 放置: 能被执行",
        read((1600, -60, 1600))["last_execution"] == now() and
        block_name((1600, -55, 1600)) == "minecraft:stone")
    cmd("fill 1600 -60 1600 1600 -55 1600 air")

    # ---- 1. 循环 + 常开：每刻执行 ----
    cb(pos = (1600, -60, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 -55 1600 stone", reset = True)
    tick(1)
    state = read((1600, -60, 1600))
    check("循环/常开: 每刻执行", state["last_execution"] == now() and state["success"] == 1,
        "last_execution=%s tick=%s" % (state["last_execution"], now()))
    check("循环/常开: 命令生效", block_name((1600, -55, 1600)) == "minecraft:stone")

    # ---- 2. 脉冲 + 红石：只在上升沿执行 ----
    cb(pos = (1601, -60, 1600), type = "command_block", facing = 1,
        conditional = False, auto = False, delay = 0,
        command = "setblock 1601 -55 1600 stone", reset = True)
    tick(3)
    check("脉冲/需红石: 无红石不执行",
        read((1601, -60, 1600))["last_execution"] == 0 and
        block_name((1601, -55, 1600)) == "minecraft:air")

    cmd("setblock 1601 -59 1600 redstone_block")
    tick(1)
    state = read((1601, -60, 1600))
    check("脉冲/需红石: 放置红石后执行",
        state["last_execution"] == now() and state["success"] == 1)
    previous = state["last_execution"]
    tick(1)
    check("脉冲/需红石: 红石保持时不重复执行",
        read((1601, -60, 1600))["last_execution"] == previous)

    cmd("setblock 1601 -59 1600 air")
    tick(1)
    check("脉冲/需红石: 移除红石后保持静默",
        read((1601, -60, 1600))["last_execution"] == previous)
    cmd("setblock 1601 -59 1600 redstone_block")
    tick(1)
    check("脉冲/需红石: 再次上升沿重新执行",
        read((1601, -60, 1600))["last_execution"] == now())

    # ---- 3. 有条件链式：前一个失败则不执行 ----
    cb(pos = (1600, -58, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 500 1600 stone", reset = True)
    cb(pos = (1600, -57, 1600), type = "chain_command_block", facing = 1,
        conditional = True, auto = True, delay = 0,
        command = "setblock 1600 -50 1600 stone", reset = True)
    tick(3)
    head = read((1600, -58, 1600))
    chain = read((1600, -57, 1600))
    check("有条件链式: 头部失败时链不执行",
        head["last_execution"] > 0 and head["success"] == 0 and chain["last_execution"] == 0,
        "head success=%s chain last_execution=%s" % (head["success"], chain["last_execution"]))
    check("有条件链式: 链命令未生效", block_name((1600, -50, 1600)) == "minecraft:air")

    cb(pos = (1600, -58, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 -54 1600 stone", reset = True)
    tick(1)
    head = read((1600, -58, 1600))
    chain = read((1600, -57, 1600))
    check("有条件链式: 头部成功时链执行",
        head["success"] == 1 and chain["last_execution"] == now())
    check("有条件链式: 链命令生效", block_name((1600, -50, 1600)) == "minecraft:stone")

    # ---- 4. 无条件链式：头部失败也执行 ----
    cb(pos = (1602, -58, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1602 500 1600 stone", reset = True)
    cb(pos = (1602, -57, 1600), type = "chain_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1602 -50 1600 dirt", reset = True)
    tick(3)
    head = read((1602, -58, 1600))
    chain = read((1602, -57, 1600))
    check("无条件链式: 头部失败时链仍执行",
        head["success"] == 0 and chain["last_execution"] > 0)
    check("无条件链式: 链命令生效", block_name((1602, -50, 1600)) == "minecraft:dirt")

    # ---- 5. 断链：中间一格不是链式方块 ----
    cb(pos = (1600, -46, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 -40 1600 glass", reset = True)
    cmd("setblock 1600 -45 1600 stone")
    cb(pos = (1600, -44, 1600), type = "chain_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 -43 1600 sand", reset = True)
    tick(3)
    check("断链: 头部照常执行", read((1600, -46, 1600))["last_execution"] > 0)
    check("断链: 断点后的链式方块不执行",
        read((1600, -44, 1600))["last_execution"] == 0 and
        block_name((1600, -43, 1600)) == "minecraft:air")

    # ---- 5b. 有条件循环方块：条件由「背后那个方块本刻是否成功」决定 ----
    cb(pos = (1607, -60, 1600), type = "repeating_command_block", facing = 1,
        conditional = True, auto = True, delay = 0,
        command = "setblock 1607 -55 1600 stone", reset = True)
    tick(2)
    check("有条件循环方块: 条件不满足不执行",
        read((1607, -60, 1600))["last_execution"] == 0 and
        block_name((1607, -55, 1600)) == "minecraft:air")
    # 按「前驱先入表」的顺序重建，保证同一刻内前驱先执行
    cmd("setblock 1607 -60 1600 air")
    cb(pos = (1607, -61, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1607 -58 1600 glass", reset = True)
    cb(pos = (1607, -60, 1600), type = "repeating_command_block", facing = 1,
        conditional = True, auto = True, delay = 0,
        command = "setblock 1607 -55 1600 stone", reset = True)
    tick(1)
    check("有条件循环方块: 前驱本刻成功后执行",
        read((1607, -60, 1600))["last_execution"] == now())

    # ---- 5c. 脉冲：设置完毕立即激活一次，之后只有方块实体被重建才再次激活 ----
    cb(pos = (1608, -60, 1600), type = "command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1608 -55 1600 stone", reset = True)
    tick(1)
    placed_tick = read((1608, -60, 1600))["last_execution"]
    check("脉冲/常开: 放置后立即激活一次", placed_tick == now())
    tick(2)
    check("脉冲/常开: 之后不再自动重复",
        read((1608, -60, 1600))["last_execution"] == placed_tick)
    cmd("clone 1608 -60 1600 1608 -60 1600 1608 -60 1600 replace force")
    tick(1)
    check("脉冲/常开: /clone 重建方块实体后再次激活",
        read((1608, -60, 1600))["last_execution"] == now())
    cmd("clone 1608 -60 1600 1608 -60 1600 1609 -60 1600")
    tick(1)
    check("脉冲/常开: /clone 到新位置后立即激活",
        read((1609, -60, 1600))["last_execution"] == now())

    # ---- 5d. 有条件只读反向方块的 SuccessCount（不看是不是当刻）----
    cb(pos = (1600, -30, 1600), type = "command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1600 -25 1600 stone", reset = True)
    cb(pos = (1600, -29, 1600), type = "repeating_command_block", facing = 1,
        conditional = True, auto = False, delay = 0,
        command = "setblock 1600 -24 1600 stone", reset = True)
    tick(2)
    check("条件判定: 前驱很久前成功过也算通过",
        read((1600, -30, 1600))["success"] == 1 and
        read((1600, -29, 1600))["last_execution"] == 0)
    cmd("setblock 1600 -28 1600 redstone_block")
    tick(1)
    check("条件判定: 之后被红石激活时直接放行",
        read((1600, -29, 1600))["last_execution"] == now())

    # ---- 5e. 条件失败 → SuccessCount 归零 → 连锁传递（无残留成功）----
    cb(pos = (1602, -62, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0, command = "testfor @s", reset = True)
    cb(pos = (1602, -61, 1600), type = "chain_command_block", facing = 1,
        conditional = True, auto = True, delay = 0, command = "say aaa", reset = True)
    cb(pos = (1602, -60, 1600), type = "chain_command_block", facing = 1,
        conditional = True, auto = True, delay = 0, command = "say bbb", reset = True)
    tick(2)
    first = [read((1602, y, 1600)) for y in (-62, -61, -60)]
    check("条件级联失败: 从头就失败时整串不执行",
        first[0]["success"] == 0 and first[1]["last_execution"] == 0 and
        first[2]["last_execution"] == 0)
    # 先让整串成功一次，制造「下游残留 success=1」
    cb(pos = (1602, -62, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1602 -50 1600 stone", reset = True)
    tick(1)
    success_run = [read((1602, y, 1600))["success"] for y in (-62, -61, -60)]
    check("条件级联失败: 先让三个方块都成功一次", success_run == [1, 1, 1],
        "success=%s" % (success_run,))
    # 再把第一个改回失败命令：下游应当被清零，而不是继续沿用残留
    cb(pos = (1602, -62, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0, command = "testfor @s", reset = True)
    tick(2)
    after = [read((1602, y, 1600))["success"] for y in (-62, -61, -60)]
    check("条件级联失败: 上游失败后下游成功次数被清零", after == [0, 0, 0],
        "success=%s" % (after,))

    # ---- 6. 孤立链式方块：不会自己跑 ----
    cb(pos = (1603, -60, 1600), type = "chain_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1603 -55 1600 stone", reset = True)
    tick(3)
    check("孤立链式方块: 常开也不自己执行",
        read((1603, -60, 1600))["last_execution"] == 0 and
        block_name((1603, -55, 1600)) == "minecraft:air")

    # ---- 7. TickDelay ----
    cb(pos = (1604, -60, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 2,
        command = "setblock 1604 -55 1600 stone", reset = True)
    tick(1)
    check("延时=2: 第 1 刻不执行", read((1604, -60, 1600))["last_execution"] == 0)
    tick(1)
    check("延时=2: 第 2 刻不执行", read((1604, -60, 1600))["last_execution"] == 0)
    tick(1)
    check("延时=2: 第 3 刻执行", read((1604, -60, 1600))["last_execution"] == now())

    # ---- 9. commandblocksenabled ----
    cmd("gamerule commandblocksenabled false")
    cb(pos = (1605, -60, 1600), type = "repeating_command_block", facing = 1,
        conditional = False, auto = True, delay = 0,
        command = "setblock 1605 -55 1600 stone", reset = True)
    tick(3)
    check("commandblocksenabled=false: 不执行",
        read((1605, -60, 1600))["last_execution"] == 0)
    cmd("gamerule commandblocksenabled true")
    tick(1)
    check("commandblocksenabled=true: 恢复执行",
        read((1605, -60, 1600))["last_execution"] == now())

    # ---- 汇总 ----
    failed = [name for name, ok, _ in RESULTS if not ok]
    print()
    print("total=%d passed=%d failed=%d" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    for name in failed : print("  FAILED: %s" % name)
    return 1 if failed else 0


if __name__ == "__main__" :
    sys.exit(main())
