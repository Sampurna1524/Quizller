/**
 * Quizller Reliable Cloud Trigger (Google Apps Script)
 *
 * 100% free, unlimited days, runs in Google's cloud 24/7 even when your PC is off.
 * Uses ~5 URL fetches/day (free limit: 20,000/day) and ~3s runtime/day (free limit: 90 min/day).
 *
 * One-time setup (~60 seconds at https://script.google.com):
 * 1. Create a fine-grained GitHub Personal Access Token (PAT) for Sampurna1524/Quizller
 *    with Repository permission: Actions = Read and write (and Contents = Read-only).
 * 2. Open https://script.google.com -> New project -> paste this entire file -> Save.
 * 3. Project Settings (gear icon) -> Script properties -> Add script property:
 *      Property: GITHUB_PAT
 *      Value:    <your GitHub token>
 * 4. Select `setupTrigger` in the top toolbar dropdown and click Run (authorize when prompted).
 */

const GITHUB_OWNER = "Sampurna1524";
const GITHUB_REPO = "Quizller";
const WORKFLOW_FILE = "daily-quiz.yml";
const GIT_BRANCH = "main";

const DEFAULT_SCHEDULE = {
  hour: 16,
  minute: 24,
  timezone: "Asia/Kolkata",
};

/**
 * Run once after adding GITHUB_PAT in Script Properties.
 * Installs an automatic 15-minute cloud check and triggers today's quiz immediately if missing.
 */
function setupTrigger() {
  const existing = ScriptApp.getProjectTriggers();
  for (const trigger of existing) {
    if (trigger.getHandlerFunction() === "checkAndTriggerQuizller") {
      ScriptApp.deleteTrigger(trigger);
    }
  }

  ScriptApp.newTrigger("checkAndTriggerQuizller")
    .timeBased()
    .everyMinutes(15)
    .create();

  Logger.log("Installed 15-minute cloud trigger for checkAndTriggerQuizller().");
  checkAndTriggerQuizller();
}

/**
 * Checks whether today's scheduled time has passed and today's quiz exists; dispatches workflow if missing.
 */
function checkAndTriggerQuizller() {
  const props = PropertiesService.getScriptProperties();
  const token = (props.getProperty("GITHUB_PAT") || "").trim();
  if (!token) {
    throw new Error("Missing GITHUB_PAT in Project Settings -> Script properties.");
  }

  const schedule = getScheduleConfig_(props, token);
  const now = new Date();
  const todayStr = Utilities.formatDate(now, schedule.timezone, "yyyy-MM-dd");

  if (props.getProperty("LAST_COMPLETED_DATE") === todayStr) {
    return;
  }

  const nowHour = Number(Utilities.formatDate(now, schedule.timezone, "H"));
  const nowMinute = Number(Utilities.formatDate(now, schedule.timezone, "m"));
  const nowTotalMinutes = nowHour * 60 + nowMinute;
  const targetTotalMinutes = schedule.hour * 60 + schedule.minute;

  if (nowTotalMinutes < targetTotalMinutes) {
    return;
  }

  if (quizExistsOnGitHub_(todayStr, token)) {
    props.setProperty("LAST_COMPLETED_DATE", todayStr);
    Logger.log(`Quiz for ${todayStr} already exists on GitHub.`);
    return;
  }

  const lastDispatchMs = Number(props.getProperty("LAST_DISPATCH_MS") || "0");
  if (Date.now() - lastDispatchMs < 10 * 60 * 1000) {
    Logger.log(`Waiting on recent dispatch for ${todayStr}.`);
    return;
  }

  dispatchWorkflow_(token);
  props.setProperty("LAST_DISPATCH_MS", String(Date.now()));
  Logger.log(`Dispatched ${WORKFLOW_FILE} for ${todayStr}.`);
}

function getScheduleConfig_(props, token) {
  const cachedAt = Number(props.getProperty("SCHEDULE_CACHED_AT") || "0");
  const cachedRaw = props.getProperty("SCHEDULE_CACHED_JSON");
  if (cachedRaw && Date.now() - cachedAt < 6 * 60 * 60 * 1000) {
    try {
      return JSON.parse(cachedRaw);
    } catch (_) {}
  }

  const url = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/schedule_config.json?ref=${GIT_BRANCH}`;
  const resp = UrlFetchApp.fetch(url, {
    method: "get",
    headers: githubHeaders_(token, "application/vnd.github.raw+json"),
    muteHttpExceptions: true,
  });

  if (resp.getResponseCode() === 200) {
    try {
      const parsed = JSON.parse(resp.getContentText());
      const cfg = {
        hour: Number(parsed.hour),
        minute: Number(parsed.minute),
        timezone: String(parsed.timezone || DEFAULT_SCHEDULE.timezone),
      };
      if (!Number.isNaN(cfg.hour) && !Number.isNaN(cfg.minute)) {
        props.setProperty("SCHEDULE_CACHED_JSON", JSON.stringify(cfg));
        props.setProperty("SCHEDULE_CACHED_AT", String(Date.now()));
        return cfg;
      }
    } catch (err) {
      Logger.log(`Failed to parse schedule_config.json, using default: ${err}`);
    }
  }

  return DEFAULT_SCHEDULE;
}

function quizExistsOnGitHub_(quizDate, token) {
  const url = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/contents/quizzes/${quizDate}.json?ref=${GIT_BRANCH}`;
  const resp = UrlFetchApp.fetch(url, {
    method: "get",
    headers: githubHeaders_(token, "application/vnd.github+json"),
    muteHttpExceptions: true,
  });
  return resp.getResponseCode() === 200;
}

function dispatchWorkflow_(token) {
  const url = `https://api.github.com/repos/${GITHUB_OWNER}/${GITHUB_REPO}/actions/workflows/${WORKFLOW_FILE}/dispatches`;
  const resp = UrlFetchApp.fetch(url, {
    method: "post",
    contentType: "application/json",
    headers: githubHeaders_(token, "application/vnd.github+json"),
    payload: JSON.stringify({
      ref: GIT_BRANCH,
      inputs: { force_regenerate: false },
    }),
    muteHttpExceptions: true,
  });

  const code = resp.getResponseCode();
  if (code !== 204) {
    throw new Error(`GitHub workflow_dispatch failed (${code}): ${resp.getContentText()}`);
  }
}

function githubHeaders_(token, acceptHeader) {
  return {
    Authorization: `Bearer ${token}`,
    Accept: acceptHeader,
    "X-GitHub-Api-Version": "2022-11-28",
  };
}
