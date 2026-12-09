// サーバの /api/data から TVOC を取ってきて表示する

const UPDATE_INTERVAL_MS = 2000;

// Chart.js が読み込めなくても数値表示だけは動くようにする
let chart = null;
if (window.Chart) {
  chart = new Chart(document.getElementById("chart"), {
    type: "line",
    data: {
      labels: [],
      datasets: [{
        label: "TVOC [ppb]",
        data: [],
        borderColor: "#2563eb",
        pointRadius: 0,
        tension: 0.2,
      }],
    },
    options: { animation: false, scales: { y: { beginAtZero: true } } },
  });
} else {
  document.getElementById("chart-area").innerHTML =
    "<p class='meta'>グラフ用ライブラリを読み込めませんでした (数値のみ表示)</p>";
}

function toTime(unixSec) {
  return new Date(unixSec * 1000).toLocaleTimeString();
}

async function update() {
  const meta = document.getElementById("meta");
  try {
    const rows = await (await fetch("/api/data")).json();
    if (rows.length === 0) return;

    const last = rows[rows.length - 1];
    document.getElementById("now").textContent = last.tvoc;
    meta.textContent = `最終更新 ${toTime(last.time)}  状態: ${last.validity}`;
    meta.className = last.validity === "OK" ? "meta" : "meta warn";

    if (chart) {
      chart.data.labels = rows.map(r => toTime(r.time));
      chart.data.datasets[0].data = rows.map(r => r.tvoc);
      chart.update();
    }
  } catch (e) {
    meta.textContent = "サーバに接続できません";
  }
}

update();
setInterval(update, UPDATE_INTERVAL_MS);
