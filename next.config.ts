import type { NextConfig } from "next";

// Help articles are read from the deployed commit at request time. Include the
// approved Markdown snapshot (and nothing else from the repo) in the server
// trace of the routes that read it, so Vercel functions can access it.
const helpArticleContent = ["./content/help-articles/**/*"];

const nextConfig: NextConfig = {
  experimental: {
    // Requests that pass through the proxy are cut off at 10 MB by default; article
    // uploads may be 25 MB (checked in the upload route and the KB service).
    proxyClientMaxBodySize: "26mb",
  },
  outputFileTracingIncludes: {
    "/dashboard/help-articles": helpArticleContent,
    "/dashboard/help-articles/**": helpArticleContent,
    "/api/admin/help-articles/**": helpArticleContent,
  },
};

export default nextConfig;
