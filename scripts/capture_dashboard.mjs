import { chromium } from "playwright-core";
import path from "node:path";

const edgePath =
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const output = path.resolve("docs/ui-dashboard.png");

const browser = await chromium.launch({
  executablePath: edgePath,
  headless: true,
});
const page = await browser.newPage({
  viewport: { width: 1440, height: 1200 },
  deviceScaleFactor: 1,
});
await page.goto("http://127.0.0.1:8510", {
  waitUntil: "domcontentloaded",
  timeout: 60000,
});
await page.getByText("电商经营数据分析与智能洞察").waitFor({
  state: "visible",
  timeout: 60000,
});
await page.getByLabel("分析数据集").click();
await page.getByText(/Olist 公开电商经营数据/).click();
await page.waitForTimeout(1800);
await page.getByRole("button", { name: "运行模板分析" }).click();
await page.getByText("经营总览", { exact: true }).waitFor({
  state: "visible",
  timeout: 180000,
});
await page.getByRole("tab", { name: "类目机会" }).click();
await page.waitForTimeout(2500);
await page.screenshot({ path: output, fullPage: true });
console.log(output);
await browser.close();

