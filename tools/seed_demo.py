"""给演示 / 空环境用的示例任务链 + 示例运行日志。

通过真实 IPC 写进正在运行的后端：建 4 条链（每日备份 / 游戏日常 / 临时巡检 /
每周归档）→ 跑其中 3 条（成功 / 含 on_error 补救 / 失败）→ 打印链、日志、历史。

用法（先 `python main.py --no-tray` 起后端）::

    py -3.13 tools/seed_demo.py

重复跑会再建一批同名链（id 不同），不想重复就先在界面上删掉旧的。
"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aris2.ipc import proto
from aris2.ipc.client import IpcClient


def node(nid, name, code, nxt=None, on_error=None, expose=False, max_visits=1):
    item = {"id": nid, "name": name, "code": code, "expose": expose, "max_visits": max_visits}
    if nxt:
        item["next"] = nxt
    if on_error:
        item["on_error"] = on_error
    return item


BACKUP = {
    "name": "每日备份",
    "enabled": True,
    "schedule": {"mode": "daily", "times": ["03:00"]},
    "preamble": "import time\nBACKUP_ROOT = r'D:\\Backup'",
    "tasks": [
        {
            "name": "准备",
            "nodes": [
                node("bk-disk", "检查备份盘", (
                    "free = 128.4\n"
                    "log('检查备份盘 D: 剩余 %.1f GB（阈值 20 GB）' % free)\n"
                    "report('ok', '剩余 128.4 GB')\n"
                )),
                node("bk-space", "估算空间", (
                    "need = 4.2\n"
                    "log('本次预计占用 %.1f GB，空间充足' % need)\n"
                    "log('目标目录 ' + BACKUP_ROOT + r'\\2026-12-10 已就绪')\n"
                )),
            ],
        },
        {
            "name": "执行备份",
            "preamble": "import time",
            "nodes": [
                node("bk-pack", "打包压缩", (
                    "log('开始压缩：源 4.2 GB → 目标 1.4 GB')\n"
                    "sleep(1.5)\n"
                    "log('压缩完成，耗时 1.5s')\n"
                    "report('ok', '1.4 GB')\n"
                )),
                node("bk-check", "校验归档", (
                    "log('校验 SHA256… 3 个分卷全部通过')\n"
                    "report('ok', '3 个分卷')\n"
                )),
            ],
        },
        {
            "name": "收尾",
            "nodes": [
                node("bk-clean", "清理旧备份", (
                    "log('保留最近 7 天，删除 2 份过期归档')\n"
                )),
            ],
        },
    ],
}

GAME = {
    "name": "游戏日常",
    "enabled": True,
    "schedule": {"mode": "manual"},
    "tasks": [
        {
            "name": "启动",
            "nodes": [
                node("gm-proc", "检查进程", (
                    "log('游戏未运行，准备启动')\n"
                ), nxt="gm-net"),
                node("gm-net", "检查网络", (
                    "log('第 1 次探测游戏服务器…')\n"
                    "fail('网络探测超时（示例失败，会走补救节点）')\n"
                ), nxt="gm-launch", on_error="gm-retry"),
                node("gm-retry", "重试网络", (
                    "log('第 2 次连接成功，延迟 42 ms')\n"
                    "report('ok', '延迟 42 ms')\n"
                ), nxt="gm-launch"),
                node("gm-launch", "启动游戏", (
                    "log('启动游戏进程（示例，不真的拉起）')\n"
                    "sleep(0.8)\n"
                    "report('running', '窗口已出现')\n"
                )),
            ],
        },
        {
            "name": "日常",
            "nodes": [
                node("gm-sign", "每日签到", (
                    "log('每日签到完成')\n"
                ), nxt="gm-reward"),
                node("gm-reward", "领取奖励", (
                    "log('领取邮件 3 封、日常奖励 2 项')\n"
                ), nxt="gm-farm"),
                node("gm-farm", "刷副本", (
                    "for i in range(1, 4):\n"
                    "    log('第 %d 轮副本清扫…' % i)\n"
                    "    sleep(0.4)\n"
                    "report('ok', '3/3')\n"
                )),
            ],
        },
        {
            "name": "退出",
            "nodes": [
                node("gm-exit", "关闭游戏", (
                    "log('发送退出指令，等待进程结束')\n"
                    "sleep(0.5)\n"
                    "log('已退出')\n"
                )),
            ],
        },
    ],
}

PATROL = {
    "name": "临时巡检",
    "kind": "temp",
    "enabled": True,
    "schedule": {"mode": "manual"},
    "tasks": [
        {
            "name": "巡检",
            "nodes": [
                node("pt-scan", "探测服务", (
                    "log('探测 47800-47820 端口… 全部正常')\n"
                )),
                node("pt-post", "上报结果", (
                    "log('POST 到监控中心 /api/report')\n"
                    "fail('上报接口返回 502（示例失败）')\n"
                )),
            ],
        },
    ],
}

ARCHIVE = {
    "name": "每周归档",
    "enabled": False,
    "schedule": {"mode": "daily", "times": ["04:30"]},
    "tasks": [
        {
            "name": "归档",
            "nodes": [
                node("ar-scan", "扫描归档", "log('扫描上周归档：12 个文件，共 860 MB')\n"),
                node("ar-move", "迁移到冷备", "log('迁移到冷备目录 … 完成')\n"),
            ],
        },
    ],
}


def main() -> int:
    port = None
    try:
        port = proto.read_port_files()[0]
    except Exception:
        pass
    client = IpcClient.connect(timeout=20.0, port=port)
    print("后端端口:", port or "自动发现")
    print("ping:", client.call("ping"))

    ids = {}
    for chain in (BACKUP, GAME, PATROL, ARCHIVE):
        got = client.call("create_chain", chain=json.loads(json.dumps(chain)))
        ids[chain["name"]] = got["chain"]["id"]
        print("建链 %-6s id=%s 校验=%s" % (
            chain["name"], got["chain"]["id"][:8], got["validation"]["ok"]))

    # 跑三条：成功、含补救、失败
    for name in ("每日备份", "游戏日常", "临时巡检"):
        print("运行", name, client.call("run_chain", key=ids[name])["started"])
        deadline = time.time() + 60
        while time.time() < deadline:
            rows = [c for c in client.call("list_chains") if c["id"] == ids[name]]
            if rows and not rows[0]["running"]:
                break
            time.sleep(0.3)
        else:
            print("  !! 超时未结束")
        time.sleep(0.2)

    print("\n=== 链列表 ===")
    for c in client.call("list_chains"):
        print("  %-8s %-6s enabled=%-5s next_run=%-19s 任务=%d 节点=%d" % (
            c["name"], c["kind"], c["enabled"], str(c["next_run"]), c["task_count"], c["node_count"]))

    log = client.call("tail_log", n=200)
    print("\n=== 日志 %d 条（最后 6 条）===" % len(log))
    for row in log[-6:]:
        print("  [%s] %s" % (row["level"], row["msg"]))

    hist = client.call("get_history", limit=20)
    print("\n=== 历史 %d 条 ===" % len(hist))
    for row in hist:
        print("  %-8s %-8s %s" % (row.get("chain_name"), row.get("state"), row.get("started")))

    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
