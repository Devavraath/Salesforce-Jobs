// Copies the Excel tracker into public/ so the site can offer it as a download.
import fs from "node:fs";
import path from "node:path";

const src = process.env.SFJOBS_TRACKER ?? path.resolve("..", "tracker", "salesforce_jobs_tracker.xlsx");
const dest = path.resolve("public", "tracker.xlsx");
fs.mkdirSync(path.dirname(dest), { recursive: true });
if (fs.existsSync(src)) fs.copyFileSync(src, dest);
else console.warn(`tracker not found at ${src}; download link will 404 until the first run`);
