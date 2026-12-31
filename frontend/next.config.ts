import { copyFileSync } from "node:fs";
copyFileSync("node_modules/livekit-client/dist/livekit-client.umd.js", "public/livekit-client.js");
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
};

export default nextConfig;
