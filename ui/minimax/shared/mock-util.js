/* Aris UI · 模拟后端的公共小工具
 *
 * 拆出来是为了让 mock-data / mock-inspect / mock-backend 三个文件各管一件事，
 * 也方便单测（shared/tools 的 smoke_test 只加载需要的部分）。
 */
(function (g) {
  'use strict';

  function clone(v) { return JSON.parse(JSON.stringify(v)); }

  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  function iso(ts) {
    var d = new Date((ts === undefined ? Date.now() / 1000 : ts) * 1000);
    return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()) + 'T' +
      pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds());
  }

  function fail(code, message) {
    var e = new Error(message);
    e.code = code;
    e.isAris = true;
    return e;
  }

  g.ArisMockUtil = { clone: clone, pad2: pad2, iso: iso, fail: fail };
}(window));
