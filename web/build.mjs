// Placeholder build: copies index.html to dist/. Replaced by the Vite build in task T28.
import { mkdirSync, copyFileSync } from "node:fs";
mkdirSync("dist", { recursive: true });
copyFileSync("index.html", "dist/index.html");
console.log("built dist/index.html");
