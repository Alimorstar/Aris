"""版本与协议常量。所有「魔法值」集中在这里，别散落到别处。"""

from __future__ import annotations

APP_NAME = "Aris"
APP_SHORT = "Aris"
APP_VERSION = "2.0.0"

#: 应用标识（注册表自启动项、快捷方式、事件日志用）。
#: 和 1.0 的 `Aris.TaskChain` 区分开，避免两个版本互相覆盖自启动项。
APP_ID = "Aris.TaskChain2"

#: 任务链文件的 schema 版本。字段只增不删；不兼容的改动要升版本号。
SCHEMA_VERSION = 1

#: 本地接口协议版本。握手时双方取较小值；主版本不同直接拒绝。
PROTO_VERSION = 1

#: 握手魔数。连错进程时靠它立刻断开。
PROTO_MAGIC = "ARIS-IPC"

#: 后端监听地址。**只能绑 loopback**，绑 0.0.0.0 会把「在本机执行程序」的能力
#: 开放给同网段所有设备（见 doc/16 安全约束）。
IPC_HOST = "127.0.0.1"

#: 固定端口段。后端从低到高试绑，绑成功即停；客户端读不到端口文件时扫这一段。
IPC_PORT_FIRST = 47800
IPC_PORT_LAST = 47820

#: 客户端连接 + 握手的总超时（秒）。后端刚启动、端口文件还没写出来时会用到。
IPC_CONNECT_TIMEOUT = 3.0

#: 单条命令的默认超时（秒）。run_chain 这类「受理即返回」的命令用不上。
IPC_CALL_TIMEOUT = 15.0

#: 单帧上限（字节）。防止坏客户端用一个巨大长度把后端内存撑爆。
IPC_MAX_FRAME = 8 * 1024 * 1024

#: 单实例互斥量基名。实际名字会拼上安装目录哈希，避免两个安装目录互相抢锁。
MUTEX_BASE = "Aris2.SingleInstance"

#: 轮询任务链目录变化的间隔（秒）。文档已定为 3 秒。
POLL_SECONDS = 3.0
