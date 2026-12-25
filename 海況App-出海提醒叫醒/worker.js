// 海況App-出海提醒叫醒（Cloudflare Worker）
// 每天台灣時間 19:50（Cron Trigger 設 UTC "50 11 * * *"）準時叫 GitHub 執行「出海提醒推播」。
// GitHub 自己的排程常延遲 5～9 小時，手動觸發（workflow_dispatch）則幾秒內就會開始跑。
//
// 需要的 Secret（在 Cloudflare 後台設定，不寫在程式裡）：
//   GH_TOKEN：GitHub fine-grained token，只給這個 repo 的「Actions：Read and write」權限

const REPO = "diggo92002/fishing-20260903-Fishing-Conditions";
const WORKFLOW = "fishing-alert.yml";
const TRIES = 3;

async function wakeUp(env) {
  if (!env.GH_TOKEN) throw new Error("還沒設定 GH_TOKEN");
  const url = `https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`;
  let last = "";
  for (let i = 1; i <= TRIES; i++) {
    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_TOKEN}`,
        Accept: "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "haikuang-alert-wakeup",
        "Content-Type": "application/json",
      },
      // mode=auto：GitHub 那邊會檢查今天推過沒，不會重複推播
      body: JSON.stringify({ ref: "main", inputs: { mode: "auto" } }),
    });
    if (res.status === 204) {
      console.log(`第 ${i} 次叫醒成功`);
      return;
    }
    last = `${res.status} ${await res.text()}`;
    console.log(`第 ${i} 次叫醒失敗：${last}`);
    if (i < TRIES) await new Promise((r) => setTimeout(r, 15000));
  }
  throw new Error(`叫醒失敗：${last}`);
}

export default {
  async scheduled(controller, env, ctx) {
    await wakeUp(env);
  },
  // 用網址打開只顯示狀態，不會觸發推播（避免別人點網址就送訊息）
  async fetch() {
    return new Response("海況App-出海提醒叫醒：運作中（每天台灣時間 19:50 自動執行）", {
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  },
};
