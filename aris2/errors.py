"""异常类型。

约定：
  - 面向用户的错误一律继承 :class:`ArisError`，``str(e)`` 必须是能直接给人看的中文。
  - **禁止静默失败**：不要 ``except: pass``，至少 ``LOG.warn``。
  - 节点代码抛出的异常由执行器统一翻译成「哪个节点、为什么」，不把裸堆栈糊给用户。
"""

from __future__ import annotations


class ArisError(Exception):
    """所有 Aris 自身错误的基类。"""


# --------------------------------------------------------------------------- 配置 / 模型

class ConfigError(ArisError):
    """配置文件读不出来或内容不合法。"""


class SchemaError(ArisError):
    """任务链文件不符合 schema（缺字段、类型错、版本太新）。"""


class ValidationError(ArisError):
    """任务链内容自相矛盾（重复 id、跳转指向不存在的节点等）。"""


# --------------------------------------------------------------------------- 查找

class NotFound(ArisError):
    """按 id / 名字找不到东西。"""


class ChainNotFound(NotFound):
    def __init__(self, key: str):
        super().__init__("找不到任务链：%s" % key)
        self.key = key


class TaskNotFound(NotFound):
    def __init__(self, chain_key: str, key: str):
        super().__init__("任务链 %s 里找不到任务：%s" % (chain_key, key))
        self.chain_key = chain_key
        self.key = key


class NodeNotFound(NotFound):
    def __init__(self, chain_key: str, task_key: str, key: str):
        super().__init__("任务 %s 里找不到节点：%s" % (task_key, key))
        self.chain_key = chain_key
        self.task_key = task_key
        self.key = key


# --------------------------------------------------------------------------- 节点控制流

class NodeFail(ArisError):
    """节点主动声明「普通失败」。

    语义：这一步没成，但可以按顺序尝试下一个节点（见 doc/14 失败与续跑）。
    节点代码里用 ``fail("原因")`` 抛出。
    """


class NodeAbort(ArisError):
    """节点主动声明「完全失败」。

    语义：这一步没成，而且后面的节点也不该再试 —— 直接跳到下一个任务。
    节点代码里用 ``abort("原因")`` 抛出。
    """


class StopRequested(ArisError):
    """运行被外部请求停止。节点代码里调 ``check_stop()`` 时抛出。"""


class JumpRejected(ArisError):
    """跳转被拒绝。

    目前只有一种情况：从控制台暴露的节点开始运行时，试图回退到该节点的上级节点。
    """

    def __init__(self, from_node: str, to_node: str, reason: str):
        super().__init__("拒绝跳转 %s → %s：%s" % (from_node, to_node, reason))
        self.from_node = from_node
        self.to_node = to_node
        self.reason = reason


# --------------------------------------------------------------------------- 本地接口

class IpcError(ArisError):
    """本地接口通信出错。"""


class HandshakeError(IpcError):
    """握手失败：魔数不对、协议版本不兼容、对方不是 Aris 后端。"""


class BackendUnreachable(IpcError):
    """连不上后端（没在跑，或者端口扫不到）。"""


class CommandError(ArisError):
    """后端拒绝了这条命令。``code`` 供客户端判断，``message`` 给人看。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
