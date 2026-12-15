#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { fileURLToPath } from "node:url";

const packageRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const cursorRoot = path.join(os.homedir(), ".cursor");
const targetRoot = process.env.BMO_SKILLS_DIR
  ? path.resolve(process.env.BMO_SKILLS_DIR)
  : path.join(cursorRoot, "skills");
const hooksDest = path.join(cursorRoot, "hooks");
const hooksSrc = path.join(packageRoot, "hooks");
const hookFiles = ["pr-checks.md", "pr-checks.py", "no-media-hosting.py"];
const retiredSkills = ["bmo-linear-pipeline", "bmo-review-report"];
const retiredFiles = [
  "bmo-block-reviewer/checks/rules/universal/comment-regex-patterns.yml",
  "bmo-block-reviewer/checks/rule-tests/comment-regex-patterns-test.yml",
  "bmo-pr-brief/references/merge-risk-subagent.md",
];

const skills = fs
  .readdirSync(packageRoot, { withFileTypes: true })
  .filter((e) => e.isDirectory() && e.name.startsWith("bmo-"))
  .map((e) => e.name)
  .filter((name) => fs.existsSync(path.join(packageRoot, name, "SKILL.md")))
  .sort();

if (skills.length === 0) {
  console.error(`No bmo-* skills found in ${packageRoot}`);
  console.error("The npm package may be missing skill folders. Try updating bmo-agent-skills.");
  process.exit(1);
}

console.log(`Installing ${skills.length} skill(s) to ${targetRoot}`);

fs.mkdirSync(targetRoot, { recursive: true });

for (const retired of retiredSkills) {
  const retiredPath = path.join(targetRoot, retired);
  if (fs.existsSync(retiredPath)) {
    fs.rmSync(retiredPath, { recursive: true, force: true });
    console.log(`  - removed retired ${retired}`);
  }
}

for (const retired of retiredFiles) {
  const retiredPath = path.join(targetRoot, retired);
  if (fs.existsSync(retiredPath)) {
    fs.rmSync(retiredPath, { force: true });
    console.log(`  - removed retired ${retired}`);
  }
}

for (const name of skills) {
  fs.cpSync(path.join(packageRoot, name), path.join(targetRoot, name), {
    recursive: true,
    force: true,
  });
  console.log(`  ✓ ${name}`);
}

const runChecksDest = path.join(targetRoot, "bmo-block-reviewer", "checks", "run-checks.py");
if (fs.existsSync(runChecksDest)) {
  fs.chmodSync(runChecksDest, 0o755);
}

const skillHooksDir = path.join(targetRoot, "hooks");
fs.mkdirSync(skillHooksDir, { recursive: true });
fs.copyFileSync(path.join(hooksSrc, "pr-checks.md"), path.join(skillHooksDir, "pr-checks.md"));

if (!process.env.BMO_SKILLS_DIR) {
  console.log(`Installing hooks to ${hooksDest}`);
  fs.mkdirSync(hooksDest, { recursive: true });
  for (const name of hookFiles) {
    const dest = path.join(hooksDest, name);
    fs.copyFileSync(path.join(hooksSrc, name), dest);
    if (name.endsWith(".py")) {
      fs.chmodSync(dest, 0o755);
    }
    console.log(`  ✓ ${name}`);
  }
  installHookEntries(path.join(cursorRoot, "hooks.json"), path.join(hooksSrc, "hooks.json"));
}

console.log("Done.");

function installHookEntries(destPath, fragmentPath) {
  const fragment = JSON.parse(fs.readFileSync(fragmentPath, "utf8"));
  let current = { version: 1, hooks: {} };
  if (fs.existsSync(destPath)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(destPath, "utf8"));
      if (parsed && typeof parsed === "object") {
        current = parsed;
      }
    } catch {
      console.error(`  ! left ${destPath} unchanged (invalid JSON)`);
      return;
    }
  }
  if (!current.hooks || typeof current.hooks !== "object") {
    current.hooks = {};
  }
  current.version = current.version ?? fragment.version ?? 1;

  for (const [event, entries] of Object.entries(fragment.hooks || {})) {
    const existing = Array.isArray(current.hooks[event]) ? current.hooks[event] : [];
    const kept = existing.filter((entry) => !isBmoHookEntry(entry));
    current.hooks[event] = [...kept, ...entries];
  }

  fs.writeFileSync(destPath, `${JSON.stringify(current, null, 2)}\n`);
  console.log(`  ✓ merged bmo hooks into ${destPath}`);
}

// Entries this installer owns; replaced on every install so re-running never duplicates them.
function isBmoHookEntry(entry) {
  const command = entry && typeof entry.command === "string" ? entry.command : "";
  return hookFiles.some((name) => name.endsWith(".py") && command.includes(name));
}
