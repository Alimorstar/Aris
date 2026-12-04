"""执行内核：节点执行、变量、日志、链自修改、调度。

依赖方向（单向）：``models`` / ``errors`` / ``config`` / ``store`` / ``logbus`` / ``graph``
→ ``core`` → ``entry``。core 永远不能 import entry。

模块划分：

| 模块 | 职责 |
| --- | --- |
| ``namespace.py`` | 编译：链脚本 → 任务函数 → 节点嵌套函数（纯 Python 作用域）+ 变量规范 |
| ``chain_api.py`` | 节点可用的链自修改 API（改链 / 复制临时链 / 排下次运行 / 删链） |
| ``builtins.py`` | 节点可用的其余内置能力（log / proc / save_image / 失败与停止）+ ``RunContext`` |
| ``executor.py`` | 链 → 任务 → 节点的执行循环 |
| ``scheduler.py`` | 定时与轮询刷新 |
| ``runtime.py`` | 后端能力出口（命令分发 + 事件推送 + 历史） |
"""

from .namespace import (
    DONE_PREFIX,
    REG_BY_ID,
    REG_BY_NAME,
    RESERVED_NAMES,
    TASK_FN_NAME,
    VarHelper,
    check_node_syntax,
    compile_chain_preamble,
    compile_task,
    node_function_name,
)

__all__ = [
    "DONE_PREFIX",
    "REG_BY_ID",
    "REG_BY_NAME",
    "RESERVED_NAMES",
    "TASK_FN_NAME",
    "VarHelper",
    "check_node_syntax",
    "compile_chain_preamble",
    "compile_task",
    "node_function_name",
]
