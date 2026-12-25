"""测试引导层：把项目根目录放进 sys.path，并为缺失的原生扩展打桩。

原生扩展（brotli / leveldb / MCBEWorld_C_API）是按平台从 ABI_File 复制 .pyd 的，
在非 Windows / 非 Pydroid 环境（例如 CI、termux、本机 proot）里加载不到。
测试只用到它们的纯 Python 边界，因此这里装上最小可用的替身。
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _install(name, module):
    sys.modules[name] = module
    parent, _, child = name.rpartition('.')
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, module)


HAS_BROTLI = False


def _make_brotli():
    global HAS_BROTLI
    mod = types.ModuleType('Command_Simulator_C_API._brotli')
    try:  # 装了真 brotli 就用真的
        import brotli as real
        HAS_BROTLI = True
        mod.compress = real.compress
        mod.decompress = real.decompress
        mod.Compressor = real.Compressor
        mod.Decompressor = real.Decompressor
        mod.error = real.error
        mod.__version__ = getattr(real, '__version__', '0')
    except Exception:
        def _missing(*a, **k):
            raise NotImplementedError('brotli 原生扩展不可用：本测试环境未提供，请 pip install brotli')
        mod.compress = mod.decompress = _missing
        mod.Compressor = mod.Decompressor = _missing
        class _Err(Exception):
            pass
        mod.error = _Err
        mod.__version__ = '0.0.0-stub'
    mod.MODE_GENERIC, mod.MODE_TEXT, mod.MODE_FONT = 0, 1, 2
    return mod


def _make_leveldb():
    mod = types.ModuleType('Command_Simulator_C_API._leveldb')

    class LevelDB:  # 只在读写存档时才需要，测试里显式跳过
        def __init__(self, *a, **k):
            raise NotImplementedError('leveldb 原生扩展不可用：存档读写测试需要 Pydroid/Windows 环境')

    class LevelDBException(Exception):
        pass

    class LevelDBIteratorException(Exception):
        pass

    mod.LevelDB = LevelDB
    mod.LevelDBException = LevelDBException
    mod.LevelDBIteratorException = LevelDBIteratorException
    mod.LevelDBEncrypted = LevelDB
    mod.Iterator = object
    return mod


def _make_c_api():
    return types.ModuleType('Command_Simulator_C_API.MCBEWorld_C_API')


def _make_structure_c_api():
    return types.ModuleType('Command_Simulator_C_API.MCBEStructure_C_API')


def _make_package():
    """假的顶层包：必须带 __path__，否则子模块导入会报 "is not a package"。"""
    mod = types.ModuleType('Command_Simulator_C_API')
    mod.__path__ = []
    return mod


def install_stubs():
    for name, factory in (
        ('Command_Simulator_C_API', _make_package),
        ('Command_Simulator_C_API._brotli', _make_brotli),
        ('Command_Simulator_C_API._leveldb', _make_leveldb),
        ('Command_Simulator_C_API.MCBEWorld_C_API', _make_c_api),
        ('Command_Simulator_C_API.MCBEStructure_C_API', _make_structure_c_api),
    ):
        if name not in sys.modules:
            _install(name, factory())
    _probe_packaged_brotli()


def _probe_packaged_brotli():
    """项目自带的 C_brotli 在 Windows/Android 上会从 ABI_File 复制原生扩展。

    顶层 ``import brotli`` 找不到并不代表 BDX 不可用；这里实际压/解一次，
    成功才把 HAS_BROTLI 置真，供需要 brotli 的测试决定是否跳过。
    """
    global HAS_BROTLI
    if HAS_BROTLI:
        return
    try:
        from package.Py_module import C_brotli as packaged
        payload = b"command-simulator-brotli-probe"
        if packaged.decompress(packaged.compress(payload)) != payload:
            return
    except Exception:
        return
    HAS_BROTLI = True
