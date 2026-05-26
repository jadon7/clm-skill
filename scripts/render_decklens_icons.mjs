#!/usr/bin/env node
import fs from "node:fs/promises";
import path from "node:path";
import { spawn } from "node:child_process";

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i];
    if (!key.startsWith("--")) throw new Error(`Unexpected argument: ${key}`);
    const value = argv[i + 1];
    if (!value || value.startsWith("--")) {
      args[key.slice(2)] = true;
      continue;
    }
    args[key.slice(2)] = value;
    i += 1;
  }
  return args;
}

function runNodeScript(scriptPath, args) {
  return new Promise((resolve, reject) => {
    const command = /\.(cjs|mjs|js)$/i.test(scriptPath) ? process.execPath : scriptPath;
    const commandArgs = command === process.execPath ? [scriptPath, ...args] : args;
    const child = spawn(command, commandArgs, {
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => {
      stdout += chunk.toString();
    });
    child.stderr.on("data", (chunk) => {
      stderr += chunk.toString();
    });
    child.on("error", reject);
    child.on("close", (code) => {
      if (code !== 0) {
        reject(new Error([`Command failed: ${command} ${commandArgs.join(" ")}`, stdout, stderr].filter(Boolean).join("\n")));
        return;
      }
      resolve(stdout.trim());
    });
  });
}

async function ensureDir(filePath) {
  await fs.mkdir(path.dirname(path.resolve(filePath)), { recursive: true });
}

async function renderIcon(decklens, item) {
  const style = item.style || "outline";
  const format = item.format || "svg";
  const color = item.color || "#143A7B";
  if (!item.query) throw new Error(`Icon item ${item.id || "(missing id)"} lacks query`);
  if (!item.output) throw new Error(`Icon item ${item.id || item.query} lacks output`);

  const findRaw = await runNodeScript(decklens, ["icons", "find", item.query, "--style", style, "--json"]);
  const find = JSON.parse(findRaw);
  const match = find.matches?.[0];
  if (!match?.name) {
    return { id: item.id, query: item.query, ok: false, error: "no icon match" };
  }

  await ensureDir(item.output);
  const renderRaw = await runNodeScript(decklens, [
    "icons",
    "render",
    match.name,
    "--style",
    style,
    "--color",
    color,
    "--format",
    format,
    "--output",
    item.output,
    "--json",
  ]);

  return {
    id: item.id,
    query: item.query,
    ok: true,
    match,
    output: item.output,
    render: JSON.parse(renderRaw),
  };
}

async function runWithLimit(items, limit, worker) {
  const results = new Array(items.length);
  let next = 0;
  async function loop() {
    while (next < items.length) {
      const index = next;
      next += 1;
      results[index] = await worker(items[index], index);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, loop));
  return results;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help || !args.manifest) {
    console.log("Usage: node render_decklens_icons.mjs --manifest <icons.json> [--clm clm] [--concurrency 4] [--out <result.json>]");
    return;
  }

  const decklens = args.clm || args.decklens || process.env.CLM_CLI || process.env.DECKLENS_CLI || "clm";
  const manifestPath = path.resolve(args.manifest);
  const items = JSON.parse(await fs.readFile(manifestPath, "utf8"));
  if (!Array.isArray(items)) {
    throw new Error("Icon manifest must be a JSON array");
  }
  const concurrency = Number.parseInt(args.concurrency || "4", 10);
  const results = await runWithLimit(items, concurrency, (item) => renderIcon(decklens, item));
  const summary = { ok: results.every((result) => result.ok), count: results.length, results };

  if (args.out) {
    await ensureDir(args.out);
    await fs.writeFile(path.resolve(args.out), `${JSON.stringify(summary, null, 2)}\n`, "utf8");
  }
  console.log(JSON.stringify(summary, null, 2));
}

main().catch((error) => {
  console.error(error.stack || error.message || String(error));
  process.exit(1);
});
