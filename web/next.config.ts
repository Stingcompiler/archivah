import type { NextConfig } from "next";

// Static files only: the whole app is on the device and talks to the API on the same origin.
const config: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  reactStrictMode: true,
};
export default config;
