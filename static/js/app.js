// SPDX-License-Identifier: AGPL-3.0-or-later
// StaffGate 共通スクリプト（外部ライブラリ不要）
document.addEventListener("DOMContentLoaded", function () {
  // 確認ダイアログ
  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener("click", function (e) {
      if (!confirm(el.getAttribute("data-confirm"))) e.preventDefault();
    });
  });
  // 新規職員/既存職員の切替（手続き登録画面）
  document.querySelectorAll("input[name=staff_mode]").forEach(function (r) {
    r.addEventListener("change", toggleStaffMode);
  });
  toggleStaffMode();
  // 種類で異動先欄を表示
  var kind = document.getElementById("kind");
  if (kind) { kind.addEventListener("change", toggleKind); toggleKind(); }
  // 印刷ボタン（CSP でインライン JS を禁止しているため data 属性で実装）
  document.querySelectorAll("[data-print]").forEach(function (el) {
    el.addEventListener("click", function (e) { e.preventDefault(); window.print(); });
  });
  // 戻るボタン
  document.querySelectorAll("[data-back]").forEach(function (el) {
    el.addEventListener("click", function (e) {
      if (history.length > 1) { e.preventDefault(); history.back(); }
    });
  });
  // 表の簡易絞り込み
  document.querySelectorAll("[data-filter-table]").forEach(function (inp) {
    inp.addEventListener("input", function () {
      var q = inp.value.trim().toLowerCase();
      document.querySelectorAll(inp.getAttribute("data-filter-table") + " tbody tr").forEach(function (tr) {
        tr.style.display = !q || tr.textContent.toLowerCase().indexOf(q) >= 0 ? "" : "none";
      });
    });
  });
});

function toggleStaffMode() {
  var sel = document.querySelector("input[name=staff_mode]:checked");
  if (!sel) return;
  document.querySelectorAll(".mode-new").forEach(function (e) { e.style.display = sel.value === "new" ? "" : "none"; });
  document.querySelectorAll(".mode-exist").forEach(function (e) { e.style.display = sel.value === "new" ? "none" : ""; });
}

function toggleKind() {
  var k = document.getElementById("kind").value;
  document.querySelectorAll(".only-transfer").forEach(function (e) { e.style.display = k === "transfer" ? "" : "none"; });
  document.querySelectorAll(".only-hire").forEach(function (e) { e.style.display = k === "hire" ? "" : "none"; });
  var lbl = document.getElementById("date-label");
  var labels = { hire: "入職日", retire: "退職日", transfer: "異動日", leave: "休職開始日", return: "復職日" };
  if (lbl) lbl.textContent = labels[k] || "予定日";
  if (k !== "hire") {
    var ex = document.querySelector("input[name=staff_mode][value=exist]");
    if (ex) { ex.checked = true; toggleStaffMode(); }
  }
}
