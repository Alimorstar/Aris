/* 经典脚本（非 module）：只在 file:// 下兜底。
   浏览器不允许 file:// 页面加载 ES module，直接双击 html 会白屏 —— 这里给出可执行的下一步。 */
(function () {
  if (location.protocol !== 'file:') return;
  var html =
    '<div style="min-height:100vh;display:grid;place-items:center;background:#f4f6f9;' +
    'color:#1b1f2a;font:14px/1.7 \'Segoe UI\',\'Microsoft YaHei UI\',sans-serif;padding:24px">' +
    '<div style="max-width:620px;background:#fff;border:1px solid #e4e8ef;border-radius:16px;padding:28px 32px">' +
    '<div style="font-size:12px;letter-spacing:.08em;color:#8a93a6;margin-bottom:10px">ARIS 2.0 · 前端</div>' +
    '<h1 style="font-size:19px;margin:0 0 10px">需要从本地服务打开</h1>' +
    '<p style="margin:0 0 14px;color:#4d5566">浏览器不允许 <code>file://</code> 页面加载 ES module，' +
    '所以直接双击 HTML 会白屏。用下面任一方式打开即可：</p>' +
    '<ol style="margin:0 0 16px;padding-left:20px;color:#4d5566">' +
    '<li>双击 <code style="background:#eef1f6;padding:1px 5px;border-radius:4px">ui\\tools\\run-ui.cmd</code>' +
    '（会在 47821 端口起服务并自动打开浏览器）</li>' +
    '<li>或命令行：<code style="background:#eef1f6;padding:1px 5px;border-radius:4px">python ui/tools/bridge.py</code></li>' +
    '</ol>' +
    '<p style="margin:0;color:#8a93a6;font-size:12px">服务起来后访问 ' +
    '<code style="background:#eef1f6;padding:1px 5px;border-radius:4px">http://127.0.0.1:47821/index.html</code>。' +
    '风格选择页（index.html）本身可以直接双击打开，但两个界面页不行。</p>' +
    '</div></div>';
  document.documentElement.innerHTML = '<head><meta charset="utf-8"><title>Aris 2.0 · 需要本地服务</title></head><body>' + html + '</body>';
})();
