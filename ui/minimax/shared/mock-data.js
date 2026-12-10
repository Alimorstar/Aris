/* Aris UI · 模拟后端的示例链
 *
 * 四条链覆盖了界面要展示的全部形态：多任务 / 临时链 / 禁用链 / 未知键 / 暴露节点 /
 * 补救跳转（指向禁用节点）/ 自环 / 空节点 / 重名节点 / preamble。
 * 节点代码是**给人看的示例**，模拟后端不会真的执行它。
 */
(function (g) {
  'use strict';

  var iso = g.ArisMockUtil.iso;

  /* ------------------------------------------------------------------ 种子数据 */

  function seedChains() {
    var now = Date.now() / 1000;
    return [
      {
        schema: 1,
        id: 'daily-reward',
        name: '日常领奖',
        kind: 'normal',
        enabled: true,
        preamble: 'import time\n\nGAME = "D:/game/game.exe"\n',
        schedule: { mode: 'daily', times: ['08:00', '20:00'], every_hours: 0, at: null },
        next_run: iso(now + 3600 * 3),
        created_at: '2026-11-28T09:12:00',
        updated_at: iso(now - 3600 * 5),
        rev: 12,
        tasks: [
          {
            id: 't-daily',
            name: '日常',
            preamble: 'import random\n',
            retry: 0,
            enabled: true,
            nodes: [
              {
                id: 'n-launch',
                name: '启动游戏',
                code: 'pid = proc.launch(GAME)\nif not proc.wait_gone(pid, timeout=30):\n    abort("游戏没起来")\ndone()\n',
                next: null, on_error: null, expose: true, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-claim',
                name: '领委托奖励',
                code: 'if is_done():\n    log.info("已经领过了，跳过")\nelse:\n    log.info("识别委托面板…")\n    done()\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-wrap',
                name: '收尾',
                code: 'if 领完奖励 and 游戏已关闭:\n    chain.set_next_run(time.time() + 20 * 3600)\n    log.info("已排下一次")\nelse:\n    chain.set_next_run(None)\n    log.warn("条件不满足，不排下一次")\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              }
            ]
          },
          {
            id: 't-maint',
            name: '维护检查',
            preamble: '',
            retry: 1,
            enabled: true,
            nodes: [
              {
                id: 'n-check',
                name: '检查是否维护中',
                code: 'if 识别到("服务器维护中"):\n    chain.clone_as_temp(name="开服后再来", next_run="2026-12-12T10:00:00")\n    abort("维护中，已排了开服后的临时链")\n',
                next: null, on_error: null, expose: false, on_fail: 'task', max_visits: 100, enabled: true
              }
            ]
          }
        ]
      },
      {
        schema: 1,
        id: 'shot-patrol',
        name: '截图巡检',
        kind: 'normal',
        enabled: true,
        preamble: 'import os\n\nOUT = os.path.join(os.environ["TEMP"], "aris-shots")\n',
        schedule: { mode: 'interval', times: [], every_hours: 6, at: null },
        next_run: iso(now + 3600 * 2),
        created_at: '2026-11-30T14:02:00',
        updated_at: iso(now - 3600 * 26),
        rev: 5,
        note: '外部脚本加的未知键，存链时必须原样保留',
        tasks: [
          {
            id: 't-collect',
            name: '采集',
            preamble: 'import time\n',
            retry: 1,
            enabled: true,
            nodes: [
              {
                id: 'n-open',
                name: '打开页面',
                code: 'log.info("打开活动页")\nsleep(1)\n',
                next: null, on_error: null, expose: true, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-shot',
                name: '截图',
                code: 'save_image(截图数据, name="活动页面")\nlog.info("截图已保存")\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-report',
                name: '上报',
                code: 'report("上传中", "第 1 张")\nif 网络不通():\n    fail("上报失败，走补救")\n',
                next: null, on_error: 'n-retry', expose: false, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-retry',
                name: '重试上报',
                code: 'log.warn("补救：换备用通道再报一次")\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: false
              }
            ]
          }
        ]
      },
      {
        schema: 1,
        id: 'open-after-maint',
        name: '开服后再来',
        kind: 'temp',
        enabled: true,
        preamble: '',
        schedule: { mode: 'once', times: [], every_hours: 0, at: iso(now + 3600 * 2) },
        next_run: iso(now + 3600 * 2),
        created_at: iso(now - 3600),
        updated_at: iso(now - 3600),
        rev: 1,
        tasks: [
          {
            id: 't-wait',
            name: '等待开服',
            preamble: 'import time\n',
            retry: 0,
            enabled: true,
            nodes: [
              {
                id: 'n-wait',
                name: '等开服',
                code: 'if 画面出现("开始按钮"):\n    log.info("开服了")\nelse:\n    sleep(5)\n    fail("还没开服，再等 5 秒")\n',
                next: 'n-enter', on_error: 'n-wait', expose: true, on_fail: 'next', max_visits: 20, enabled: true
              },
              {
                id: 'n-enter',
                name: '进入游戏',
                code: 'log.info("进入游戏")\ndone()\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              }
            ]
          }
        ]
      },
      {
        schema: 1,
        id: 'backup-data',
        name: '周度备份',
        kind: 'normal',
        enabled: false,
        preamble: 'import shutil\n',
        schedule: { mode: 'manual', times: [], every_hours: 0, at: null },
        next_run: null,
        created_at: '2026-10-02T08:00:00',
        updated_at: '2026-12-01T19:40:00',
        rev: 31,
        tasks: [
          {
            id: 't-backup',
            name: '备份',
            preamble: '',
            retry: 2,
            enabled: true,
            nodes: [
              {
                id: 'n-copy',
                name: '拷贝目录',
                code: 'if is_done():\n    return\nshutil.copytree("D:/data", "Z:/backup/data", dirs_exist_ok=True)\ndone()\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-verify',
                name: '校验',
                code: '',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              },
              {
                id: 'n-verify-2',
                name: '校验',
                code: 'log.info("对比文件数")\n',
                next: null, on_error: null, expose: false, on_fail: 'next', max_visits: 100, enabled: true
              }
            ]
          }
        ]
      }
    ];
  }

  g.ArisMockData = { seedChains: seedChains };
}(window));
