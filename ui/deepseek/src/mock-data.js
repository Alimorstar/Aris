/* ============================================================================
   演示数据：形状完全对齐 doc/19 与 models.py（schema 1）。
   只在「没连上后端」时使用；连上后端后这些数据一条都不会进界面。
   ========================================================================= */

const T = (h, m) => {
  const d = new Date();
  d.setHours(h, m, 0, 0);
  return d.toISOString().slice(0, 19);
};

export const seedChains = [
  {
    schema: 1,
    id: 'daily-game',
    name: '每日游戏日常',
    kind: 'normal',
    enabled: true,
    schedule: { mode: 'daily', times: ['09:00', '20:30'], every_hours: 0, at: null },
    next_run: T(20, 30),
    created_at: '2026-11-28T10:12:00',
    updated_at: '2026-12-09T21:04:00',
    rev: 7,
    preamble:
      'import time, json\n' +
      'GAME = r"D:/Games/StellaSora/Game.exe"\n' +
      'SHOT_DIR = "日常截图"\n' +
      'ready = False',
    tasks: [
      {
        id: 't-start',
        name: '启动游戏',
        preamble: 'import time\npid = None',
        retry: 1,
        enabled: true,
        nodes: [
          {
            id: 'n-check',
            name: '检查进程',
            code: 'pid = proc.launch(GAME, cwd=r"D:/Games/StellaSora")\nlog.info("启动游戏 pid=%s" % pid)',
            next: 'n-lobby',
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-lobby',
            name: '等待进入大厅',
            code:
              'if not proc.wait_gone(pid, timeout=90):\n' +
              '    log.info("进程还活着，说明进大厅了")\n' +
              '    report("大厅")\n' +
              'else:\n' +
              '    fail("窗口没起来，重试一次")',
            next: null,
            on_error: 'n-lobby',
            expose: false,
            on_fail: 'next',
            max_visits: 3,
            enabled: true,
          },
        ],
      },
      {
        id: 't-daily',
        name: '日常清理',
        preamble: '',
        retry: 0,
        enabled: true,
        nodes: [
          {
            id: 'n-mail',
            name: '领取邮件',
            code:
              'if is_done("mail"):\n' +
              '    log.info("邮件已经领过，跳过")\n' +
              'else:\n' +
              '    click("邮件")          # 业务库\n' +
              '    sleep(2)\n' +
              '    done("mail")\n' +
              '    log.info("邮件领取完成")',
            next: 'n-stamina',
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-stamina',
            name: '检查体力',
            code:
              'left = int(read_ocr("体力"))\n' +
              'log.info("剩余体力 %d" % left)\n' +
              'var.set("stamina", left, task="t-daily")\n' +
              'report("体力 %d" % left)',
            next: null,
            on_error: null,
            expose: true,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-farm',
            name: '刷副本（循环）',
            code:
              'rounds = var.get("rounds", 0, task="t-daily")\n' +
              'if rounds >= 3 or check_stop():\n' +
              '    log.info("打够了 %d 轮" % rounds)\n' +
              '    var.clear("rounds", task="t-daily")\n' +
              '    return            # 正常结束，循环到此为止\n' +
              'else:\n' +
              '    rounds += 1\n' +
              '    var.set("rounds", rounds, task="t-daily")\n' +
              '    log.info("第 %d 轮开始" % rounds)\n' +
              '    fight("经验本")\n' +
              '    fail("再来一轮")   # 失败 = 按 next 跳回自己',
            next: 'n-farm',
            on_error: null,
            expose: true,
            on_fail: 'next',
            max_visits: 12,
            enabled: true,
          },
        ],
      },
      {
        id: 't-shots',
        name: '收尾',
        preamble: '',
        retry: 0,
        enabled: true,
        nodes: [
          {
            id: 'n-shot',
            name: '截图存档',
            code:
              'shot = grab_window("StellaSora")\n' +
              'path = save_image(shot, name=SHOT_DIR + "/日常完成")\n' +
              'log.info("存档到 %s" % path)',
            next: 'n-quit',
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-quit',
            name: '退出游戏',
            code: 'proc.kill(pid, tree=True)\nlog.info("游戏已退出")',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
        ],
      },
    ],
  },

  {
    schema: 1,
    id: 'daily-signin',
    name: '每日签到',
    kind: 'normal',
    enabled: true,
    schedule: { mode: 'once', times: [], every_hours: 0, at: T(8, 0) },
    next_run: T(8, 0),
    created_at: '2026-12-02T09:30:00',
    updated_at: '2026-12-10T08:12:00',
    rev: 3,
    preamble: 'SITE = "https://example.invalid/signin"',
    tasks: [
      {
        id: 't-open',
        name: '打开页面',
        preamble: '',
        retry: 0,
        enabled: true,
        nodes: [
          {
            id: 'n-open',
            name: '打开签到页',
            code: 'open_url(SITE)\nsleep(3)\nlog.info("页面已打开")',
            next: 'n-click',
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-click',
            name: '点击签到',
            code: '',
            next: null,
            on_error: null,
            expose: true,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
        ],
      },
      {
        id: 't-verify',
        name: '校验结果',
        preamble: '',
        retry: 0,
        enabled: true,
        nodes: [
          {
            id: 'n-verify',
            name: '确认签到成功',
            code: 'if "签到成功" in read_ocr("页面"):\n    log.info("签到成功")\nelse:\n    abort("没识别到成功提示")',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'task',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-old',
            name: '旧版截图（已停用）',
            code: 'save_image(grab_screen(), name="签到旧版")',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: false,
          },
        ],
      },
    ],
  },

  {
    schema: 1,
    id: 'backup-config',
    name: '配置定时备份',
    kind: 'normal',
    enabled: true,
    schedule: { mode: 'interval', times: [], every_hours: 6, at: null },
    next_run: T(23, 10),
    created_at: '2026-11-30T14:02:00',
    updated_at: '2026-12-08T23:10:00',
    rev: 12,
    preamble: 'import shutil, os, time\nSRC = "D:/Games/StellaSora/config"\nDst = "E:/Backup/StellaSora"',
    tasks: [
      {
        id: 't-backup',
        name: '备份',
        preamble: 'stamp = time.strftime("%Y%m%d_%H%M")',
        retry: 2,
        enabled: true,
        nodes: [
          {
            id: 'n-check-src',
            name: '检查源目录',
            code: 'if not os.path.isdir(SRC):\n    abort("源目录不存在：%s" % SRC)',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'task',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-copy',
            name: '复制到备份盘',
            code:
              'dst = os.path.join(Dst, stamp)\n' +
              'shutil.copytree(SRC, dst)\n' +
              'log.info("已备份 %d 个文件到 %s" % (len(os.listdir(dst)), dst))',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'task',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-prune',
            name: '清理 7 天前的备份',
            code:
              'cut = time.time() - 7 * 86400\n' +
              'n = 0\n' +
              'for name in os.listdir(Dst):\n' +
              '    p = os.path.join(Dst, name)\n' +
              '    if os.path.getmtime(p) < cut:\n' +
              '        shutil.rmtree(p)\n' +
              '        n += 1\n' +
              'log.info("清理了 %d 份旧备份" % n)',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
        ],
      },
    ],
  },

  {
    schema: 1,
    id: 'temp-recheckin',
    name: '补签（临时）',
    kind: 'temp',
    enabled: true,
    schedule: { mode: 'manual', times: [], every_hours: 0, at: null },
    next_run: null,
    created_at: '2026-12-10T08:16:00',
    updated_at: '2026-12-10T08:21:00',
    rev: 2,
    preamble: 'SITE = "https://example.invalid/signin"',
    tasks: [
      {
        id: 't-retry',
        name: '补签一次',
        preamble: '',
        retry: 1,
        enabled: true,
        nodes: [
          {
            id: 'n-reopen',
            name: '重新打开页面',
            code: 'open_url(SITE + "?retry=1")\nsleep(2)',
            next: 'n-recheck',
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
          {
            id: 'n-recheck',
            name: '再点一次',
            code: 'click("签到")\nlog.info("已补签，运行结束自动清理临时链")',
            next: null,
            on_error: null,
            expose: false,
            on_fail: 'next',
            max_visits: 100,
            enabled: true,
          },
        ],
      },
    ],
  },
];

/** 演示运行时每个节点「会不会失败」以及耗时，键是 node id。 */
export const nodePlans = {
  'n-lobby': { ms: 1600, outcome: 'ok', note: '大厅已就绪' },
  'n-check': { ms: 900, outcome: 'ok', note: '进程号 24188' },
  'n-mail': { ms: 1200, outcome: 'ok', note: '领取 3 封邮件' },
  'n-stamina': { ms: 700, outcome: 'ok', note: '体力 142 / 160' },
  'n-farm': { ms: 1500, outcome: 'ok', note: '第 1 轮通关' },
  'n-shot': { ms: 600, outcome: 'ok', note: '日常完成.png' },
  'n-quit': { ms: 400, outcome: 'ok', note: '已退出' },
  'n-open': { ms: 800, outcome: 'ok', note: 'HTTP 200' },
  'n-click': { ms: 500, outcome: 'fail', note: '找不到「签到」按钮' },
  'n-verify': { ms: 600, outcome: 'ok', note: '识别到「签到成功」' },
  'n-check-src': { ms: 300, outcome: 'ok', note: '目录存在' },
  'n-copy': { ms: 2200, outcome: 'ok', note: '62 个文件' },
  'n-prune': { ms: 500, outcome: 'ok', note: '清理 2 份' },
  'n-reopen': { ms: 700, outcome: 'ok', note: '' },
  'n-recheck': { ms: 500, outcome: 'ok', note: '补签成功' },
};

export const seedLogs = [
  { ts: 0, level: 'info', msg: '调度器启动，轮询间隔 3.0 秒', chain_id: '', task_id: '', node_id: '', run_id: '' },
  { ts: 0, level: 'info', msg: '已载入 4 条任务链', chain_id: '', task_id: '', node_id: '', run_id: '' },
  { ts: 0, level: 'warn', msg: '「每日签到」的节点「点击签到」是空节点，运行时会直接算成功', chain_id: 'daily-signin', task_id: 't-open', node_id: 'n-click', run_id: '' },
  { ts: 0, level: 'info', msg: '链「每日游戏日常」下次运行 20:30', chain_id: 'daily-game', task_id: '', node_id: '', run_id: '' },
  { ts: 0, level: 'debug', msg: '目录指纹 e3b0c442… 未变化，跳过重载', chain_id: '', task_id: '', node_id: '', run_id: '' },
];

export const seedHistory = [
  {
    run_id: 'r-1041',
    chain_id: 'daily-game',
    chain_name: '每日游戏日常',
    trigger: 'schedule',
    status: 'ok',
    error: '',
    started: 0,
    finished: 0,
    requested_next_run: null,
    next_run_touched: false,
    self_delete: false,
    tasks: [],
  },
  {
    run_id: 'r-1040',
    chain_id: 'daily-signin',
    chain_name: '每日签到',
    trigger: 'schedule',
    status: 'fail',
    error: '节点「点击签到」失败：找不到「签到」按钮',
    started: 0,
    finished: 0,
    requested_next_run: null,
    next_run_touched: false,
    self_delete: false,
    tasks: [],
  },
  {
    run_id: 'r-1039',
    chain_id: 'backup-config',
    chain_name: '配置定时备份',
    trigger: 'schedule',
    status: 'ok',
    error: '',
    started: 0,
    finished: 0,
    requested_next_run: null,
    next_run_touched: false,
    self_delete: false,
    tasks: [],
  },
  {
    run_id: 'r-1038',
    chain_id: 'daily-game',
    chain_name: '每日游戏日常',
    trigger: 'cli',
    status: 'stopped',
    error: '用户请求停止',
    started: 0,
    finished: 0,
    requested_next_run: null,
    next_run_touched: false,
    self_delete: false,
    tasks: [],
  },
];
