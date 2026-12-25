// `npm run dev:mock`: Vite on 5173 in front of the fixtures on 8102. The page says that nothing on it is real.
import { serve } from "./server.mjs";

process.env.API_ORIGIN = "http://127.0.0.1:8102";
process.env.VITE_FIXTURES = "1";
await serve(8102);
const { createServer } = await import("vite");
const vite = await createServer();
await vite.listen();
vite.printUrls();
